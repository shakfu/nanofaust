"""Run live input, such as a microphone, through a Faust echo, and meter its level.

The device opens an input because the DSP has one. Use headphones: speakers
feed the echo back into the microphone.

Run: uv run python examples/15_live_input.py [--input NAME] [--output NAME]
     [--seconds N] [--null]
--null needs no audio hardware; its input is silence.
"""

import argparse
import time

from nanofaust import AudioDevice, Factory, audio_devices

# Mono in, stereo out. The bargraph reports the input level to Python; bargraphs
# do not clamp to their range, so max(-60) does.
SOURCE = """
import("stdfaust.lib");
level = an.amp_follower(0.2) : ba.linear2db : max(-60) : vbargraph("level [unit:dB]", -60, 0);
mix = hslider("mix", 0.5, 0, 1, 0.01);
wet = fi.highpass(2, 150) : ef.echo(1, 0.3, 0.5);
process = _ <: attach(_, level) <: _, wet : *(1 - mix), *(mix) :> _ <: _, _;
"""

parser = argparse.ArgumentParser()
parser.add_argument("--input", default="", help="device name; default: OS default")
parser.add_argument("--output", default="", help="device name; default: OS default")
parser.add_argument("--seconds", type=float, default=10.0)
parser.add_argument("--null", action="store_true", help="run without audio hardware")
args, _ = parser.parse_known_args()  # `make example` also passes an output directory
backend = "Null" if args.null else ""

print("input devices:", audio_devices(backend)["input"])
dsp = Factory.from_string(SOURCE, "live_echo").create_dsp()
dsp.init(48000)

with AudioDevice(dsp, input=args.input, output=args.output, backend=backend) as audio:
    print(f"{audio.input} -> {audio.output}")
    end = time.monotonic() + args.seconds
    while time.monotonic() < end:
        time.sleep(0.5)
        level = dsp.get_param("level")
        print(f"input {level:6.1f} dB {'#' * int((level + 60) / 2)}")
print(f"skipped periods: {audio.skipped}")
