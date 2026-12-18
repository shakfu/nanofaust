"""What compile errors raise, and how to read compiler warnings.

Run: uv run python examples/16_errors.py
"""

from nanofaust import Factory

# The name passed to from_string prefixes errors that have a line number.
BROKEN = {
    "syntax": "process = +(1;",
    "undefined": "process = foo;",
    "arity": "process = _, _ : _;",  # 2 outputs into 1 input
    "import": 'import("missing.lib"); process = _;',
}
for name, code in BROKEN.items():
    try:
        Factory.from_string(code, name)
    except RuntimeError as e:
        print(f"{name}: RuntimeError: {' / '.join(str(e).splitlines()[:2])}")

try:
    Factory.from_string("process = _;", "flags", ["-bogus"])
except ValueError as e:
    print(f"flags: ValueError: {e}")

# Warnings are collected only with -wall. The analysis is conservative: -wall also
# flags some correct code, including os.osc from stdfaust.lib.
TABLE = "process = rdtable(waveform{0, 1, 2, 3}, 10);"  # index 10 of 4 entries
for args in ([], ["-wall"]):
    warnings = Factory.from_string(TABLE, "table", args).warnings
    print(f"args={args}: {len(warnings)} warning(s)")
    for w in warnings:
        print(" ", w.strip()[:100])
