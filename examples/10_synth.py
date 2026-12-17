"""Play a polyphonic synth with a shared reverb from MIDI messages, into a WAV file.

Run: uv run python examples/10_synth.py [out_dir] [--live | --keyboard]
--live plays aloud. --keyboard plays aloud from your MIDI inputs.
"""

import sys
import time
from pathlib import Path

from nanofaust import AudioDevice, Factory, MidiInput

# Voices use the controls named freq, gain, and gate. CC 1 moves the filter cutoff.
SOURCE = """
declare options "[midi:on][nvoices:8]";
import("stdfaust.lib");
freq = hslider("freq", 440, 20, 8000, 0.01);
gain = hslider("gain", 0.5, 0, 1, 0.01);
gate = button("gate");
cutoff = hslider("cutoff [unit:Hz][midi:ctrl 1]", 1500, 200, 8000, 1) : si.smoo;
process = os.sawtooth(freq) * gain * en.adsr(0.01, 0.2, 0.6, 0.4, gate) * 0.2
    : fi.lowpass(2, cutoff) <: _, _;
effect = dm.zita_light;
"""
CHORDS = [(57, 60, 64), (53, 57, 60), (55, 59, 62)]


def main(out: Path, live: bool, keyboard: bool) -> None:
    voice = Factory.from_string(SOURCE, "synth")
    # -pn names the definition to compile instead of process.
    effect = Factory.from_string(SOURCE, "reverb", ["-pn", "effect"])
    dsp = voice.create_dsp(effect=effect)
    dsp.init(48000)
    for c in dsp.controls:
        if "midi" in c.metadata:
            print(f"{c.label}: {c.min:g}..{c.max:g}, {c.metadata}")

    if keyboard:
        with AudioDevice(dsp, block_size=128), MidiInput(dsp) as midi:
            print("playing from", ", ".join(midi.ports))
            input("press Enter to stop\n")
        return

    path = out / "synth.wav"
    with AudioDevice(dsp, backend="" if live else "Null") as audio:
        audio.record(path)
        for i, chord in enumerate(CHORDS):
            dsp.midi([0xB0, 1, 20 + 40 * i])
            for note in chord:
                dsp.midi([0x90, note, 100])
            time.sleep(0.4)
            print(f"chord {i + 1}: {dsp.active_voices} of {dsp.num_voices} voices")
            for note in chord:
                dsp.midi([0x80, note, 0])
        time.sleep(0.8)
    print(f"wrote {path}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    out = Path(args[0]) if args else Path(__file__).parent.parent / "build" / "out"
    out.mkdir(parents=True, exist_ok=True)
    main(out, "--live" in sys.argv, "--keyboard" in sys.argv)
