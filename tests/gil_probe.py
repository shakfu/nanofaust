"""Check that compile and compute release the GIL. Run by test_gil_released.

Needs the GIL enabled (PYTHON_GIL=1 on free-threaded builds). A 10 s switch interval
stops the interpreter from handing the GIL over on a timer, so the main thread can
only run while a worker is inside fn if fn releases the GIL itself.
"""

import sys
import threading
from collections.abc import Callable

import numpy as np

from nanofaust import Factory

ZITA = 'import("stdfaust.lib"); process = dm.zita_light;'


def runs_without_gil(fn: Callable[[], object]) -> bool:
    done = False

    def work() -> None:
        nonlocal done
        fn()
        done = True

    old = sys.getswitchinterval()
    sys.setswitchinterval(10)
    try:
        t = threading.Thread(target=work)
        t.start()  # blocks until the worker starts, then waits for the GIL
        overlapped = not done
        t.join()
    finally:
        sys.setswitchinterval(old)
    return overlapped


def label(released: bool) -> str:
    return "released" if released else "held"


if __name__ == "__main__":
    if not getattr(sys, "_is_gil_enabled", lambda: True)():
        sys.exit("gil_probe.py needs the GIL enabled; run with PYTHON_GIL=1")
    # Control: pure Python holds the GIL, so the probe must report "held".
    print("python:" + label(runs_without_gil(lambda: sum(range(3_000_000)))))
    print(
        "compile:" + label(runs_without_gil(lambda: Factory.from_string(ZITA, "zita")))
    )
    dsp = Factory.from_string(ZITA, "zita2").create_dsp()
    dsp.init(48000)
    frames = 3_000_000
    inp = np.zeros((2, frames), dtype=np.float32)
    out = np.zeros((2, frames), dtype=np.float32)
    print("compute:" + label(runs_without_gil(lambda: dsp.compute(inp, out))))
