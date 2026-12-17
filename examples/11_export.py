"""Translate Faust source to C++, draw its block diagram, and inline its imports.

Run: uv run python examples/11_export.py [out_dir]
"""

import sys
from pathlib import Path

from nanofaust import expand, generate, write_svg

SOURCE = 'import("stdfaust.lib"); process = os.osc(440) * 0.1;'

out = (
    Path(sys.argv[1])
    if len(sys.argv) > 1
    else Path(__file__).parent.parent / "build" / "out"
)
out.mkdir(parents=True, exist_ok=True)

(out / "tone.h").write_text(generate(SOURCE, "cpp", args=["-cn", "Tone"]))
print("C++ class: ", out / "tone.h")
print("diagram:   ", write_svg(SOURCE, out, "tone"))
(out / "tone.dsp").write_text(expand(SOURCE))
print("no imports:", out / "tone.dsp")
