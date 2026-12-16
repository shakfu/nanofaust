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

from nanofaust import _core
from nanofaust._core import Dsp, Factory, _set_library_dir, machine_target, version

# Installed beside _core, which differs from __file__'s directory in editable installs.
LIBRARY_DIR = Path(_core.__file__).parent / "libraries"
_set_library_dir(str(LIBRARY_DIR))

__all__ = ["LIBRARY_DIR", "Dsp", "Factory", "machine_target", "version"]
__version__ = "0.1.0"
