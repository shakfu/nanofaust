# nanofaust

Minimal nanobind wrapper of the [Faust](https://faust.grame.fr) LLVM backend. `libfaustwithllvm.a` is linked statically, so the wheel has no runtime dependency on Faust or LLVM. The interpreter, box, and signal APIs are not wrapped.

## Usage

```python
import numpy as np
from nanofaust import Factory

f = Factory.from_string('import("stdfaust.lib"); process = os.osc(440);')
dsp = f.create_dsp()
dsp.init(48000)
out = np.zeros((dsp.num_outputs, 256), dtype=np.float32)
dsp.compute(np.zeros((dsp.num_inputs, 256), dtype=np.float32), out)

f.to_bitcode()                 # bytes: an LLVM .bc file
f.to_machine()                 # bytes: a native object (Mach-O/ELF)
f.write_object_file("osc.o")   # also: to_ir() -> str
```

- `Factory`: `from_string`, `from_file`, `from_bitcode`, `from_ir`, `from_machine`. Compile errors raise `RuntimeError`.
- `from_bitcode` and `from_machine` take any bytes-like object, and `str` raises `TypeError`.
- LLVM aborts the process when it cannot parse machine code. `from_machine` raises `ValueError` for data without an object-file header. Truncated or corrupt objects still abort, so do not load untrusted machine code.
- `Dsp`: `params`, `get_param`, and `set_param` access controls by path, short name, or label.
- `Dsp.compute(inputs, outputs)`: each argument is a C-contiguous float32 buffer shaped `(channels, frames)`, or a sequence of 1-D float32 buffers, one per channel. Any buffer-protocol or DLPack object works, so numpy is optional. Inputs may be read-only. Buffers are never copied or converted; a wrong dtype or layout raises `TypeError`.

```python
from array import array
out = array("f", bytes(4 * 256))
dsp.compute([], [out])          # planar, stdlib only
```
- The bundled Faust `*.lib` files are passed as `-I` on every compile.
- Single precision only. `-double`, `-quad`, and `-fx` raise `ValueError`.

## Build

macOS and Linux only. The prebuilt Windows library is not MSVC ABI compatible.

```bash
make faust   # fetch Faust 2.95.5 release into thirdparty/faust (~170 MB)
make build
make test
```

`make faust FAUST_FROM=<prefix>` copies an existing Faust install prefix instead of downloading. The prefix needs `lib/libfaustwithllvm.a`, `include/faust`, and `share/faust`. On Linux, use GCC 14 or newer (`CXX=g++-14`). The prebuilt library references GCC 14 libstdc++ symbols.
