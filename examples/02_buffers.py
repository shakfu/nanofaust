"""The buffer forms Dsp.compute accepts.

Each side of compute(inputs, outputs) is either one C-contiguous float32 buffer
shaped (channels, frames), or a sequence of 1-D float32 buffers, one per channel.
Buffers are never copied or converted.

Run: uv run python examples/02_buffers.py
"""

import array
from typing import Any

import numpy as np

from nanofaust import Factory

# Two inputs, two outputs: left halved, right doubled.
dsp = Factory.from_string("process = *(0.5), *(2);", "lr").create_dsp()
dsp.init(48000)
N = 4

# 1. numpy, 2-D (channels, frames).
inp = np.ones((2, N), dtype=np.float32)
out = np.zeros((2, N), dtype=np.float32)
dsp.compute(inp, out)
print("numpy 2-D:      ", out.tolist())

# 2. Planar stdlib buffers: array.array per channel, no numpy needed.
left, right = array.array("f", [0.0] * N), array.array("f", [0.0] * N)
dsp.compute([array.array("f", [1.0] * N)] * 2, [left, right])
print("array.array:    ", left.tolist(), right.tolist())

# 3. A 2-D memoryview over one flat buffer.
flat = array.array("f", [0.0] * 2 * N)
block = memoryview(flat).cast("B").cast("f", (2, N))
dsp.compute(inp, block)
print("2-D memoryview: ", flat.tolist())

# 4. Read-only input: a memoryview over bytes.
ro = memoryview(array.array("f", [3.0] * N).tobytes()).cast("f")
dsp.compute([ro, ro], [left, right])
print("read-only input:", left.tolist(), right.tolist())

# 5. Mixed forms, and zero-copy channel slices of a numpy array.
interleaved = np.zeros((2 * N,), dtype=np.float32)
dsp.compute(inp, [interleaved[:N], interleaved[N:]])
print("numpy slices:   ", interleaved.tolist())

# Rejected: buffers that would need conversion raise instead of computing into a copy.
bad: Any
for label, bad in [
    ("float64", np.zeros((2, N))),
    ("strided", np.zeros((2, 2 * N), dtype=np.float32)[:, ::2]),
    ("read-only output", [ro, ro]),
]:
    try:
        dsp.compute(inp, bad)
    except TypeError as e:
        print(f"{label:>16}: TypeError: {str(e)[:60]}...")
