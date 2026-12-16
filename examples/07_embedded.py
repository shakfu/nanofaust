"""Swap in Faust's embedded-target platform.lib with an -I path.

nanofaust passes its bundled libraries as -I on every compile. A -I path in args
takes precedence, so args=["-I", str(EMBEDDED_DIR)] replaces platform.lib with the
embedded variant: SR is fixed at 48000 at compile time and oscillator tables
shrink from 65536 to 256 entries.

Run: uv run python examples/07_embedded.py
"""

import array

import nanofaust
from nanofaust import Factory

SOURCE = 'import("stdfaust.lib"); process = ma.SR;'

for label, args in [("generic", []), ("embedded", ["-I", str(nanofaust.EMBEDDED_DIR)])]:
    f = Factory.from_string(SOURCE, f"sr_{label}", args)
    dsp = f.create_dsp()
    dsp.init(44100)
    out = array.array("f", [0.0])
    dsp.compute([], [out])
    platform = next(p for p in f.library_list if p.endswith("platform.lib"))
    print(f"{label:>8}: init(44100) -> ma.SR = {out[0]:.0f}  ({platform})")
