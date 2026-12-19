"""Load an audio file with Faust's soundfile primitive and render it at two speeds.

Run: uv run python examples/09_soundfile.py [out_dir]
"""

import array
import itertools
import math
import sys
import wave
from pathlib import Path

from nanofaust import Factory

SR = 48000
# init resamples the file to the DSP rate, so rate / ma.SR is 1. With
# create_dsp(resample=False) the file keeps its own rate, and the ratio corrects the speed.
SOURCE = """
import("stdfaust.lib");
speed = hslider("speed", 1, 0, 4, 0.01);
file = soundfile("sound[url:{'tone.wav'}]", 1);
length = 0, 0 : file : _, !, !;
rate = 0, 0 : file : !, _, !;
index = (+(speed * rate / ma.SR) ~ _) : mem : min(length - 1) : int;  // mem: start at 0
process = 0, index : file : !, !, _;
"""


def write_tone(path: Path, sample_rate: int) -> None:
    samples = array.array(
        "h",
        (
            int(16384 * math.sin(2 * math.pi * 440 * i / sample_rate))
            for i in range(sample_rate // 2)
        ),
    )
    if sys.byteorder == "big":
        samples.byteswap()  # WAV is little-endian
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(samples.tobytes())


def main(out: Path) -> None:
    write_tone(out / "tone.wav", 44100)
    dsp = Factory.from_string(SOURCE, "player").create_dsp(soundfile_dirs=[str(out)])
    for speed in (1.0, 2.0):
        dsp.init(SR)
        dsp.set_param("speed", speed)
        block = array.array("f", bytes(4 * SR // 4))  # a quarter second
        dsp.compute([], [block])
        # Time from the first to the last upward zero crossing, which does not depend on
        # where the block ends.
        ups = [i for i, (a, b) in enumerate(itertools.pairwise(block)) if a < 0 <= b]
        print(f"speed {speed}: about {(len(ups) - 1) * SR / (ups[-1] - ups[0]):.0f} Hz")


if __name__ == "__main__":
    out = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).parent.parent / "build" / "out"
    )
    out.mkdir(parents=True, exist_ok=True)
    main(out)
