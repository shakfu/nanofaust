// nanofaust: minimal nanobind wrapper of the libfaust LLVM backend.

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/filesystem.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/optional.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/vector.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <bitset>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <optional>
#include <semaphore>
#include <set>
#include <sstream>
#include <string>
#include <thread>
#include <type_traits>
#include <vector>

#include "faust/dsp/dsp-combiner.h"
#include "faust/dsp/libfaust.h"
#include "faust/dsp/llvm-dsp.h"
#include "faust/dsp/poly-dsp.h"
#include "faust/gui/MapUI.h"
#include "faust/gui/MidiUI.h"
#include "faust/gui/SimpleParser.h"
#include "faust/gui/Soundfile.h"
#include "_midi.hpp"
#include "miniaudio.h"
#include "samplerate.h"

namespace nb = nanobind;
using namespace nb::literals;

static_assert(sizeof(FAUSTFLOAT) == sizeof(float), "nanofaust supports single precision only");

// Faust's GUI base class keeps these lists of live objects, so every GUI (MidiUI and
// mydsp_poly here) is created and destroyed while holding g_faust.
std::list<GUI*> GUI::fGuiList;
ztimedmap GUI::gTimedZoneMap;

// Audio channels from any buffer-protocol or DLPack object, without conversion: a
// converted copy of outputs would be written and discarded. T is const for inputs.
// n is the required channel count, or kAnyChannels.
static constexpr size_t kAnyChannels = SIZE_MAX;

template <typename T>
struct Channels {
    template <size_t N>
    using Array = nb::ndarray<T, nb::ndim<N>, nb::c_contig, nb::device::cpu>;

    Array<2> block;                // one (channels, frames) buffer, or
    std::vector<Array<1>> planes;  // one 1-D buffer per channel
    std::vector<T*> ptrs;
    size_t frames = 0;

    Channels(nb::handle obj, size_t n, const char* name) {
        std::string rule = std::string(name) +
                           " must be a C-contiguous float32 buffer shaped (channels, frames) "
                           "or a sequence of 1-D ones, one per channel" +
                           (std::is_const_v<T> ? "" : ", and writable");
        if (nb::try_cast(obj, block, false)) {
            if (n == kAnyChannels) n = block.shape(0);
            check(block.shape(0), n, name);
            frames = block.shape(1);
            for (size_t i = 0; i < n; i++) ptrs.push_back(block.data() + i * frames);
            return;
        }
        // A buffer that failed the 2-D cast has the wrong dtype, layout, or mutability.
        if (PyObject_CheckBuffer(obj.ptr()) || !nb::isinstance<nb::sequence>(obj))
            throw nb::type_error(rule.c_str());
        if (n == kAnyChannels) n = nb::len(obj);
        check(nb::len(obj), n, name);
        planes.resize(n);
        for (size_t i = 0; i < n; i++) {
            if (!nb::try_cast(obj[i], planes[i], false)) throw nb::type_error(rule.c_str());
            if (i && planes[i].shape(0) != frames)
                throw nb::value_error((std::string(name) + " channels differ in length").c_str());
            frames = planes[i].shape(0);
            ptrs.push_back(planes[i].data());
        }
    }

    static void check(size_t got, size_t n, const char* name) {
        if (got != n)
            throw nb::value_error((std::string(name) + " has " + std::to_string(got) +
                                   " channels, the DSP uses " + std::to_string(n))
                                      .c_str());
    }
};

// Faust library directory passed as "-I <dir>" to every compile; set by __init__.py.
// Guarded by g_faust (declared below), like all libfaust state.
static std::string g_library_dir;

// Compile arguments for libfaust. libfaust gives later -I paths precedence, so the library
// dir goes first, then source_dir, then user paths (e.g. EMBEDDED_DIR), which override both.
// source_dir is the directory of a compiled file, which the faust CLI also searches.
// An unknown flag is added last. libfaust reports it as unrecognized, unless the flag before
// it lacked a value and took it; without it libfaust would read past the end and crash.
static const char* const kEndOfArgs = "-nanofaust-end-of-args";

struct Argv {
    std::string source_dir;  // data points into it
    std::vector<const char*> data;
    int size;

    explicit Argv(const std::vector<std::string>& args, std::string dir = {})
        : source_dir(std::move(dir)) {
        if (!g_library_dir.empty()) data = {"-I", g_library_dir.c_str()};
        if (!source_dir.empty()) data.insert(data.end(), {"-I", source_dir.c_str()});
        for (const auto& a : args) data.push_back(a.c_str());
        if (!args.empty()) data.push_back(kEndOfArgs);
        size = int(data.size());
    }
};

// Flags that compile for the LLVM backend and then crash the process.
static void check_args(const std::vector<std::string>& args) {
    for (size_t i = 0; i < args.size(); i++) {
        const std::string& a = args[i];
        bool lang = a == "-lang" || a == "--language";
        if (lang && (i + 1 == args.size() || args[i + 1] != "llvm"))
            throw nb::value_error("-lang must be llvm here; use nanofaust.generate for others");
        if (a == "-sch" || a == "--scheduler" || a == "-fm" || a == "--fast-math")
            throw nb::value_error((a + " is not supported").c_str());
    }
}

// Raise for flags libfaust did not know or that lacked a value. It compiles anyway and only
// leaves a warning, 'unrecognized option(s) : "-x" "-y"', in the error string.
static void check_flags(const std::vector<std::string>& args, const std::string& error) {
    if (args.empty()) return;
    if (error.find("\"" + std::string(kEndOfArgs)) == std::string::npos)
        throw nb::value_error((args.back() + " needs a value").c_str());
    std::string unknown;
    for (const auto& a : args)
        if (error.find("\"" + a + "\"") != std::string::npos) unknown += " " + a;
    if (!unknown.empty()) throw nb::value_error(("unknown compile flags:" + unknown).c_str());
}

// libfaust keeps global compiler and factory-cache state, so every call into it holds
// g_faust. Lock order: release the GIL (detach, on free-threaded builds) before taking a
// mutex, and never wait for the GIL while holding one. Destructors stay attached and only
// take g_faust; its holders are always detached, so a stop-the-world pause cannot stall them.
static std::mutex g_faust;

// Run f without the GIL, holding g_faust. f must not touch Python objects.
template <typename F>
static auto faust_nogil(F&& f) {
    nb::gil_scoped_release release;
    std::lock_guard<std::mutex> lock(g_faust);
    return f();
}

static void close_audio_devices();

// Objects still referenced at exit are never destroyed. libfaust's own static cleanup would
// then delete their factories after LLVM's mutexes are gone, and abort. atexit handlers run
// in reverse order of registration, so registering after LLVM is in use runs this first.
static void on_exit() {
    close_audio_devices();  // their threads run the code deleted next
    std::lock_guard<std::mutex> lock(g_faust);
    deleteAllDSPFactories();
}

struct Factory {
    llvm_dsp_factory* ptr;

    explicit Factory(llvm_dsp_factory* p) : ptr(p) {}
    Factory(const Factory&) = delete;
    Factory& operator=(const Factory&) = delete;
    // libfaust refcounts cached factories; each Factory holds one reference.
    ~Factory() {
        std::lock_guard<std::mutex> lock(g_faust);
        deleteDSPFactory(ptr);
    }
};

// FAUSTFLOAT zones and compute buffers are float in this module.
static bool single_precision(llvm_dsp_factory* p) {
    std::istringstream opts(p->getCompileOptions());
    for (std::string tok; opts >> tok;)
        if (tok == "-double" || tok == "-quad" || tok == "-fx") return false;
    return true;
}

// LLVM target for every compile and export: "" means this machine. Not exposed: the
// prebuilt libfaust aborts the process (LLVM fatal error or SIGILL) on foreign-arch targets.
static const std::string kHostTarget;

// Run create(error) without the GIL and wrap the result, or raise.
template <typename Create>
static Factory* make_factory(Create&& create, const std::string& what,
                             const std::vector<std::string>& args = {}) {
    std::string error;
    bool wrong_precision = false;
    bool cached = false;
    llvm_dsp_factory* p = faust_nogil([&] {
        // A cache hit reports no flag warnings, but its flags passed check_flags before.
        const std::vector<std::string> keys = getAllDSPFactories();
        llvm_dsp_factory* f = create(error);
        cached = f && std::ranges::find(keys, f->getSHAKey()) != keys.end();
        if (f && !single_precision(f)) {
            deleteDSPFactory(f);
            f = nullptr;
            wrong_precision = true;
        }
        static const int registered = std::atexit(on_exit);
        (void)registered;
        return f;
    });
    if (wrong_precision) throw nb::value_error("nanofaust supports single precision only");
    if (!p) throw std::runtime_error(error.empty() ? "cannot create factory from " + what : error);
    auto factory = std::make_unique<Factory>(p);
    if (!cached) check_flags(args, error);
    return factory.release();
}

// libfaust exchanges bitcode and machine code as base64 strings; Python sees raw bytes.
static nb::bytes decode64(const std::string& s) {
    return nb::cast<nb::bytes>(
        nb::module_::import_("binascii").attr("a2b_base64")(nb::bytes(s.data(), s.size())));
}

// Accepts any bytes-like object; binascii raises TypeError for anything else, str included.
static std::string encode64(nb::handle data) {
    auto b = nb::cast<nb::bytes>(
        nb::module_::import_("binascii").attr("b2a_base64")(data, "newline"_a = false));
    return std::string(b.c_str(), b.size());
}

