"""Compile Faust source, automate a control, and render a stereo WAV (stdlib only).

Run: uv run python examples/01_render_wav.py [out_dir]
"""

import array
import sys
import wave
from pathlib import Path

from nanofaust import Factory

SOURCE = """
import("stdfaust.lib");
freq = hslider("freq", 440, 50, 2000, 1);
gain = hslider("gain", 0.2, 0, 1, 0.01);
process = os.osc(freq) * gain <: _, _;
"""
SR = 48000
FRAMES = SR  # one second
BLOCK = 512


def main(out: Path) -> None:
    dsp = Factory.from_string(SOURCE, "sweep").create_dsp()
    dsp.init(SR)
    print("controls:", dsp.params)

    # Planar output: one float32 buffer per channel.
    left = array.array("f", bytes(4 * FRAMES))
    right = array.array("f", bytes(4 * FRAMES))
    lv, rv = memoryview(left), memoryview(right)

    # Render in blocks, changing a control between blocks. memoryview slices
    # write straight into the full buffers without copying.
    for start in range(0, FRAMES, BLOCK):
        end = min(start + BLOCK, FRAMES)
        dsp.set_param("freq", 220 + 660 * start / FRAMES)
        dsp.compute([], [lv[start:end], rv[start:end]])

    pcm = array.array(
        "h",
        (
            int(max(-1.0, min(1.0, s)) * 32767)
            for pair in zip(left, right)
            for s in pair
        ),
    )
    if sys.byteorder == "big":
        pcm.byteswap()  # WAV is little-endian
    path = out / "sweep.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    print(f"wrote {path} ({FRAMES} frames, peak {max(map(abs, left)):.3f})")


if __name__ == "__main__":
    out = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).parent.parent / "build" / "out"
    )
    out.mkdir(parents=True, exist_ok=True)
    main(out)
