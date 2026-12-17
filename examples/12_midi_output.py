"""Play another program or instrument from a Faust sequencer, over MIDI.

Bargraphs with [midi:...] metadata send their value when it changes.

Run: uv run python examples/12_midi_output.py [--port NAME]
Without a port, it lists the available ones.
"""

import sys
import time

from nanofaust import AudioDevice, Factory, MidiOutput, midi_outputs

# An 8-step arpeggio on MIDI channel 1: one bargraph per note, showing its velocity.
# The audio is silent; attach keeps the unused bargraphs in the program.
SOURCE = """
import("stdfaust.lib");
step = ba.pulse_countup_loop(8, 1, ba.pulse(ba.sec2samp(0.15))) % 8;
on(n) = step == n;
note(key, x) = x * 100 : hbargraph("key%key [midi:keyon %key 1]", 0, 127);
notes = note(57, on(0)), note(60, on(1) | on(7)), note(64, on(2) | on(6)),
    note(69, on(3) | on(5)), note(72, on(4)) :> _;
process = attach(0, notes);
"""


def main(port: str | None) -> None:
    dsp = Factory.from_string(SOURCE, "arpeggio").create_dsp()
    dsp.init(48000)
    print("sends:", ", ".join(c.metadata["midi"] for c in dsp.controls))
    if port is None:
        try:
            print("ports:", midi_outputs())
        except RuntimeError as e:  # such as a container
            print(e)
        return
    with AudioDevice(dsp, block_size=128), MidiOutput(dsp, port=port):
        time.sleep(5)


if __name__ == "__main__":
    i = sys.argv.index("--port") + 1 if "--port" in sys.argv else 0
    main(sys.argv[i] if i else None)