// True for an object from write_object_file, which the JIT loads but which crashes when run:
// - arm64 Mach-O: ARM64_RELOC_PAGE21, a direct ADRP reference that misses when the JIT
//   places sections apart. to_machine goes through the GOT.
// - x86_64 ELF: R_X86_64_32 or R_X86_64_32S, a 32-bit absolute address that cannot reach JIT
//   memory above 4 GB. to_machine uses R_X86_64_64.
// aarch64 ELF objects of both kinds run. Malformed headers return false and are left to LLVM.
static bool is_linkable_object(const std::string& raw) {
    auto read = [&](size_t off, auto& v) {
        if (off > raw.size() || raw.size() - off < sizeof(v)) return false;
        std::memcpy(&v, raw.data() + off, sizeof(v));  // little-endian on every supported host
        return true;
    };
    auto u32 = [&](size_t off, uint32_t& v) { return read(off, v); };

    if (raw.compare(0, 6, "\x7f" "ELF\x02\x01") == 0) {  // 64-bit little-endian ELF
        uint16_t machine, shentsize, shnum;
        uint64_t shoff;
        if (!read(18, machine) || machine != 62 || !read(40, shoff) || !read(58, shentsize) ||
            !read(60, shnum) || shentsize < 64)
            return false;  // not x86_64
        for (uint16_t s = 0; s < shnum; ++s) {
            size_t sh = size_t(shoff) + size_t(s) * shentsize;
            uint32_t type;
            uint64_t offset, size;
            if (!read(sh + 4, type) || !read(sh + 24, offset) || !read(sh + 32, size)) return false;
            if (type != 4) continue;  // SHT_RELA, 24-byte entries
            for (uint64_t r = 0; r + 24 <= size; r += 24) {
                uint64_t info;
                if (!read(size_t(offset + r + 8), info)) return false;
                uint32_t rtype = uint32_t(info);
                if (rtype == 10 || rtype == 11) return true;  // R_X86_64_32, R_X86_64_32S
            }
        }
        return false;
    }

    uint32_t magic, cputype, ncmds;
    if (!u32(0, magic) || magic != 0xfeedfacf || !u32(4, cputype) || cputype != 0x0100000c ||
        !u32(16, ncmds))
        return false;
    size_t cmd_off = 32;  // sizeof(mach_header_64)
    for (uint32_t i = 0; i < ncmds; ++i) {
        uint32_t cmd, cmdsize, nsects;
        if (!u32(cmd_off, cmd) || !u32(cmd_off + 4, cmdsize) || cmdsize < 8) return false;
        if (cmd == 0x19 && u32(cmd_off + 64, nsects)) {  // LC_SEGMENT_64
            for (uint32_t s = 0; s < nsects; ++s) {
                size_t sect = cmd_off + 72 + size_t(s) * 80;  // after segment_command_64
                uint32_t reloff, nreloc;
                if (!u32(sect + 56, reloff) || !u32(sect + 60, nreloc)) return false;
                for (uint32_t r = 0; r < nreloc; ++r) {
                    uint32_t info;
                    if (!u32(size_t(reloff) + size_t(r) * 8 + 4, info)) return false;
                    if (info >> 28 == 3) return true;  // r_type: ARM64_RELOC_PAGE21
                }
            }
        }
        cmd_off += cmdsize;
    }
    return false;
}

// LLVM aborts the process on machine code it cannot parse. Rejecting data without an
// object-file header catches wrong-format input; a truncated object still aborts.
static void check_object_header(nb::handle data) {
    Py_buffer view;
    if (PyObject_GetBuffer(data.ptr(), &view, PyBUF_SIMPLE) != 0) throw nb::python_error();
    std::string raw(static_cast<const char*>(view.buf), view.len);
    PyBuffer_Release(&view);
    if (is_linkable_object(raw))
        throw nb::value_error(
            "machine code is a linkable object from write_object_file; use to_machine");
    static const std::string magics[] = {
        "\xcf\xfa\xed\xfe", "\xce\xfa\xed\xfe", "\xfe\xed\xfa\xcf", "\xfe\xed\xfa\xce",  // Mach-O
        "\xca\xfe\xba\xbe",                                                  // fat Mach-O
        "\x7f" "ELF",                                                          // ELF
        "\x64\x86", "\x64\xaa",                                                // COFF x64, arm64
    };
    for (const auto& m : magics)
        if (raw.compare(0, m.size(), m) == 0) return;
    throw nb::value_error("machine code is not an object file (Mach-O, ELF, or COFF)");
}

struct Control {
    std::string path, label, kind;
    float init, min, max, step;
    std::map<std::string, std::string> metadata;
};

// MapUI that raises on an unknown key instead of printing to stderr, and keeps each
// control's range and metadata.
struct ParamUI : MapUI {
    std::vector<Control> controls;
    std::map<std::string, std::string> pending;  // declared just before their widget

    FAUSTFLOAT* zone(const std::string& key) {
        for (auto* m : {&fPathZoneMap, &fShortnameZoneMap, &fLabelZoneMap}) {
            auto it = m->find(key);
            if (it != m->end()) return it->second;
        }
        throw nb::key_error(key.c_str());
    }

    void add(const char* kind, const char* label, FAUSTFLOAT* zone, float init, float min,
             float max, float step) {
        addZoneLabel(label, zone);
        controls.push_back({buildPath(label), label, kind, init, min, max, step, pending});
        pending.clear();
    }
    void declare(FAUSTFLOAT* zone, const char* key, const char* value) override {
        if (zone) pending[key] = value;  // a null zone means group metadata
    }
    void addButton(const char* l, FAUSTFLOAT* z) override { add("button", l, z, 0, 0, 1, 1); }
    void addCheckButton(const char* l, FAUSTFLOAT* z) override { add("checkbox", l, z, 0, 0, 1, 1); }
    void addVerticalSlider(const char* l, FAUSTFLOAT* z, float i, float lo, float hi, float s) override {
        add("vslider", l, z, i, lo, hi, s);
    }
    void addHorizontalSlider(const char* l, FAUSTFLOAT* z, float i, float lo, float hi, float s) override {
        add("hslider", l, z, i, lo, hi, s);
    }
    void addNumEntry(const char* l, FAUSTFLOAT* z, float i, float lo, float hi, float s) override {
        add("nentry", l, z, i, lo, hi, s);
    }
    void addHorizontalBargraph(const char* l, FAUSTFLOAT* z, float lo, float hi) override {
        add("hbargraph", l, z, 0, lo, hi, 0);
    }
    void addVerticalBargraph(const char* l, FAUSTFLOAT* z, float lo, float hi) override {
        add("vbargraph", l, z, 0, lo, hi, 0);
    }
};

// Records soundfile zones for Dsp::load_soundfiles, which can raise. mydsp_poly lists every
// voice's zones only to a SoundUIInterface.
struct SoundfileUI : SoundUIInterface {
    std::vector<std::pair<std::string, Soundfile**>> zones;
    void addSoundfile(const char*, const char* url, Soundfile** zone) override {
        zones.emplace_back(url, zone);
    }
};

// Applies MIDI input to controls with [midi:...] metadata. Bargraphs are skipped: they are
// MIDI outputs. Faust queues clock and timestamped values for its timed_dsp, which is not
// used here, so both are applied at once.
struct MidiControls : MidiUI {
    bool clock_state = false;

    explicit MidiControls(midi_handler* handler) : MidiUI(handler) {}
    void addHorizontalBargraph(const char*, FAUSTFLOAT*, float, float) override { fMetaAux.clear(); }
    void addVerticalBargraph(const char*, FAUSTFLOAT*, float, float) override { fMetaAux.clear(); }
    void disable_timestamps() { fTimeStamp = false; }
    void clock(double) override {
        clock_state = !clock_state;
        for (auto* item : fClockTable) item->uiItem::modifyZone(FAUSTFLOAT(clock_state));
    }
};

using MidiMessage = std::array<uint8_t, 3>;

static size_t midi_length(uint8_t status) {
    int type = status & 0xF0;
    if (type == 0xF0) return 1;
    return type == midi::MIDI_PROGRAM_CHANGE || type == midi::MIDI_AFTERTOUCH ? 2 : 3;
}

// Encodes what MidiBargraphs sends. Faust sends whenever the float value changes, so a meter
// would repeat the same 7-bit value in every block; those repeats are dropped here.
struct MidiEncoder : midi_handler {
    std::vector<MidiMessage> batch;
    std::vector<int> last = std::vector<int>(0x70 * 128, -1);  // by status, then key or controller

    static MidiMessage encode(int status, int index, int value) {
        int type = status & 0xF0;
        if (type == MIDI_PITCH_BEND) return {uint8_t(status), uint8_t(value & 127), uint8_t(value >> 7)};
        if (midi_length(uint8_t(status)) == 2) return {uint8_t(status), uint8_t(value), 0};
        return {uint8_t(status), uint8_t(index), uint8_t(value)};
    }
    MapUI* put(int type, int channel, int index, int value) {
        if (channel > 15 || index > 127) return nullptr;  // bad metadata, such as "ctrl 200"
        value = std::clamp(value, 0, type == MIDI_PITCH_BEND ? 16383 : 127);
        int& old = last[(type - 0x80 + channel) * 128 + index];
        if (old != value) batch.push_back(encode(type + channel, index, value));
        old = value;
        return nullptr;
    }
    MapUI* keyOn(int c, int note, int v) override { return put(MIDI_NOTE_ON, c, note, v); }
    void keyOff(int c, int note, int v) override { put(MIDI_NOTE_OFF, c, note, v); }
    void keyPress(int c, int note, int v) override { put(MIDI_POLY_AFTERTOUCH, c, note, v); }
    void ctrlChange(int c, int ctrl, int v) override { put(MIDI_CONTROL_CHANGE, c, ctrl, v); }
    void chanPress(int c, int v) override { put(MIDI_AFTERTOUCH, c, 0, v); }
    void progChange(int c, int v) override { put(MIDI_PROGRAM_CHANGE, c, 0, v); }
    void pitchWheel(int c, int v) override { put(MIDI_PITCH_BEND, c, 0, v); }
    void startSync(double) override { batch.push_back({MIDI_START}); }
    void stopSync(double) override { batch.push_back({MIDI_STOP}); }
    void clock(double) override { batch.push_back({MIDI_CLOCK}); }
};

