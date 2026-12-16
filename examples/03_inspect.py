"""Inspect a compiled factory and drive a DSP instance's controls.

Run: uv run python examples/03_inspect.py
"""

import json
from typing import Any

import nanofaust
from nanofaust import Factory

SOURCE = """
declare name "synth";
declare author "nanofaust example";
import("stdfaust.lib");
freq = vslider("h:osc/freq [unit:Hz]", 440, 50, 2000, 1);
gain = vslider("h:osc/gain", 0.5, 0, 1, 0.01);
gate = button("gate");
process = os.sawtooth(freq) * gain * en.adsr(0.01, 0.1, 0.8, 0.2, gate);
"""

print("libfaust", nanofaust.version(), "on", nanofaust.machine_target())

f = Factory.from_string(SOURCE, "synth")
print("name:           ", f.name)
print("sha_key:        ", f.sha_key)
print("compile_options:", f.compile_options)
print("libraries:      ", [p.rsplit("/", 1)[-1] for p in f.library_list])
print("warnings:       ", f.warnings)
print("dsp_code:       ", f.dsp_code.count(chr(10)) + 1, "lines (the source as given)")

# The JSON describes I/O, metadata, and the UI tree.
desc = json.loads(f.json)
print("io:", desc["inputs"], "in,", desc["outputs"], "out")
print(
    "meta:",
    {k: v for m in desc["meta"] for k, v in m.items() if k in ("name", "author")},
)


def walk(items: list[dict[str, Any]], depth: int = 0) -> None:
    for item in items:
        if "items" in item:
            print("  " * depth + f"[{item['type']}] {item['label']}")
            walk(item["items"], depth + 1)
        else:
            rng = (
                f" init={item['init']} range={item['min']}..{item['max']}"
                if "min" in item
                else ""
            )
            print("  " * depth + f"{item['type']:>8} {item['address']}{rng}")


walk(desc["ui"])

# Controls on an instance: full path, short name, or label all work.
dsp = f.create_dsp()
dsp.init(48000)
print("params:", dsp.params)
dsp.set_param("/synth/osc/freq", 220)  # full path
dsp.set_param("gain", 0.1)  # label
dsp.set_param("gate", 1)
print("after set:", dsp.params)
dsp.instance_reset_user_interface()  # back to declared defaults
print("after reset:", dsp.params)
try:
    dsp.get_param("cutoff")
except KeyError as e:
    print("unknown control -> KeyError", e)
