"""Play a WAV file as it is, then again through each of four Faust effects.

Run: uv run python examples/13_effect.py [--file PATH] [--output NAME | --null]
--null needs no audio hardware.
"""

import argparse
import time
import wave
from pathlib import Path

from nanofaust import AudioDevice, Factory

WAV = Path(__file__).parent / "wavs" / "tr-amazing-short.wav"
# The player outputs silence after the file ends, so effects can decay.
SOURCE = """
import("stdfaust.lib");
file = soundfile("sound[url:{'%s'}]", 2);
length = 0, 0 : file : _, !, !, !;
rate = 0, 0 : file : !, _, !, !;
pos = ba.time * (rate / ma.SR);  // ba.time * rate overflows int32
on = pos < length;
dry = 0, int(min(pos, length - 1)) : file : !, !, *(on), *(on);
echo = dry : par(i, 2, ef.echo(1, 0.25, 0.4) * 0.6);
reverb = dry <: si.bus(2), re.zita_rev1_stereo(40, 200, 6000, 3, 2, 192000) :> *(0.6), *(0.6);
sweep(f) = 2 + 150 * (1 + os.osc(f));  // delay in samples
flanger = dry : pf.flanger_stereo(512, sweep(0.25), sweep(0.3), 0.8, 0.5, 0) : *(0.6), *(0.6);
pitch = dry : par(i, 2, ef.transpose(2048, 512, 7));  // up a fifth
"""
# Definition to compile, and seconds to keep playing after the file ends.
EFFECTS = [
    ("dry", 0.0),
    ("echo", 1.5),
    ("reverb", 3.0),
    ("flanger", 0.0),
    ("pitch", 0.1),
]


parser = argparse.ArgumentParser()
parser.add_argument("--file", type=Path, default=WAV, help="a stereo WAV file")
parser.add_argument("--output", default="", help="device name; default: OS default")
parser.add_argument("--null", action="store_true", help="run without audio hardware")
args, _ = parser.parse_known_args()  # `make example` also passes an output directory
backend = "Null" if args.null else ""

with wave.open(str(args.file)) as w:
    seconds = w.getnframes() / w.getframerate()
source = SOURCE % args.file.name
for name, tail in EFFECTS:
    factory = Factory.from_string(source, name, ["-pn", name])
    dsp = factory.create_dsp(soundfile_dirs=[str(args.file.parent)])
    dsp.init(48000)
    with AudioDevice(dsp, output=args.output, backend=backend) as audio:
        print(f"{name}: {seconds:.1f} s on {audio.output}")
        time.sleep(seconds + tail)
    print(f"skipped periods: {audio.skipped}")