// Sends bargraphs with [midi:...] metadata. Faust would also send the other controls, but
// then input could loop back through a port such as ALSA's "Midi Through".
struct MidiBargraphs : MidiUI {
    bool found = false;

    explicit MidiBargraphs(midi_handler* handler) : MidiUI(handler) {}
    void addButton(const char*, FAUSTFLOAT*) override { fMetaAux.clear(); }
    void addCheckButton(const char*, FAUSTFLOAT*) override { fMetaAux.clear(); }
    void addVerticalSlider(const char*, FAUSTFLOAT*, float, float, float, float) override { fMetaAux.clear(); }
    void addHorizontalSlider(const char*, FAUSTFLOAT*, float, float, float, float) override { fMetaAux.clear(); }
    void addNumEntry(const char*, FAUSTFLOAT*, float, float, float, float) override { fMetaAux.clear(); }
    void addHorizontalBargraph(const char* l, FAUSTFLOAT* z, float lo, float hi) override {
        for (auto& [key, value] : fMetaAux) found |= key == "midi";
        MidiUI::addHorizontalBargraph(l, z, lo, hi);
    }
    void addVerticalBargraph(const char* l, FAUSTFLOAT* z, float lo, float hi) override {
        addHorizontalBargraph(l, z, lo, hi);
    }
};

// Carries messages from the thread that computes a Dsp to the sender thread of one
// MidiOutput, without locks.
struct MidiQueue {
    static constexpr size_t kSize = 4096;
    std::array<MidiMessage, kSize> items;
    std::atomic<size_t> head{0}, tail{0};
    std::counting_semaphore<> ready{0};
    std::atomic<uint64_t> dropped{0};
    bool first = true;

    void push(const MidiMessage& m) {
        size_t h = head.load(std::memory_order_relaxed);
        if (h - tail.load(std::memory_order_acquire) == kSize) {
            dropped++;
            return;
        }
        items[h % kSize] = m;
        head.store(h + 1, std::memory_order_release);
    }
    bool pop(MidiMessage& m) {
        size_t t = tail.load(std::memory_order_relaxed);
        if (t == head.load(std::memory_order_acquire)) return false;
        m = items[t % kSize];
        tail.store(t + 1, std::memory_order_release);
        return true;
    }
    // A new output gets every current value, except notes and sync, which are events.
    void push_all(const MidiEncoder& from) {
        if (first) {
            for (int i = (midi::MIDI_POLY_AFTERTOUCH - 0x80) * 128; i < int(from.last.size()); i++)
                if (from.last[i] >= 0) push(MidiEncoder::encode(0x80 + i / 128, i % 128, from.last[i]));
        } else if (from.batch.empty()) {
            return;
        }
        for (const MidiMessage& m : from.batch)
            if (!first || m[0] < midi::MIDI_POLY_AFTERTOUCH || m[0] >= 0xF0) push(m);
        first = false;
        ready.release();
    }
};

// libsamplerate converter for a quality name, as accepted by resample.
static int converter_type(const std::string& quality) {
    if (quality == "best") return SRC_SINC_BEST_QUALITY;
    if (quality == "medium") return SRC_SINC_MEDIUM_QUALITY;
    if (quality == "fastest") return SRC_SINC_FASTEST;
    throw nb::value_error(("unknown quality '" + quality + "', expected best, medium, or fastest").c_str());
}

static void check_rates(double from, double to) {
    if (!(from > 0 && to > 0) || !src_is_valid_ratio(to / from))
        throw nb::value_error(("cannot resample from " + std::to_string(int(from)) + " to " +
                               std::to_string(int(to)) + " Hz: rates must be positive, " +
                               "and differ by a factor of at most 256")
                                  .c_str());
}

// One channel at from Hz, converted to to Hz, round(frames * to / from) frames long. Call
// without the GIL, after check_rates.
static std::vector<float> resample_channel(const float* in, size_t frames, double from, double to,
                                           int converter) {
    double ratio = to / from;
    size_t want = size_t(std::llround(double(frames) * ratio));
    if (want == 0) return {};
    // src_simple stops up to 2 frames short. Silence after the end, which libsamplerate
    // assumes anyway, lets it reach the full length.
    std::vector<float> padded(in, in + frames);
    padded.resize(frames + size_t(std::ceil(8 / ratio)));
    std::vector<float> out(want + 16);
    SRC_DATA d{};
    d.data_in = padded.data();
    d.data_out = out.data();
    d.input_frames = long(padded.size());
    d.output_frames = long(out.size());
    d.end_of_input = 1;
    d.src_ratio = ratio;
    if (int err = src_simple(&d, converter, 1))
        throw std::runtime_error(std::string("resampling failed: ") + src_strerror(err));
    out.resize(want);  // zeros if libsamplerate still fell short
    return out;
}

// The files of one soundfile primitive, decoded once and kept, so that init can rebuild the
// Soundfile at each sample rate.
struct SoundSource {
    struct Part {
        std::vector<std::vector<float>> channels;  // planar
        int rate;
    };
    std::string url;
    std::vector<Part> parts;
    std::unique_ptr<Soundfile> file;
    int built_for = 0;  // the rate file was built for; 0 means each part's own rate

    // The Soundfile with every part at rate, or at its own rate if rate is 0. Call without the GIL.
    std::unique_ptr<Soundfile> build(int rate, int converter = SRC_SINC_MEDIUM_QUALITY) const {
        std::vector<std::vector<std::vector<float>>> converted(parts.size());
        std::vector<SoundfilePart> out;
        size_t total = 0;
        for (size_t i = 0; i < parts.size(); i++) {
            const Part& p = parts[i];
            bool convert = rate > 0 && rate != p.rate;
            if (convert) {
                check_rates(p.rate, rate);
                for (const auto& c : p.channels)
                    converted[i].push_back(
                        resample_channel(c.data(), c.size(), p.rate, rate, converter));
            }
            const auto& chans = convert ? converted[i] : p.channels;
            SoundfilePart part{{}, int(chans[0].size()), convert ? rate : p.rate};
            total += chans[0].size();
            if (total > size_t(INT32_MAX - BUFFER_SIZE))  // Faust indexes frames with int
                throw std::runtime_error("soundfile '" + url + "' is too long");
            for (const auto& c : chans) part.fChannels.push_back(c.data());
            out.push_back(std::move(part));
        }
        return std::unique_ptr<Soundfile>(createSoundfileFromParts(out));  // copies the samples
    }
};

// Decode a WAV, FLAC, or MP3 file to planar float32 at its own rate. Call without the GIL.
static SoundSource::Part decode_file(const std::string& path, const char* what) {
    ma_decoder_config cfg = ma_decoder_config_init(ma_format_f32, 0, 0);  // file's own format
    ma_uint64 frames = 0;
    void* raw = nullptr;
    ma_result r = ma_decode_file(path.c_str(), &cfg, &frames, &raw);
    std::unique_ptr<void, void (*)(void*)> owner(raw, [](void* q) { ma_free(q, nullptr); });
    if (r != MA_SUCCESS || frames == 0)
        throw std::runtime_error(std::string("cannot decode ") + what + " '" + path + "': " +
                                 (r != MA_SUCCESS ? ma_result_description(r) : "no audio"));
    const float* src = static_cast<const float*>(raw);
    SoundSource::Part part{std::vector<std::vector<float>>(cfg.channels), int(cfg.sampleRate)};
    for (size_t c = 0; c < cfg.channels; c++) {
        part.channels[c].resize(frames);
        for (size_t i = 0; i < frames; i++) part.channels[c][i] = src[i * cfg.channels + c];
    }
    return part;
}

// Decode the files of one soundfile primitive: url is "{'a.wav';'b.wav'}" or a bare name.
// Each name is tried as given, then in each of dirs. Faust's own loader is not used because
// it replaces a missing or unreadable file with silence.
static std::unique_ptr<SoundSource> load_soundfile(const std::string& url,
                                                   const std::vector<std::string>& dirs) {
    std::vector<std::string> names;
    const char* p = url.c_str();
    if (!parseMenuList2(p, names, false)) names = {url};
    if (names.size() > MAX_SOUNDFILE_PARTS)
        throw std::runtime_error("soundfile has more than " +
                                 std::to_string(MAX_SOUNDFILE_PARTS) + " files");

    auto source = std::make_unique<SoundSource>();
    source->url = url;
    for (const auto& name : names) {
        std::filesystem::path path = name;
        std::error_code ec;
        for (size_t i = 0; i < dirs.size() && !std::filesystem::is_regular_file(path, ec); i++)
            path = std::filesystem::path(dirs[i]) / name;
        if (!std::filesystem::is_regular_file(path, ec))
            throw std::runtime_error("soundfile '" + name + "' not found");

        SoundSource::Part part = decode_file(path.string(), "soundfile");
        if (part.channels[0].size() > size_t(INT32_MAX - BUFFER_SIZE))
            throw std::runtime_error("soundfile '" + name + "' is too long");
        source->parts.push_back(std::move(part));
    }
    source->file = source->build(0);
    return source;
}

