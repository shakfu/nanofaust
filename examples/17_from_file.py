"""Compile a .dsp file that imports a library from its own directory (stdlib only).

Imports resolve next to the file, as with the faust CLI, from any working directory.

Run: uv run python examples/17_from_file.py
"""

import array
import math
from pathlib import Path

from nanofaust import LIBRARY_DIR, Factory

DSP = Path(__file__).parent / "dsp" / "tremolo.dsp"
SR = 48000

factory = Factory.from_file(str(DSP))
print(f"{factory.name} from {DSP.name}")
for lib in factory.library_list:
    if not Path(lib).is_relative_to(LIBRARY_DIR):
        print("local library:", lib)

dsp = factory.create_dsp()
dsp.init(SR)
print("controls:", dsp.params)

# Half a second, in 25 ms blocks: the level rises and falls at the tremolo rate (5 Hz).
block = SR // 40
left, right = array.array("f", bytes(4 * block)), array.array("f", bytes(4 * block))
for _ in range(20):
    dsp.compute([], [left, right])
    rms = math.sqrt(sum(s * s for s in left) / block)
    print(f"{rms:.3f} {'#' * int(rms * 400)}")
