// MIDI ports, through libremidi.

#pragma once

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

// Names of the ports that send MIDI to this process, or receive it, hardware and software.
std::vector<std::string> midi_input_names();
std::vector<std::string> midi_output_names();

// Open input ports. receive gets one whole message per call, on a system thread.
class MidiReceiver {
public:
    using Receive = std::function<void(const uint8_t*, size_t)>;

    // name "" opens every port. Throws std::invalid_argument for an unknown name.
    // create makes a new port with this name instead, which other programs see.
    MidiReceiver(const std::string& name, Receive receive, bool create = false);
    ~MidiReceiver();  // receive is not called afterwards

    std::vector<std::string> names;

private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};

// An open output port. name and create are as above, but "" is an unknown name.
class MidiSender {
public:
    explicit MidiSender(const std::string& name, bool create = false);
    ~MidiSender();
    bool send(const uint8_t* data, size_t size);

private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};