struct Dsp {
    std::map<std::string, std::unique_ptr<SoundSource>> soundfiles;  // by url; shared by voices
    std::vector<std::pair<std::string, Soundfile**>> soundfile_zones;  // every voice's
    bool resample_soundfiles = true;
    int resample_converter = SRC_SINC_MEDIUM_QUALITY;
    midi_handler midi_in;
    std::unique_ptr<MidiControls> midi_ui;
    MidiEncoder midi_out;
    std::unique_ptr<MidiBargraphs> midi_out_ui;  // null if no bargraph sends MIDI
    std::unique_ptr<::dsp> ptr;
    mydsp_poly* poly;  // part of ptr, or null
    int max_block;     // mydsp_poly and dsp_sequencer have fixed-size buffers
    ParamUI ui;
    // Serializes state-changing calls on this instance; concurrent compute would race on
    // delay-line indices. set_param stays unlocked, as in any Faust host.
    std::mutex mutex;
    // Messages wait here for the next block. A separate mutex, held only to append or swap,
    // keeps midi() from making the audio thread skip a period.
    std::mutex midi_mutex;
    std::vector<MidiMessage> midi_pending, midi_batch;
    std::mutex outputs_mutex;  // held briefly, to change or use the list
    std::vector<MidiQueue*> outputs;

    // Call without the GIL, holding g_faust. Takes ownership of both instances.
    Dsp(::dsp* instance, ::dsp* effect, int nvoices) : ptr(instance), poly(nullptr) {
        std::unique_ptr<::dsp> fx(effect);
        if (nvoices > 0) {
            poly = new mydsp_poly(ptr.release(), nvoices, true, true);
            ptr.reset(poly);
        }
        if (fx) {
            if (ptr->getNumOutputs() != fx->getNumInputs())
                throw nb::value_error(("the effect has " + std::to_string(fx->getNumInputs()) +
                                       " inputs, the DSP has " +
                                       std::to_string(ptr->getNumOutputs()) + " outputs")
                                          .c_str());
            ptr.reset(new dsp_sequencer(ptr.release(), fx.release(), MIX_BUFFER_SIZE));
        }
        max_block = poly || effect ? MIX_BUFFER_SIZE : INT32_MAX;
        ptr->buildUserInterface(&ui);
        midi_out_ui = std::make_unique<MidiBargraphs>(&midi_out);
        ptr->buildUserInterface(midi_out_ui.get());
        if (!midi_out_ui->found) midi_out_ui.reset();
        else midi_out_ui->updateAllZones();  // later calls send changes only
        midi_out.batch.clear();
        // Built last: mydsp_poly unregisters from the last MidiUI only.
        midi_ui = std::make_unique<MidiControls>(&midi_in);
        ptr->buildUserInterface(midi_ui.get());
        midi_ui->disable_timestamps();
        midi_in.setChannel(MidiMeta::getChannel(ptr.get()));
        midi_pending.reserve(256);
        midi_batch.reserve(256);
    }
    ~Dsp() {
        std::lock_guard<std::mutex> lock(g_faust);
        ptr.reset();  // mydsp_poly unregisters from midi_ui
        midi_ui.reset();
        midi_out_ui.reset();
    }

    void load_soundfiles(const std::vector<std::string>& dirs, bool resample, int converter) {
        nb::gil_scoped_release release;
        SoundfileUI found;
        ptr->buildUserInterface(&found);
        for (auto& [url, zone] : found.zones) {
            auto& source = soundfiles[url];
            if (!source) source = load_soundfile(url, dirs);
            *zone = source->file.get();
        }
        soundfile_zones = std::move(found.zones);
        resample_soundfiles = resample;
        resample_converter = converter;
        if (!resample)
            for (auto& [url, source] : soundfiles) source->parts.clear();  // never rebuilt
    }

    // Rebuild the soundfiles at sample_rate. Nothing changes unless every file converts.
    void resample_soundfiles_to(int sample_rate) {
        if (!resample_soundfiles || sample_rate <= 0) return;
        std::map<std::string, std::unique_ptr<Soundfile>> rebuilt;
        for (auto& [url, source] : soundfiles)
            if (source->built_for != sample_rate)
                rebuilt[url] = source->build(sample_rate, resample_converter);
        for (auto& [url, file] : rebuilt) {
            soundfiles[url]->file = std::move(file);
            soundfiles[url]->built_for = sample_rate;
        }
        for (auto& [url, zone] : soundfile_zones) *zone = soundfiles[url]->file.get();
    }

    void init(int sample_rate) {
        nb::gil_scoped_release release;
        init_nogil(sample_rate);
    }

    // Call without the GIL.
    void init_nogil(int sample_rate) {
        std::lock_guard<std::mutex> lock(mutex);
        resample_soundfiles_to(sample_rate);
        ptr->init(sample_rate);
        if (poly) ptr->instanceClear();  // mydsp_poly::init leaves voices marked as playing
    }

    // Queue one message, or return why it is invalid: the audio thread cannot raise. Call
    // without the GIL. limit bounds the queue, 0 meaning unbounded.
    const char* midi(const uint8_t* b, size_t n, size_t limit = 0) {
        if (n == 0 || b[0] < 0x80) return "a MIDI message starts with a status byte";
        int type = b[0] & 0xF0;
        if (type == 0xF0 && b[0] != midi::MIDI_CLOCK && b[0] != midi::MIDI_START &&
            b[0] != midi::MIDI_CONT && b[0] != midi::MIDI_STOP)
            return nullptr;  // SysEx, active sensing, etc. have no Faust mapping
        if (n != midi_length(b[0])) return "wrong MIDI message length";
        MidiMessage m{};
        for (size_t i = 0; i < n; i++) {
            if (i && b[i] > 0x7F) return "MIDI data bytes must be below 128";
            m[i] = b[i];
        }
        std::lock_guard<std::mutex> lock(midi_mutex);
        if (limit && midi_pending.size() >= limit) {
            // Nothing is computing. Dropping a note-off would leave its note on, so end all.
            midi_pending.clear();
            for (int c = 0; c < 16; c++)
                midi_pending.push_back({uint8_t(midi::MIDI_CONTROL_CHANGE | c), midi::ALL_NOTES_OFF, 0});
        }
        midi_pending.push_back(m);
        return nullptr;
    }

    // Compute one buffer. Call holding mutex; runs on the audio thread too.
    void run(size_t frames, float** in, float** out) {
        if (std::unique_lock<std::mutex> lock(midi_mutex, std::try_to_lock); lock.owns_lock())
            midi_pending.swap(midi_batch);
        for (const MidiMessage& m : midi_batch) {
            int type = m[0] & 0xF0, channel = m[0] & 0x0F;
            if (type == 0xF0) midi_in.handleSync(0, m[0]);
            else if (type == midi::MIDI_PROGRAM_CHANGE || type == midi::MIDI_AFTERTOUCH)
                midi_in.handleData1(0, type, channel, m[1]);
            else midi_in.handleData2(0, type, channel, m[1], m[2]);
        }
        midi_batch.clear();
        if (poly) poly->fGroups.updateAllZones();  // copy control values to every voice

        if (frames <= size_t(max_block)) {
            ptr->compute(int(frames), in, out);
            send_midi();
            return;
        }
        std::vector<float*> i(in, in + ptr->getNumInputs()), o(out, out + ptr->getNumOutputs());
        while (frames) {
            size_t n = std::min(frames, size_t(max_block));
            ptr->compute(int(n), i.data(), o.data());
            send_midi();
            for (auto& c : i) c += n;
            for (auto& c : o) c += n;
            frames -= n;
        }
    }

    // Hand changed bargraph values to every MidiOutput. If the list is in use, they go out
    // with the next block.
    void send_midi() {
        if (!midi_out_ui) return;
        std::unique_lock<std::mutex> lock(outputs_mutex, std::try_to_lock);
        if (!lock.owns_lock() || outputs.empty()) return;
        midi_out_ui->updateAllZones();
        for (MidiQueue* q : outputs) q->push_all(midi_out);
        midi_out.batch.clear();
    }

    // Run f without the GIL, holding this instance's mutex.
    template <typename F>
    void nogil(F&& f) {
        nb::gil_scoped_release release;
        std::lock_guard<std::mutex> lock(mutex);
        f();
    }

    void compute(nb::handle inputs, nb::handle outputs) {
        Channels<const float> in(inputs, ptr->getNumInputs(), "inputs");
        Channels<float> out(outputs, ptr->getNumOutputs(), "outputs");
        size_t count = out.ptrs.empty() ? in.frames : out.frames;
        if (!in.ptrs.empty() && !out.ptrs.empty() && in.frames != out.frames)
            throw nb::value_error("inputs and outputs must have the same number of frames");
        if (count > size_t(INT32_MAX)) throw nb::value_error("too many frames");
        // Faust takes non-const input pointers but only reads them. in and out keep the
        // buffers referenced until the GIL is reacquired.
        float** in_ptrs = const_cast<float**>(in.ptrs.data());
        nogil([&] { run(count, in_ptrs, out.ptrs.data()); });
    }
};

// "" selects every backend except Null, which miniaudio would otherwise fall back to,
// playing silence on a machine without audio.
static std::vector<ma_backend> select_backends(const std::string& name) {
    ma_backend all[MA_BACKEND_COUNT];
    size_t count = 0;
    ma_get_enabled_backends(all, MA_BACKEND_COUNT, &count);
    std::vector<ma_backend> found;
    std::string names;
    for (size_t i = 0; i < count; i++) {
        std::string n = ma_get_backend_name(all[i]);
        if (name.empty() ? all[i] != ma_backend_null : n == name) found.push_back(all[i]);
        names += (i ? ", " : "") + n;
    }
    if (found.empty())
        throw nb::value_error(("unknown backend '" + name + "', expected one of: " + names).c_str());
    return found;
}

static void check_audio(ma_result r, const char* action) {
    if (r != MA_SUCCESS)
        throw std::runtime_error(std::string("cannot ") + action + " audio device: " +
                                 ma_result_description(r));
}

// Devices of the first backend that starts. Call without the GIL.
struct DeviceList {
    ma_backend backend;
    std::vector<ma_device_info> outputs, inputs;  // default device first

