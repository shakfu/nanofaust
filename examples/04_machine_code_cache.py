"""Cache compiled machine code and reload it without recompiling.

Compiling runs the Faust compiler and LLVM's optimizer and code generator.
Factory.to_machine() returns the result as a native object file. Saving it and
loading it with Factory.from_machine() skips both steps, and does not need the
Faust libraries at load time.

The machine code only runs on the CPU and libfaust version that produced it, so
the cache key includes nanofaust.machine_target() and nanofaust.version().
Only load files you wrote yourself: LLVM aborts the process on a corrupt object.

Run: uv run python examples/04_machine_code_cache.py [out_dir]
"""

import hashlib
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

import numpy as np

import nanofaust
from nanofaust import Factory

SOURCE = 'import("stdfaust.lib"); process = dm.zita_light;'


def cache_path(cache: Path, source: str) -> Path:
    key = f"{nanofaust.version()}|{nanofaust.machine_target()}|{source}"
    return cache / (hashlib.sha1(key.encode()).hexdigest() + ".o")


def load(cache: Path, source: str) -> Factory:
    path = cache_path(cache, source)
    if path.exists():
        return Factory.from_machine(path.read_bytes())
    f = Factory.from_string(source, "zita")
    path.write_bytes(f.to_machine())
    return f


def impulse_response(f: Factory, frames: int = 4096) -> np.ndarray:
    dsp = f.create_dsp()
    dsp.init(48000)
    inp = np.zeros((dsp.num_inputs, frames), dtype=np.float32)
    inp[:, 0] = 1.0
    out = np.zeros((dsp.num_outputs, frames), dtype=np.float32)
    dsp.compute(inp, out)
    return out


T = TypeVar("T")


def timed(fn: Callable[[], T]) -> tuple[T, float]:
    t = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - t) * 1000


def main(out: Path) -> None:
    cache = out / "cache"
    cache.mkdir(parents=True, exist_ok=True)
    cache_path(cache, SOURCE).unlink(missing_ok=True)

    compiled, t_compile = timed(lambda: load(cache, SOURCE))  # miss: compile and store
    path = cache_path(cache, SOURCE)
    print(
        f"compile from source: {t_compile:7.1f} ms -> {path.name} ({path.stat().st_size} bytes)"
    )
    reference = impulse_response(compiled)
    bitcode, ir = compiled.to_bitcode(), compiled.to_ir()
    # libfaust caches live factories by key; drop this one so the loads below are real.
    del compiled

    loaded, t_load = timed(lambda: load(cache, SOURCE))  # hit: machine code from disk
    print(f"load machine code:   {t_load:7.1f} ms")
    print("identical output:", np.array_equal(reference, impulse_response(loaded)))
    del loaded

    # Bitcode and IR are LLVM's portable forms. Loading them skips the Faust compiler
    # but still runs LLVM code generation.
    (out / "zita.bc").write_bytes(bitcode)  # readable by llvm-dis and clang
    (out / "zita.ll").write_text(ir)
    _, t_bc = timed(lambda: Factory.from_bitcode(bitcode))
    _, t_ir = timed(lambda: Factory.from_ir(ir))
    print(f"load bitcode:        {t_bc:7.1f} ms ({len(bitcode)} bytes)")
    print(f"load IR:             {t_ir:7.1f} ms ({len(ir)} chars)")


if __name__ == "__main__":
    out = (
        Path(sys.argv[1])
        if len(sys.argv) > 1
        else Path(__file__).parent.parent / "build" / "out"
    )
    main(out)
