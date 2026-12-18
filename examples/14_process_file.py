"""Run a WAV file through a Faust effect offline, block by block, into a new WAV (stdlib only).

The DSP runs at the file's own rate, so nothing is resampled. A filter sweep is
automated from Python between blocks.

Run: uv run python examples/14_process_file.py [out_dir] [--file PATH]
"""

import argparse
import array
import sys
import wave
from pathlib import Path

from nanofaust import Factory

WAV = Path(__file__).parent / "wavs" / "tr-amazing-short.wav"
# One resonant lowpass and echo per channel; %d is the channel count.
SOURCE = """
import("stdfaust.lib");
cutoff = hslider("cutoff [unit:Hz]", 1000, 100, 10000, 1) : si.smoo;
process = par(i, %d, fi.resonlp(cutoff, 3, 0.5) : ef.echo(1, 0.25, 0.4));
"""
BLOCK = 4096
TAIL = 1.5  # seconds of silence fed in after the file, for the echo to decay


def main(src: Path, out: Path) -> None:
    with wave.open(str(src)) as r:
        if r.getsampwidth() != 2:
            sys.exit(f"{src}: only 16-bit PCM is supported")
        channels, rate, frames = r.getnchannels(), r.getframerate(), r.getnframes()
        pcm = array.array("h", r.readframes(frames))
    if sys.byteorder == "big":
        pcm.byteswap()  # WAV is little-endian

    dsp = Factory.from_string(SOURCE % channels, "filter_echo").create_dsp()
    dsp.init(rate)
    print(f"{src.name}: {channels} ch, {rate} Hz, {frames / rate:.1f} s")

    # Planar input, one float32 buffer per channel, with silence appended for the tail.
    total = frames + int(TAIL * rate)
    pad = [0.0] * (total - frames)
    inputs = [
        array.array("f", [s / 32768 for s in pcm[c::channels]] + pad)
        for c in range(channels)
    ]
    outputs = [array.array("f", bytes(4 * total)) for _ in range(channels)]
    ins = [memoryview(b) for b in inputs]
    outs = [memoryview(b) for b in outputs]

    for start in range(0, total, BLOCK):
        end = min(start + BLOCK, total)
        # Sweep the cutoff from 200 Hz to 8 kHz, exponentially, over the file.
        dsp.set_param("cutoff", 200 * 40 ** min(start / frames, 1))
        dsp.compute([b[start:end] for b in ins], [b[start:end] for b in outs])

    peak = max(max(map(abs, b)) for b in outputs)
    result = array.array(
        "h",
        (int(max(-1.0, min(1.0, s)) * 32767) for frame in zip(*outputs) for s in frame),
    )
    if sys.byteorder == "big":
        result.byteswap()
    path = out / f"{src.stem}-processed.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(result.tobytes())
    print(f"wrote {path} ({total} frames, peak {peak:.3f})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "out",
        nargs="?",
        type=Path,
        default=Path(__file__).parent.parent / "build" / "out",
    )
    parser.add_argument("--file", type=Path, default=WAV, help="a 16-bit PCM WAV file")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    main(args.file, args.out)