    explicit DeviceList(const std::vector<ma_backend>& backends) {
        ma_context context;
        check_audio(ma_context_init(backends.data(), ma_uint32(backends.size()), nullptr, &context),
                    "find an");
        ma_device_info *out = nullptr, *in = nullptr;
        ma_uint32 nout = 0, nin = 0;
        ma_result r = ma_context_get_devices(&context, &out, &nout, &in, &nin);
        if (r == MA_SUCCESS) {
            outputs.assign(out, out + nout);
            inputs.assign(in, in + nin);
        }
        backend = context.backend;
        ma_context_uninit(&context);
        check_audio(r, "list any");
        for (auto* v : {&outputs, &inputs})
            std::stable_partition(v->begin(), v->end(), [](auto& d) { return d.isDefault; });
    }

    static std::vector<std::string> names(const std::vector<ma_device_info>& devices) {
        std::vector<std::string> out;
        for (auto& d : devices) out.push_back(d.name);
        return out;
    }

    // The first exact match, or null (the default device) for "".
    static const ma_device_id* find(const std::vector<ma_device_info>& devices,
                                    const std::string& name, const char* kind) {
        if (name.empty()) return nullptr;
        std::string known;
        for (auto& d : devices) {
            if (name == d.name) return &d.id;
            known += (known.empty() ? "'" : ", '") + std::string(d.name) + "'";
        }
        throw nb::value_error(("no " + std::string(kind) + " device '" + name +
                               "', available: " + (known.empty() ? "none" : known)).c_str());
    }
};

// Writes the audio a device plays to a WAV file. The audio thread fills a ring buffer and a
// writer thread empties it, because file writes can block.
struct Recorder {
    ma_encoder encoder;
    ma_pcm_rb ring;
    ma_result result = MA_SUCCESS;  // written by the writer thread, read after join
    std::atomic<bool> done{false}, overrun{false};
    std::thread writer;

    Recorder(const std::string& path, ma_uint32 channels, ma_uint32 rate) {
        ma_encoder_config cfg =
            ma_encoder_config_init(ma_encoding_format_wav, ma_format_f32, channels, rate);
        ma_result r = ma_encoder_init_file(path.c_str(), &cfg, &encoder);
        if (r != MA_SUCCESS)
            throw std::runtime_error("cannot write '" + path + "': " + ma_result_description(r));
        r = ma_pcm_rb_init(ma_format_f32, channels, 2 * rate, nullptr, nullptr, &ring);
        if (r != MA_SUCCESS) {
            ma_encoder_uninit(&encoder);
            throw std::runtime_error("cannot allocate the recording buffer");
        }
        writer = std::thread([this] {
            bool last;
            do {
                last = done;  // read first, so frames pushed before done are written
                write_available();
                if (!last) std::this_thread::sleep_for(std::chrono::milliseconds(50));
            } while (!last);
        });
    }
    ~Recorder() { finish(); }

    void write_available() {
        for (;;) {
            ma_uint32 n = 4096;
            void* p;
            if (ma_pcm_rb_acquire_read(&ring, &n, &p) != MA_SUCCESS || n == 0) return;
            ma_uint64 written = 0;
            if (result == MA_SUCCESS) result = ma_encoder_write_pcm_frames(&encoder, p, n, &written);
            if (result == MA_SUCCESS && written != n) result = MA_IO_ERROR;
            ma_pcm_rb_commit_read(&ring, n);
        }
    }

    void push(const float* samples, size_t frames) {  // audio thread
        while (frames) {
            ma_uint32 n = ma_uint32(frames);
            void* p;
            if (ma_pcm_rb_acquire_write(&ring, &n, &p) != MA_SUCCESS || n == 0) {
                overrun = true;
                return;
            }
            size_t samples_n = size_t(n) * ma_pcm_rb_get_channels(&ring);
            std::copy_n(samples, samples_n, static_cast<float*>(p));
            ma_pcm_rb_commit_write(&ring, n);
            samples += samples_n;
            frames -= n;
        }
    }

    void finish() {
        if (!writer.joinable()) return;
        done = true;
        writer.join();
        ma_encoder_uninit(&encoder);  // completes the WAV header
        ma_pcm_rb_uninit(&ring);
    }
};

// Runs a Dsp on an output device, plus an input device if the DSP has inputs. miniaudio calls
// process() on its own thread, which never takes the GIL.
struct AudioDevice {
    static constexpr size_t kBlock = 512;  // largest compute call; longer periods are split

    Dsp& dsp;  // kept alive by the binding
    ma_device device;
    std::vector<float> scratch;  // planar channels; guarded by dsp.mutex
    std::vector<float*> in, out;
    std::atomic<uint64_t> skipped{0};
    std::mutex recorder_mutex;  // held only to set, take, or use recorder
    std::unique_ptr<Recorder> recorder;

    AudioDevice(Dsp& d, const std::string& output, const std::string& input, uint32_t block_size,
                const std::string& backend)
        : dsp(d) {
        size_t nin = size_t(d.ptr->getNumInputs()), nout = size_t(d.ptr->getNumOutputs());
        int sample_rate = d.ptr->getSampleRate();  // 0 until Dsp.init: then use the native rate
        if (!nin && !input.empty()) throw nb::value_error("the DSP has no inputs");

        scratch.resize((nin + nout) * kBlock);
        for (size_t i = 0; i < nin + nout; i++)
            (i < nin ? in : out).push_back(scratch.data() + i * kBlock);

        // Faust rejects programs without outputs, so there is no capture-only case.
        ma_device_config cfg =
            ma_device_config_init(nin ? ma_device_type_duplex : ma_device_type_playback);
        cfg.capture.format = cfg.playback.format = ma_format_f32;
        cfg.capture.channels = ma_uint32(nin);
        cfg.playback.channels = ma_uint32(nout);
        cfg.sampleRate = ma_uint32(std::max(sample_rate, 0));  // 0: the output's native rate
        cfg.periodSizeInFrames = block_size;
        cfg.pUserData = this;
        cfg.dataCallback = [](ma_device* dev, void* output, const void* input, ma_uint32 frames) {
            static_cast<AudioDevice*>(dev->pUserData)
                ->callback(static_cast<const float*>(input), static_cast<float*>(output), frames);
        };

        std::vector<ma_backend> backends = select_backends(backend);
        nb::gil_scoped_release release;
        std::unique_ptr<DeviceList> devices;  // owns the ids cfg points to
        if (!output.empty() || !input.empty()) {
            devices = std::make_unique<DeviceList>(backends);
            cfg.playback.pDeviceID = DeviceList::find(devices->outputs, output, "output");
            cfg.capture.pDeviceID = DeviceList::find(devices->inputs, input, "input");
            backends = {devices->backend};  // ids are only valid for this backend
        }
        check_audio(ma_device_init_ex(backends.data(), ma_uint32(backends.size()), nullptr, &cfg,
                                      &device),
                    "open an");
        if (sample_rate <= 0) {
            // Computing at the hardware rate avoids miniaudio's linear resampler.
            try {
                dsp.init_nogil(int(device.sampleRate));
            } catch (...) {
                ma_device_uninit(&device);
                throw;
            }
        }
        std::lock_guard<std::mutex> lock(registry_mutex);
        registry.insert(this);
    }
    AudioDevice(const AudioDevice&) = delete;
    AudioDevice& operator=(const AudioDevice&) = delete;
    ~AudioDevice() { close(); }

    // Open devices, closed by on_exit if never destroyed.
    static inline std::mutex registry_mutex;
    static inline std::set<AudioDevice*> registry;

    // Waits for the audio thread, which needs neither the GIL nor a lock held here.
    void close() {
        {
            std::lock_guard<std::mutex> lock(registry_mutex);
            if (!registry.erase(this)) return;
        }
        ma_device_uninit(&device);
        recorder.reset();
    }

    void start() {
        if (ma_uint32(dsp.ptr->getSampleRate()) != device.sampleRate)
            throw std::runtime_error("the DSP sample rate changed; open a new AudioDevice");
        nb::gil_scoped_release release;
        check_audio(ma_device_start(&device), "start the");
    }

    void stop() {
        nb::gil_scoped_release release;
        check_audio(ma_device_stop(&device), "stop the");
        finish_recording();
    }

    void record(const std::filesystem::path& path) {
        nb::gil_scoped_release release;
        {
            std::lock_guard<std::mutex> lock(recorder_mutex);
            if (recorder) throw std::runtime_error("already recording");
        }
        auto r = std::make_unique<Recorder>(path.string(), ma_uint32(out.size()), device.sampleRate);
        std::lock_guard<std::mutex> lock(recorder_mutex);
        if (recorder) throw std::runtime_error("already recording");
        recorder = std::move(r);
    }

    // Call without the GIL. No effect if not recording.
    void finish_recording() {
        std::unique_ptr<Recorder> r;
        {
            std::lock_guard<std::mutex> lock(recorder_mutex);
            r = std::move(recorder);
        }
        if (!r) return;
        r->finish();
        if (r->result != MA_SUCCESS)
            throw std::runtime_error(std::string("recording failed: ") +
                                     ma_result_description(r->result));
        if (r->overrun) throw std::runtime_error("recording is incomplete: the disk was too slow");
    }

    std::string device_name(ma_device_type type) {
        char name[MA_MAX_DEVICE_NAME_LENGTH + 1] = "";
        nb::gil_scoped_release release;
        check_audio(ma_device_get_name(&device, type, name, sizeof(name), nullptr), "query the");
        return name;
    }

    void callback(const float* input, float* output, size_t frames) {  // audio thread
        process(input, output, frames);
        std::unique_lock<std::mutex> lock(recorder_mutex, std::try_to_lock);
        if (lock.owns_lock() && recorder) recorder->push(output, frames);
    }

