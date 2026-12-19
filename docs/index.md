# nanofaust

Compile Faust programs to native code with the libfaust LLVM backend. Run them on buffers,
audio devices, and MIDI ports.

```sh
pip install nanofaust
```

```python
import numpy as np
from nanofaust import Factory

f = Factory.from_string('import("stdfaust.lib"); process = os.osc(440);')
dsp = f.create_dsp()
dsp.init(48000)
out = np.zeros((dsp.num_outputs, 256), dtype=np.float32)
dsp.compute(np.zeros((dsp.num_inputs, 256), dtype=np.float32), out)
```

- [Python API](api.md): every class and function, from the package's docstrings.
- [Command line](cli.md): the `nanofaust` command, also run as `python3 -m nanofaust`.

The [README](https://github.com/shakfu/nanofaust#readme) covers threading, soundfiles,
polyphony, MIDI, and building from source.
