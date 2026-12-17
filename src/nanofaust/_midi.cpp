// MIDI ports. In its own file because libremidi is slow to compile.
// The LIBREMIDI_* options are set in CMakeLists.txt.

#include "_midi.hpp"

#include <libremidi/libremidi.hpp>

#include <stdexcept>
#include <utility>

// Keeps the first error libremidi reports, because its constructors do not throw.
struct ErrorLog {
    // Shared, because libremidi objects keep the callback for longer than the log.
    std::shared_ptr<std::string> first = std::make_shared<std::string>();

    auto callback() const {
        return [first = first](std::string_view text, const libremidi::source_location&) {
            if (first->empty()) *first = text;
        };
    }
    void check(const std::string& action) const {
        if (first->empty()) return;
        std::string hint;
#if defined(LIBREMIDI_COREMIDI)
        // Seen when the last MIDI program quit moments ago. Retrying in this process fails.
        if (first->find("creating MIDI client") != std::string::npos)
            hint = ". The macOS MIDI service did not respond; restart this program";
#endif
        throw std::runtime_error("cannot " + action + ": " + *first + hint);
    }
};

// ALSA port names can be as vague as "output", so the client name is added if missing.
static std::string port_name(const libremidi::port_information& p) {
#if defined(LIBREMIDI_ALSA)
    if (p.port_name.rfind(p.device_name, 0) != 0) return p.device_name + " " + p.port_name;
#endif
    return p.display_name.empty() ? p.port_name : p.display_name;
}

// Return get(observer), a list of ports.
template <typename Get>
static auto list_ports(Get get) {
    ErrorLog errors;
    libremidi::observer_configuration cfg;
    cfg.on_error = errors.callback();
    cfg.track_virtual = true;
    cfg.notify_in_constructor = false;
#if defined(LIBREMIDI_COREMIDI)
    // Without a callback, libremidi opens no client, and a failed service looks like no ports.
    cfg.input_added = [](const libremidi::input_port&) {};
#endif
    libremidi::observer observer(cfg);
    // libremidi falls back to a dummy backend with no ports.
    if (observer.get_current_api() == libremidi::API::DUMMY)
        throw std::runtime_error("MIDI is not available on this machine");
    errors.check("list MIDI ports");
    return get(observer);
}

static auto input_ports() {
    return list_ports([](auto& o) { return o.get_input_ports(); });
}

static auto output_ports() {
    return list_ports([](auto& o) { return o.get_output_ports(); });
}

template <typename Ports>
static std::vector<std::string> names_of(const Ports& ports) {
    std::vector<std::string> names;
    for (const auto& p : ports) names.push_back(port_name(p));
    return names;
}

std::vector<std::string> midi_input_names() { return names_of(input_ports()); }
std::vector<std::string> midi_output_names() { return names_of(output_ports()); }

[[noreturn]] static void unknown_port(const char* kind, const std::string& name,
                                      const std::vector<std::string>& names) {
    std::string known;
    for (const auto& n : names) known += (known.empty() ? "'" : ", '") + n + "'";
    throw std::invalid_argument("no MIDI " + std::string(kind) + " '" + name +
                                "', available: " + (known.empty() ? "none" : known));
}

static void check_open(const stdx::error& error, const std::string& name) {
    if (error != stdx::error{}) throw std::runtime_error("cannot open MIDI port '" + name + "'");
}

struct MidiReceiver::Impl {
    Receive receive;
    std::vector<std::unique_ptr<libremidi::midi_in>> inputs;

    libremidi::midi_in& add(const std::string& name) {
        ErrorLog errors;
        libremidi::input_configuration cfg;
        cfg.on_message = [this](libremidi::message&& m) { receive(m.bytes.data(), m.bytes.size()); };
        cfg.on_error = errors.callback();
        cfg.ignore_timing = false;  // MIDI clock
        cfg.timestamps = libremidi::timestamp_mode::NoTimestamp;
        inputs.push_back(std::make_unique<libremidi::midi_in>(cfg));
        errors.check("open MIDI port '" + name + "'");
        return *inputs.back();
    }
};

MidiReceiver::MidiReceiver(const std::string& name, Receive receive, bool create) : impl(new Impl) {
    impl->receive = std::move(receive);
    if (create) {
        check_open(impl->add(name).open_virtual_port(name), name);
        names = {name};
        return;
    }
    auto ports = input_ports();
    for (const auto& port : ports) {
        std::string n = port_name(port);
        if (!name.empty() && n != name) continue;
        check_open(impl->add(n).open_port(port, "nanofaust"), n);
        names.push_back(n);
        if (!name.empty()) return;
    }
    if (!name.empty()) unknown_port("input", name, names_of(ports));
    if (names.empty()) throw std::runtime_error("no MIDI inputs found");
}

MidiReceiver::~MidiReceiver() = default;

struct MidiSender::Impl {
    libremidi::midi_out out;
};

MidiSender::MidiSender(const std::string& name, bool create) {
    ErrorLog errors;
    libremidi::output_configuration cfg;
    cfg.on_error = errors.callback();
    impl.reset(new Impl{libremidi::midi_out(cfg)});
    errors.check("open MIDI port '" + name + "'");
    if (create) {
        check_open(impl->out.open_virtual_port(name), name);
        return;
    }
    auto ports = output_ports();
    for (const auto& port : ports) {
        if (port_name(port) != name) continue;
        check_open(impl->out.open_port(port, "nanofaust"), name);
        return;
    }
    unknown_port("output", name, names_of(ports));
}

MidiSender::~MidiSender() = default;

bool MidiSender::send(const uint8_t* data, size_t size) {
    return impl->out.send_message(data, size) == stdx::error{};
}
