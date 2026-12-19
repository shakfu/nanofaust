"""nanofaust: compile Faust to native code with the libfaust LLVM backend.

Example:
    >>> import numpy as np, nanofaust
    >>> f = nanofaust.Factory.from_string('import("stdfaust.lib"); process = os.osc(440);')
    >>> dsp = f.create_dsp()
    >>> dsp.init(48000)
    >>> out = np.zeros((dsp.num_outputs, 256), dtype=np.float32)
    >>> dsp.compute(np.zeros((0, 256), dtype=np.float32), out)
"""

from pathlib import Path

from nanofaust._core import (
    AudioDevice,
    Control,
    Dsp,
    Factory,
    MidiInput,
    MidiOutput,
    _set_library_dir,
    audio_devices,
    expand,
    machine_target,
    midi_inputs,
    midi_outputs,
    resample,
    version,
)
from nanofaust._export import generate, write_svg

LIBRARY_DIR = Path(__file__).parent / "libraries"
"""The bundled Faust libraries, passed as -I on every compile."""
EMBEDDED_DIR = LIBRARY_DIR / "embedded"
"""platform.lib for embedded targets: pass args=["-I", str(EMBEDDED_DIR)]."""
_set_library_dir(str(LIBRARY_DIR))

__all__ = [
    "EMBEDDED_DIR",
    "LIBRARY_DIR",
    "AudioDevice",
    "Control",
    "Dsp",
    "Factory",
    "MidiInput",
    "MidiOutput",
    "audio_devices",
    "expand",
    "generate",
    "machine_target",
    "midi_inputs",
    "midi_outputs",
    "resample",
    "version",
    "write_svg",
]
__version__ = "0.3.0"
