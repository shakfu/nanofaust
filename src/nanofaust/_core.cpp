// nanofaust: minimal nanobind wrapper of the libfaust LLVM backend.

#include <nanobind/nanobind.h>
#include <nanobind/ndarray.h>
#include <nanobind/stl/map.h>
#include <nanobind/stl/string.h>
#include <nanobind/stl/vector.h>

#include <algorithm>
#include <memory>
#include <mutex>
#include <sstream>
#include <string>
#include <type_traits>
#include <vector>

#include "faust/dsp/llvm-dsp.h"
#include "faust/gui/MapUI.h"

namespace nb = nanobind;
using namespace nb::literals;

static_assert(sizeof(FAUSTFLOAT) == sizeof(float), "nanofaust supports single precision only");

// Audio channels from any buffer-protocol or DLPack object, without conversion: a
// converted copy of outputs would be written and discarded. T is const for inputs.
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
            check(block.shape(0), n, name);
            frames = block.shape(1);
            for (size_t i = 0; i < n; i++) ptrs.push_back(block.data() + i * frames);
            return;
        }
        // A buffer that failed the 2-D cast has the wrong dtype, layout, or mutability.
        if (PyObject_CheckBuffer(obj.ptr()) || !nb::isinstance<nb::sequence>(obj))
            throw nb::type_error(rule.c_str());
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

// libfaust gives later -I paths precedence, so the library dir goes first and user
// paths (e.g. EMBEDDED_DIR) override it.
static std::vector<const char*> make_argv(const std::vector<std::string>& args) {
    std::vector<const char*> argv;
    argv.reserve(args.size() + 2);
    if (!g_library_dir.empty()) {
        argv.push_back("-I");
        argv.push_back(g_library_dir.c_str());
    }
    for (const auto& a : args) argv.push_back(a.c_str());
    return argv;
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
static Factory* make_factory(Create&& create, const std::string& what) {
    std::string error;
    bool wrong_precision = false;
    llvm_dsp_factory* p = faust_nogil([&] {
        llvm_dsp_factory* f = create(error);
        if (f && !single_precision(f)) {
            deleteDSPFactory(f);
            f = nullptr;
            wrong_precision = true;
        }
        return f;
    });
    if (wrong_precision) throw nb::value_error("nanofaust supports single precision only");
    if (!p) throw std::runtime_error(error.empty() ? "cannot create factory from " + what : error);
    return new Factory(p);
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

// LLVM aborts the process on machine code it cannot parse. Rejecting data without an
// object-file header catches wrong-format input; a truncated object still aborts.
static void check_object_header(nb::handle data) {
    Py_buffer view;
    if (PyObject_GetBuffer(data.ptr(), &view, PyBUF_SIMPLE) != 0) throw nb::python_error();
    std::string raw(static_cast<const char*>(view.buf), std::min<Py_ssize_t>(view.len, 4));
    PyBuffer_Release(&view);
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

// MapUI that raises on an unknown key instead of printing to stderr.
struct ParamUI : MapUI {
    FAUSTFLOAT* zone(const std::string& key) {
        for (auto* m : {&fPathZoneMap, &fShortnameZoneMap, &fLabelZoneMap}) {
            auto it = m->find(key);
            if (it != m->end()) return it->second;
        }
        throw nb::key_error(key.c_str());
    }
};

struct Dsp {
    std::unique_ptr<llvm_dsp> ptr;
    ParamUI ui;
    // Serializes state-changing calls on this instance; concurrent compute would race on
    // delay-line indices. set_param stays unlocked, as in any Faust host.
    std::mutex mutex;

    explicit Dsp(llvm_dsp* p) : ptr(p) {
        if (!ptr) throw std::runtime_error("cannot create DSP instance");
        ptr->buildUserInterface(&ui);
    }
    ~Dsp() {
        std::lock_guard<std::mutex> lock(g_faust);
        ptr.reset();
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
        nogil([&] { ptr->compute(int(count), in_ptrs, out.ptrs.data()); });
    }
};

NB_MODULE(_core, m) {
    m.doc() = "Minimal wrapper of the libfaust LLVM backend";

    m.def("_set_library_dir", [](const std::string& d) { faust_nogil([&] { g_library_dir = d; }); });
    m.def("version", &getCLibFaustVersion, "libfaust version.");
    m.def("machine_target", [] { return faust_nogil(getDSPMachineTarget); },
          "LLVM target (triple:cpu) of this machine.");

    nb::class_<Factory>(m, "Factory", "A Faust program compiled to native code by LLVM.")
        .def_static(
            "from_string",
            [](const std::string& code, const std::string& name,
               const std::vector<std::string>& args, int opt_level) {
                return make_factory(
                    [&](std::string& error) {
                        auto argv = make_argv(args);  // reads g_library_dir under g_faust
                        return createDSPFactoryFromString(name, code, int(argv.size()),
                                                          argv.data(), kHostTarget, error,
                                                          opt_level);
                    },
                    "string");
            },
            "code"_a, "name"_a = "nanofaust", "args"_a = std::vector<std::string>{},
            "opt_level"_a = -1, "Compile Faust source. opt_level -1 means maximum.")
        .def_static(
            "from_file",
            [](const std::string& path, const std::vector<std::string>& args,
               int opt_level) {
                return make_factory(
                    [&](std::string& error) {
                        auto argv = make_argv(args);
                        return createDSPFactoryFromFile(path, int(argv.size()), argv.data(),
                                                        kHostTarget, error, opt_level);
                    },
                    "file '" + path + "'");
            },
            "path"_a, "args"_a = std::vector<std::string>{}, "opt_level"_a = -1,
            "Compile a Faust source file.")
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
            "Load a factory from machine code (bytes-like) made on this machine.")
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
            [](Factory& f) {
                return new Dsp(faust_nogil([&] { return f.ptr->createDSPInstance(); }));
            },
            nb::keep_alive<0, 1>(), "Create a DSP instance.");

    nb::class_<Dsp>(m, "Dsp", "An instance of a compiled Faust program.")
        .def_prop_ro("num_inputs", [](Dsp& d) { return d.ptr->getNumInputs(); })
        .def_prop_ro("num_outputs", [](Dsp& d) { return d.ptr->getNumOutputs(); })
        .def_prop_ro("sample_rate", [](Dsp& d) { return d.ptr->getSampleRate(); })
        .def("init", [](Dsp& d, int sr) { d.nogil([&] { d.ptr->init(sr); }); }, "sample_rate"_a,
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
}