    // Audio thread: input and output are interleaved. miniaudio zeroes output beforehand, so
    // returning early plays silence. Waiting for the mutex could block for a whole offline
    // compute call.
    void process(const float* input, float* output, size_t frames) {
        std::unique_lock<std::mutex> lock(dsp.mutex, std::try_to_lock);
        if (!lock.owns_lock()) {
            skipped++;
            return;
        }
        AVOIDDENORMALS;
        for (size_t start = 0; start < frames; start += kBlock) {
            size_t n = std::min(kBlock, frames - start);
            for (size_t c = 0; c < in.size(); c++)
                for (size_t i = 0; i < n; i++) in[c][i] = input[(start + i) * in.size() + c];
            dsp.run(n, in.data(), out.data());
            for (size_t c = 0; c < out.size(); c++)
                for (size_t i = 0; i < n; i++) output[(start + i) * out.size() + c] = out[c][i];
        }
    }
};

// Feeds a Dsp from MIDI ports. Messages arrive on a system thread, which never takes the GIL.
struct MidiInput {
    static constexpr size_t kMaxPending = 4096;  // reached only while nothing computes

    std::unique_ptr<MidiReceiver> ports;
    std::vector<std::string> names;

    MidiInput(Dsp& dsp, const std::string& port) {
        nb::gil_scoped_release release;
        ports = std::make_unique<MidiReceiver>(port, [&dsp](const uint8_t* data, size_t size) {
            dsp.midi(data, size, kMaxPending);  // invalid messages are dropped
        });
        names = ports->names;
    }

    void close() {
        auto closing = std::move(ports);
        nb::gil_scoped_release release;
        closing.reset();
    }
};

// Sends a Dsp's MIDI bargraphs to a port. Sending can block, so it has its own thread.
struct MidiOutput {
    Dsp& dsp;  // kept alive by the binding
    std::string port;
    MidiQueue queue;
    std::unique_ptr<MidiSender> sender;
    std::atomic<bool> done{false};
    std::thread thread;

    MidiOutput(Dsp& d, const std::string& name) : dsp(d), port(name) {
        if (!d.midi_out_ui) throw nb::value_error("the DSP has no bargraph with [midi:...] metadata");
        nb::gil_scoped_release release;
        sender = std::make_unique<MidiSender>(name);
        thread = std::thread([this] { run(); });
        std::lock_guard<std::mutex> lock(dsp.outputs_mutex);
        dsp.outputs.push_back(&queue);
    }
    ~MidiOutput() { close(std::move(thread)); }

    void run() {
        std::bitset<16 * 128> playing;
        MidiMessage m;
        for (bool last = false; !last;) {
            queue.ready.acquire();
            last = done;  // read first, so messages queued before done are sent
            while (queue.pop(m)) {
                int type = m[0] & 0xF0;
                if (type == midi::MIDI_NOTE_ON || type == midi::MIDI_NOTE_OFF)
                    playing[(m[0] & 15) * 128 + m[1]] = type == midi::MIDI_NOTE_ON && m[2];
                if (!sender->send(m.data(), midi_length(m[0]))) queue.dropped++;
            }
        }
        for (size_t i = 0; i < playing.size(); i++) {
            m = {uint8_t(midi::MIDI_NOTE_OFF + i / 128), uint8_t(i % 128), 0};
            if (playing[i]) sender->send(m.data(), m.size());
        }
    }

    // t is the member thread, moved out so that only one caller closes.
    void close(std::thread t) {
        if (!t.joinable()) return;
        {
            std::lock_guard<std::mutex> lock(dsp.outputs_mutex);
            std::erase(dsp.outputs, &queue);
        }
        done = true;
        queue.ready.release();
        t.join();
        sender.reset();
    }
};

static void close_audio_devices() {
    std::set<AudioDevice*> open;
    {
        std::lock_guard<std::mutex> lock(AudioDevice::registry_mutex);
        open = AudioDevice::registry;
    }
    for (AudioDevice* a : open) a->close();
}

