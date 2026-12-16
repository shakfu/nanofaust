"""Compile and render on worker threads; compile and compute release the GIL.

libfaust serializes compiles internally, so the gain from threads is in compute
(separate instances run in parallel) and in keeping the main thread responsive
while a compile runs.

Run: uv run python examples/06_threads.py
"""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from nanofaust import Dsp, Factory

SOURCE = 'import("stdfaust.lib"); process = dm.zita_light;'
FRAMES = 1_000_000
VOICES = 4

# 1. Compile in the background while the main thread keeps running Python.
result: list[Factory] = []
worker = threading.Thread(
    target=lambda: result.append(Factory.from_string(SOURCE, "zita"))
)
ticks = 0
worker.start()
while worker.is_alive():
    ticks += 1  # pure Python work; only possible because the compile released the GIL
worker.join()
factory = result[0]
print(f"main thread ran {ticks:,} loop iterations during the compile")


# 2. Render several instances, sequentially and then on threads.
def render(dsp: Dsp) -> np.ndarray:
    inp = np.random.default_rng(0).standard_normal((2, FRAMES)).astype(np.float32)
    out = np.zeros((2, FRAMES), dtype=np.float32)
    dsp.compute(inp, out)
    return out


def make() -> list[Dsp]:
    dsps = [factory.create_dsp() for _ in range(VOICES)]
    for d in dsps:
        d.init(48000)
    return dsps


t = time.perf_counter()
sequential = [render(d) for d in make()]
t_seq = time.perf_counter() - t

t = time.perf_counter()
with ThreadPoolExecutor(VOICES) as pool:
    parallel = list(pool.map(render, make()))
t_par = time.perf_counter() - t

assert all(np.array_equal(a, b) for a, b in zip(sequential, parallel))
print(
    f"{VOICES} x {FRAMES:,} frames: sequential {t_seq * 1000:.0f} ms, threads {t_par * 1000:.0f} ms"
)
print(f"speedup {t_seq / t_par:.1f}x, identical output")
