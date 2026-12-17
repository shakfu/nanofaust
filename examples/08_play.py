"""Play a DSP on an output device, changing a control from Python.

The DSP runs on a native audio thread that never takes the GIL.

Run: uv run python examples/08_play.py [--output NAME | --null]
--null needs no audio hardware.
"""

import argparse
import time

from nanofaust import AudioDevice, Factory, audio_devices

SOURCE = """
import("stdfaust.lib");
freq = hslider("freq", 220, 50, 2000, 1) : si.smoo;
process = os.osc(freq) * 0.1 <: _, _;
"""

parser = argparse.ArgumentParser()
parser.add_argument("--output", default="", help="device name; default: OS default")
parser.add_argument("--null", action="store_true", help="run without audio hardware")
args, _ = parser.parse_known_args()  # `make example` also passes an output directory
backend = "Null" if args.null else ""

print("output devices:", audio_devices(backend)["output"])
dsp = Factory.from_string(SOURCE, "play").create_dsp()
dsp.init(48000)

with AudioDevice(dsp, output=args.output, backend=backend) as audio:
    print(
        f"playing on {audio.output} at {dsp.sample_rate} Hz (hardware: {audio.native_sample_rate} Hz)"
    )
    for freq in (220, 275, 330, 440):
        dsp.set_param("freq", freq)
        time.sleep(0.4)
print(f"skipped periods: {audio.skipped}")