NB_MODULE(_core, m) {
    m.doc() = "Minimal wrapper of the libfaust LLVM backend";

    m.def(
        "expand",
        [](const std::string& code, const std::string& name, const std::vector<std::string>& args) {
            std::string sha, error;
            std::string out = faust_nogil([&] {
                Argv argv(args);
                return expandDSPFromString(name, code, argv.size, argv.data.data(), sha, error);
            });
            if (out.empty()) throw std::runtime_error(error.empty() ? "cannot expand" : error);
            check_flags(args, error);
            // The output records the flags as given, so drop the added one.
            const std::string added = std::string(" ") + kEndOfArgs;
            if (size_t at = out.find(added); at != std::string::npos) out.erase(at, added.size());
            return out;
        },
        "code"_a, "name"_a = "nanofaust", "args"_a = std::vector<std::string>{},
        "Faust source with every import inlined, so it compiles without the libraries.");
    // Writes the files that args ask for. nanofaust.generate and write_svg wrap it.
    m.def("_generate_files",
          [](const std::string& code, const std::string& name, const std::vector<std::string>& args) {
              std::string error;
              bool ok = faust_nogil([&] {
                  Argv argv(args);
                  return generateAuxFilesFromString(name, code, argv.size, argv.data.data(), error);
              });
              if (!ok) throw std::runtime_error(error.empty() ? "cannot generate files" : error);
              check_flags(args, error);
          });
    m.def("_set_library_dir", [](const std::string& d) { faust_nogil([&] { g_library_dir = d; }); });
    m.def("version", &getCLibFaustVersion, "libfaust version.");
    m.def("machine_target", [] { return faust_nogil(getDSPMachineTarget); },
          "LLVM target (triple:cpu) of this machine.");

    // For the CLI: any file miniaudio decodes, and WAV in the sample formats people use.
    m.def("_read_audio", [](const std::string& path) {
        SoundSource::Part part = [&] {
            nb::gil_scoped_release release;
            return decode_file(path, "audio file");
        }();
        nb::object array = nb::module_::import_("array").attr("array");
        nb::list channels;
        for (const auto& c : part.channels)
            channels.append(array("f", nb::bytes(c.data(), c.size() * sizeof(float))));
        return nb::make_tuple(channels, part.rate);
    }, "path"_a, nb::sig("def _read_audio(path: str) -> tuple[list[array.array[float]], int]"));

    m.def("_write_wav", [](const std::string& path, nb::handle data, int rate,
                           const std::string& format) {
        ma_format f = format == "s16" ? ma_format_s16 : format == "s24" ? ma_format_s24
                    : format == "f32" ? ma_format_f32 : ma_format_unknown;
        if (f == ma_format_unknown)
            throw nb::value_error(("unknown format '" + format + "', expected s16, s24, or f32").c_str());
        if (rate <= 0) throw nb::value_error("rate must be positive");
        Channels<const float> in(data, kAnyChannels, "data");
        ma_uint32 channels = ma_uint32(in.ptrs.size());
        if (channels == 0) throw nb::value_error("data has no channels");
        nb::gil_scoped_release release;
        ma_encoder_config cfg = ma_encoder_config_init(ma_encoding_format_wav, f, channels, ma_uint32(rate));
        ma_encoder encoder;
        ma_result r = ma_encoder_init_file(path.c_str(), &cfg, &encoder);
        if (r != MA_SUCCESS)
            throw std::runtime_error("cannot write '" + path + "': " + ma_result_description(r));
        constexpr size_t kBlock = 4096;
        std::vector<float> interleaved(kBlock * channels);
        std::vector<uint8_t> converted(kBlock * channels * ma_get_bytes_per_sample(f));
        for (size_t start = 0; start < in.frames && r == MA_SUCCESS; start += kBlock) {
            size_t n = std::min(kBlock, in.frames - start);
            for (size_t i = 0; i < n; i++)
                for (size_t c = 0; c < channels; c++)
                    interleaved[i * channels + c] = in.ptrs[c][start + i];
            ma_pcm_convert(converted.data(), f, interleaved.data(), ma_format_f32, n * channels,
                           ma_dither_mode_none);  // clips to [-1, 1] for integer formats
            ma_uint64 written = 0;
            r = ma_encoder_write_pcm_frames(&encoder, converted.data(), n, &written);
            if (r == MA_SUCCESS && written != n) r = MA_IO_ERROR;
        }
        ma_encoder_uninit(&encoder);
        if (r != MA_SUCCESS)
            throw std::runtime_error("cannot write '" + path + "': " + ma_result_description(r));
    }, "path"_a, "data"_a, "rate"_a, "format"_a = "s16",
       nb::sig("def _write_wav(path: str, data: typing_extensions.Buffer | collections.abc.Sequence["
               "typing_extensions.Buffer], rate: int, format: str = 's16') -> None"));

    m.def(
        "resample",
        [](nb::handle data, int from_rate, int to_rate, const std::string& quality) {
            int converter = converter_type(quality);
            check_rates(from_rate, to_rate);
            Channels<const float> in(data, kAnyChannels, "data");
            std::vector<std::vector<float>> out(in.ptrs.size());
            {
                nb::gil_scoped_release release;  // in keeps the buffers referenced
                for (size_t c = 0; c < out.size(); c++)
                    out[c] = resample_channel(in.ptrs[c], in.frames, from_rate, to_rate, converter);
            }
            nb::object array = nb::module_::import_("array").attr("array");
            nb::list result;
            for (const auto& c : out)
                result.append(array("f", nb::bytes(c.data(), c.size() * sizeof(float))));
            return result;
        },
        "data"_a, "from_rate"_a, "to_rate"_a, "quality"_a = "best",
        nb::sig("def resample(data: typing_extensions.Buffer | collections.abc.Sequence["
                "typing_extensions.Buffer], from_rate: int, to_rate: int, quality: str = 'best') "
                "-> list[array.array[float]]"),
        "Convert audio from from_rate to to_rate with libsamplerate.\n\n"
        "data is shaped like compute's arguments: a C-contiguous float32 buffer shaped\n"
        "(channels, frames), or a sequence of 1-D float32 buffers. Returns one array('f') per\n"
        "channel. quality is best, medium, or fastest. Raises ValueError for an unknown quality,\n"
        "or rates that differ by a factor above 256.");

    nb::class_<Factory>(m, "Factory", "A Faust program compiled to native code by LLVM.")
        .def_static(
            "from_string",
            [](const std::string& code, const std::string& name,
               const std::vector<std::string>& args, int opt_level) {
                check_args(args);
                return make_factory(
                    [&](std::string& error) {
                        Argv argv(args);  // reads g_library_dir under g_faust
                        return createDSPFactoryFromString(name, code, argv.size,
                                                          argv.data.data(), kHostTarget, error,
                                                          opt_level);
                    },
                    "string", args);
            },
            "code"_a, "name"_a = "nanofaust", "args"_a = std::vector<std::string>{},
            "opt_level"_a = -1, "Compile Faust source. opt_level -1 means maximum.")
        .def_static(
            "from_file",
            [](const std::string& path, const std::vector<std::string>& args,
               int opt_level) {
                check_args(args);
                return make_factory(
                    [&](std::string& error) {
                        // Imports resolve next to the file, as with the faust CLI.
                        Argv argv(args, std::filesystem::path(path).parent_path().string());
                        return createDSPFactoryFromFile(path, argv.size, argv.data.data(),
                                                        kHostTarget, error, opt_level);
                    },
                    "file '" + path + "'", args);
            },
            "path"_a, "args"_a = std::vector<std::string>{}, "opt_level"_a = -1,
            "Compile a Faust source file. Its imports are also searched for in the file's\n"
            "directory, after any -I paths in args and before the Faust libraries.")
        .def_static(
            "from_bitcode",
            [](nb::handle data, int opt_level) {
                std::string b64 = encode64(data);
                return make_factory(
                    [&](std::string& error) {
                        return readDSPFactoryFromBitcode(b64, kHostTarget, error, opt_level);
                    },
                    "bitcode");
            },
            "bitcode"_a, "opt_level"_a = -1,
            nb::sig("def from_bitcode(bitcode: typing_extensions.Buffer, opt_level: int = -1)"
                    " -> Factory"),
            "Load a factory from LLVM bitcode (bytes-like).")
        .def_static(
            "from_ir",
            [](const std::string& s, int opt_level) {
                return make_factory(
                    [&](std::string& error) {
                        return readDSPFactoryFromIR(s, kHostTarget, error, opt_level);
                    },
                    "IR");
            },
            "ir"_a, "opt_level"_a = -1, "Load a factory from textual LLVM IR.")
        .def_static(
            "from_machine",
            [](nb::handle data) {
                std::string b64 = encode64(data);  // TypeError unless bytes-like
                check_object_header(data);
                return make_factory(
                    [&](std::string& error) {
                        return readDSPFactoryFromMachine(b64, kHostTarget, error);
                    },
                    "machine code");
            },
            "machine_code"_a,
            nb::sig("def from_machine(machine_code: typing_extensions.Buffer) -> Factory"),
            "Load a factory from machine code (bytes-like) made by to_machine on this machine.")
        .def_prop_ro("name", [](Factory& f) { return faust_nogil([&] { return f.ptr->getName(); }); })
        .def_prop_ro("sha_key", [](Factory& f) { return faust_nogil([&] { return f.ptr->getSHAKey(); }); })
        .def_prop_ro("dsp_code", [](Factory& f) { return faust_nogil([&] { return f.ptr->getDSPCode(); }); })
        .def_prop_ro("json", [](Factory& f) { return faust_nogil([&] { return f.ptr->getJSON(); }); })
        .def_prop_ro("compile_options", [](Factory& f) { return faust_nogil([&] { return f.ptr->getCompileOptions(); }); })
        .def_prop_ro("library_list", [](Factory& f) { return faust_nogil([&] { return f.ptr->getLibraryList(); }); })
        .def_prop_ro("warnings", [](Factory& f) { return faust_nogil([&] { return f.ptr->getWarningMessages(); }); })
        .def("to_bitcode",
             [](Factory& f) {
                 return decode64(faust_nogil([&] { return writeDSPFactoryToBitcode(f.ptr); }));
             },
             "LLVM bitcode, as written to a .bc file.")
        .def("to_ir", [](Factory& f) { return faust_nogil([&] { return writeDSPFactoryToIR(f.ptr); }); },
             "Textual LLVM IR.")
        .def(
            "to_machine",
            [](Factory& f) {
                return decode64(
                    faust_nogil([&] { return writeDSPFactoryToMachine(f.ptr, kHostTarget); }));
            },
            "Native machine code (an object file) for this machine.")
        .def(
            "write_object_file",
            [](Factory& f, const std::string& path) {
                if (!faust_nogil(
                        [&] { return writeDSPFactoryToObjectcodeFile(f.ptr, path, kHostTarget); }))
                    throw std::runtime_error("cannot write object file '" + path + "'");
            },
            "path"_a, "Write a native object file (.o) for this machine.")
        // The instance runs code owned by the factory, so it keeps the factory alive.
        .def(
            "create_dsp",
            [](Factory& f, const std::vector<std::string>& soundfile_dirs,
               std::optional<int> nvoices, Factory* effect, bool resample,
               const std::string& resample_quality) {
                if (nvoices && *nvoices < 0) throw nb::value_error("nvoices must not be negative");
                int converter = converter_type(resample_quality);
                auto dsp = faust_nogil([&] {
                    std::unique_ptr<::dsp> instance(f.ptr->createDSPInstance());
                    std::unique_ptr<::dsp> fx(effect ? effect->ptr->createDSPInstance() : nullptr);
                    if (!instance || (effect && !fx))
                        throw std::runtime_error("cannot create DSP instance");
                    static const int registered = std::atexit(on_exit);
                    (void)registered;
                    int n = nvoices.value_or(0);
                    if (!nvoices) {
                        bool midi, midi_sync;
                        MidiMeta::analyse(instance.get(), midi, midi_sync, n);
                    }
                    return std::make_unique<Dsp>(instance.release(), fx.release(), n);
                });
                dsp->load_soundfiles(soundfile_dirs, resample, converter);
                return dsp.release();
            },
            "soundfile_dirs"_a = std::vector<std::string>{}, "nvoices"_a = nb::none(),
            "effect"_a = nb::none(), "resample"_a = true, "resample_quality"_a = "medium",
            nb::keep_alive<0, 1>(),
            nb::keep_alive<0, 4>(),
            "Create a DSP instance.\n\n"
            "soundfile_dirs: where soundfile primitives look for relative names (WAV, FLAC, MP3)\n"
            "after the working directory. Raises RuntimeError if a file cannot be loaded.\n\n"
            "nvoices: number of voices played by midi() notes, through the controls named freq\n"
            "(or key), gain (or vel, velocity), and gate. 0 means one plain instance. None uses\n"
            "the program's nvoices option, or 0.\n\n"
            "effect: a factory run once on the output, after the voices are mixed. It must have\n"
            "as many inputs as this one has outputs.\n\n"
            "resample: convert soundfiles to the rate passed to init, which the soundfile rate\n"
            "output then reports. False keeps each file at its own rate.\n\n"
            "resample_quality: best, medium, or fastest, as for resample(). medium is 3.4x\n"
            "faster than best, with a 90% passband.");

    nb::class_<Control>(m, "Control", "A control or bargraph of a Dsp.")
        .def_ro("path", &Control::path)
        .def_ro("label", &Control::label)
        .def_ro("kind", &Control::kind,
                "button, checkbox, hslider, vslider, nentry, hbargraph, or vbargraph.")
        .def_ro("init", &Control::init)
        .def_ro("min", &Control::min)
        .def_ro("max", &Control::max)
        .def_ro("step", &Control::step)
        .def_ro("metadata", &Control::metadata, "Such as {\"unit\": \"Hz\", \"midi\": \"ctrl 1\"}.")
        .def("__repr__", [](const Control& c) {
            std::ostringstream s;
            s << "Control('" << c.path << "', " << c.kind << ", init=" << c.init
              << ", range=" << c.min << ".." << c.max << ")";
            return s.str();
        });

    nb::class_<Dsp>(m, "Dsp", "An instance of a compiled Faust program.")
        .def_prop_ro("num_inputs", [](Dsp& d) { return d.ptr->getNumInputs(); })
        .def_prop_ro("num_outputs", [](Dsp& d) { return d.ptr->getNumOutputs(); })
        .def_prop_ro("sample_rate", [](Dsp& d) { return d.ptr->getSampleRate(); })
        .def("init", &Dsp::init, "sample_rate"_a,
             "Initialize class tables and instance state.")
        .def("instance_clear", [](Dsp& d) { d.nogil([&] { d.ptr->instanceClear(); }); },
             "Reset state, keep control values.")
        .def("instance_reset_user_interface",
             [](Dsp& d) { d.nogil([&] { d.ptr->instanceResetUserInterface(); }); },
             "Reset control values to their defaults.")
        .def_prop_ro("params",
                     [](Dsp& d) {
                         std::map<std::string, float> out;
                         for (auto& [path, zone] : d.ui.getFullpathMap()) out[path] = *zone;
                         return out;
                     },
                     "Control values keyed by full path.")
        .def_prop_ro("controls", [](Dsp& d) { return d.ui.controls; },
                     "Every control and bargraph, with its range and metadata.")
        .def_prop_ro("num_voices", [](Dsp& d) { return d.poly ? d.poly->fVoiceTable.size() : 0; },
                     "Number of voices, or 0 if not polyphonic.")
        .def_prop_ro("active_voices",
                     // Unlocked, like params: holding d.mutex would make the audio thread skip.
                     [](Dsp& d) { return d.poly ? d.poly->getNumActiveVoices() : 0; },
                     "Voices playing or releasing a note.")
        .def("midi",
             [](Dsp& d, nb::handle message) {
                 nb::bytes b(message);
                 const char* error;
                 {
                     nb::gil_scoped_release release;
                     error = d.midi(reinterpret_cast<const uint8_t*>(b.c_str()), b.size());
                 }
                 if (error) throw nb::value_error(error);
             },
             "message"_a,
             nb::sig("def midi(self, message: typing_extensions.Buffer | "
                     "collections.abc.Iterable[int]) -> None"),
             "Queue one MIDI message, such as [0x90, 60, 100], for the start of the next block.\n"
             "Notes play voices; controls with [midi:...] metadata follow their messages.\n"
             "SysEx and other messages Faust cannot map are ignored.")
        .def("get_param", [](Dsp& d, const std::string& key) { return *d.ui.zone(key); }, "key"_a,
             "Read a control by full path, short name, or label.")
        .def("set_param",
             [](Dsp& d, const std::string& key, float value) { *d.ui.zone(key) = value; },
             "key"_a, "value"_a, "Set a control by full path, short name, or label.")
        .def("compute", &Dsp::compute, "inputs"_a, "outputs"_a,
             nb::sig("def compute(self, "
                     "inputs: typing_extensions.Buffer | collections.abc.Sequence[typing_extensions.Buffer], "
                     "outputs: typing_extensions.Buffer | collections.abc.Sequence[typing_extensions.Buffer]"
                     ") -> None"),
             "Process audio. Each argument is a C-contiguous float32 buffer shaped\n"
             "(channels, frames), or a sequence of 1-D float32 buffers, one per channel.\n"
             "Any buffer-protocol or DLPack object works (memoryview, array.array,\n"
             "numpy). Inputs may be read-only. Buffers are never copied or converted.\n"
             "Runs without the GIL; calls on one instance are serialized.");

    m.def(
        "midi_inputs",
        [] {
            nb::gil_scoped_release release;
            return midi_input_names();
        },
        "Names of the MIDI input ports, hardware and software.");

    nb::class_<MidiInput>(m, "MidiInput",
                          "Plays a Dsp from MIDI ports until closed. Use as a context manager, or\n"
                          "call close.")
        .def(nb::init<Dsp&, const std::string&>(), nb::arg(), nb::kw_only(), "port"_a = "",
             nb::keep_alive<1, 2>(),
             "Open the port with this exact name from midi_inputs(); the first match wins if\n"
             "names repeat. \"\" opens every port present now, because systems have no default\n"
             "MIDI input. Messages go to Dsp.midi. Raises RuntimeError if there is no port.")
        .def("close", &MidiInput::close, nb::lock_self(),
             "Stop receiving. Notes still held keep playing. No effect if closed.")
        .def_ro("ports", &MidiInput::names, "Names of the ports opened.")
        .def("__enter__", [](MidiInput& i) -> MidiInput& { return i; }, nb::rv_policy::none)
        .def("__exit__", [](nb::handle i, nb::args) { i.attr("close")(); },
             nb::sig("def __exit__(self, *args: object) -> None"));

    m.def(
        "midi_outputs",
        [] {
            nb::gil_scoped_release release;
            return midi_output_names();
        },
        "Names of the MIDI output ports, hardware and software.");

    nb::class_<MidiOutput>(m, "MidiOutput",
                           "Sends the bargraphs that have [midi:...] metadata to a MIDI port until\n"
                           "closed. Use as a context manager, or call close.")
        .def(nb::init<Dsp&, const std::string&>(), nb::arg(), nb::kw_only(), "port"_a,
             nb::keep_alive<1, 2>(),
             "Open the port with this exact name from midi_outputs(); the first match wins if\n"
             "names repeat. Sends the current values, then changes, read once per computed block.\n"
             "Raises ValueError if the program has no such bargraph.")
        .def("close",
             [](MidiOutput& o) {
                 std::thread t = std::move(o.thread);
                 nb::gil_scoped_release release;
                 o.close(std::move(t));
             },
             nb::lock_self(),
             "Send what is queued, then a note-off for each note still on. No effect if closed.")
        .def_ro("port", &MidiOutput::port)
        .def_prop_ro("dropped", [](MidiOutput& o) { return o.queue.dropped.load(); },
                     "Messages lost because the port was too slow or failed.")
        .def("__enter__", [](MidiOutput& o) -> MidiOutput& { return o; }, nb::rv_policy::none)
        .def("__exit__", [](nb::handle o, nb::args) { o.attr("close")(); },
             nb::sig("def __exit__(self, *args: object) -> None"));

    // Ports that other programs see, so tests need no hardware.
    nb::class_<MidiSender>(m, "_MidiSource")
        .def("__init__", [](MidiSender* s, const std::string& name) { new (s) MidiSender(name, true); },
             "name"_a)
        .def("send", [](MidiSender& s, const nb::bytes& b) {
            nb::gil_scoped_release release;
            if (!s.send(reinterpret_cast<const uint8_t*>(b.c_str()), b.size()))
                throw std::runtime_error("cannot send MIDI");
        }, "message"_a);

    struct Destination {
        std::mutex mutex;
        std::vector<std::vector<uint8_t>> received;
        MidiReceiver port;
        explicit Destination(const std::string& name)
            : port(name, [this](const uint8_t* b, size_t n) {
                  std::lock_guard<std::mutex> lock(mutex);
                  received.emplace_back(b, b + n);
              }, true) {}
    };
    nb::class_<Destination>(m, "_MidiDestination")
        .def(nb::init<const std::string&>(), "name"_a)
        .def("take", [](Destination& d) {
            std::lock_guard<std::mutex> lock(d.mutex);
            return std::exchange(d.received, {});
        }, "Messages received since the last call.");

    m.def(
        "audio_devices",
        [](const std::string& backend) {
            auto backends = select_backends(backend);
            nb::gil_scoped_release release;
            DeviceList d(backends);
            return std::map<std::string, std::vector<std::string>>{
                {"output", DeviceList::names(d.outputs)}, {"input", DeviceList::names(d.inputs)}};
        },
        "backend"_a = "",
        "Device names under the keys \"output\" and \"input\", the OS default first.");

    nb::class_<AudioDevice>(m, "AudioDevice",
                            "Runs a Dsp on an audio device, on a native thread without the GIL.\n"
                            "Use as a context manager, or call start and stop.")
        .def(nb::init<Dsp&, const std::string&, const std::string&, uint32_t, const std::string&>(),
             nb::arg(), nb::kw_only(), "output"_a = "", "input"_a = "", "block_size"_a = 0, "backend"_a = "",
             nb::keep_alive<1, 2>(),
             "Open an output, and an input if the DSP has inputs, at the Dsp sample rate. If\n"
             "Dsp.init has not been called, open at the output's native rate and call it with\n"
             "that rate, so the output is not resampled. output and input are exact names from\n"
             "audio_devices(); \"\" means the OS default, and the first match wins if names\n"
             "repeat. block_size is a hint in frames; 0 means the backend default. backend is a\n"
             "miniaudio name such as \"ALSA\"; \"Null\" runs without hardware. Raises\n"
             "RuntimeError if no device opens.")
        .def("start", &AudioDevice::start, "Start audio. No effect if running.")
        .def("stop", &AudioDevice::stop,
             "Stop audio and any recording, keeping DSP state. No effect if stopped.")
        .def("record", &AudioDevice::record, "path"_a,
             nb::sig("def record(self, path: str | os.PathLike[str]) -> None"),
             "Write what the device plays to a 32-bit float WAV file, until stop_recording or stop.")
        .def("stop_recording",
             [](AudioDevice& a) {
                 nb::gil_scoped_release release;
                 a.finish_recording();
             },
             "Finish the file. Raises RuntimeError if it is incomplete. No effect if not recording.")
        .def_prop_ro("running", [](AudioDevice& a) { return bool(ma_device_is_started(&a.device)); })
        .def_prop_ro("output", [](AudioDevice& a) { return a.device_name(ma_device_type_playback); },
                     "Name of the output device.")
        .def_prop_ro("input",
                     [](AudioDevice& a) {
                         return a.in.empty() ? "" : a.device_name(ma_device_type_capture);
                     },
                     "Name of the input device, or \"\" if the DSP has no inputs.")
        .def_prop_ro("native_sample_rate",
                     [](AudioDevice& a) { return a.device.playback.internalSampleRate; },
                     "Output hardware rate. miniaudio resamples if it differs from dsp.sample_rate.")
        .def_prop_ro("skipped", [](AudioDevice& a) { return a.skipped.load(); },
                     "Periods played as silence because another thread was using the Dsp.")
        .def("__enter__", [](AudioDevice& a) -> AudioDevice& { a.start(); return a; },
             nb::rv_policy::none)
        .def("__exit__", [](AudioDevice& a, nb::args) { a.stop(); },
             nb::sig("def __exit__(self, *args: object) -> None"))
        // Runs the audio callback on interleaved buffers, for tests.
        .def("_process", [](AudioDevice& a,
                            nb::ndarray<const float, nb::shape<-1, -1>, nb::c_contig, nb::device::cpu> in,
                            nb::ndarray<float, nb::shape<-1, -1>, nb::c_contig, nb::device::cpu> out) {
            if (in.shape(1) != a.in.size() || out.shape(1) != a.out.size() ||
                in.shape(0) != out.shape(0))
                throw nb::value_error("expected (frames, channels) buffers of equal length");
            nb::gil_scoped_release release;
            a.callback(in.data(), out.data(), out.shape(0));
        }, nb::sig("def _process(self, input: typing_extensions.Buffer, "
                   "output: typing_extensions.Buffer) -> None"));
}
