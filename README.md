# nanofaust

Minimal nanobind wrapper of the [Faust](https://faust.grame.fr) LLVM backend. `libfaustwithllvm.a` is linked statically, so the wheel has no runtime dependency on Faust or LLVM. 

Compile Faust code to machine code for the host CPU, and run it on numpy arrays or any buffer-protocol compatible object. Save the result as an object file to link into a C program, or as bytes that reload without recompiling.

Wheels include free-threaded CPython 3.14t and 3.15t, and importing does not re-enable the GIL. `compute` releases the GIL on every build, so threads run DSPs in parallel on regular builds too.

To install:

```sh
pip install nanofaust
```

Note that nanofaust does not wrap the faust interpreter, box, and signal APIs. If this is something you need, use our sibling project [cyfaust](https://github.com/shakfu/cyfaust), which wraps the interpreter and LLVM backends, the box and signal APIs, and RtAudio for audio I/O. It also supports Windows.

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

- The Faust `*.lib` libraries are vendored in `src/nanofaust/libraries` (Faust 2.95.5, about 3 MB). Their path is exposed as `nanofaust.LIBRARY_DIR` and passed as `-I` on every compile. A user `-I` path in `args` overrides them.

- `nanofaust.EMBEDDED_DIR` (`libraries/embedded`, as upstream) holds Faust's `platform.lib` for embedded targets. It fixes `SR` at 48000 and shrinks the oscillator tables. Pass `args=["-I", str(nanofaust.EMBEDDED_DIR)]` to use it.

- Threads: compiling, serialization, and `compute` run without the GIL.
  - libfaust's global state allows one compile or serialization call at a time.

  - Calls on one `Dsp` are serialized.

  - `set_param` is unlocked, so a control thread can change values during `compute`.

  - The module supports free-threaded CPython (3.13t and later) and does not re-enable the GIL.

- Code is generated for this machine only. There is no `target` parameter: the prebuilt libfaust aborts the process when asked for another CPU architecture.

- Single precision only. `-double`, `-quad`, and `-fx` raise `ValueError`.

See [`examples/`](examples/README.md) for a script per feature, including linking the machine code into a C program.

## Build

macOS and Linux only. Releases are wheels only; there is no sdist. CPython 3.12+ uses one stable-ABI (`abi3`) wheel per platform. 3.10, 3.11, and the free-threaded builds (3.14t, 3.15t) get their own wheels. The prebuilt Windows library is not MSVC ABI compatible.

```bash
make faust   # fetch the Faust 2.95.5 static lib and headers into thirdparty/faust (~170 MB)
make build
make test
```

After a Faust version bump, run `python3 scripts/setup_faust.py --force --libraries` on macOS. It refetches the build inputs and refreshes the vendored libraries. Use macOS because the Linux source tarball lacks `dx7.lib` and the legacy libraries.

`make faust FAUST_FROM=<prefix>` copies an existing Faust install prefix instead of downloading. The prefix needs `lib/libfaustwithllvm.a`, `include/faust`, and `share/faust`. On Linux, use GCC 14 or newer (`CXX=g++-14`). The prebuilt library references GCC 14 libstdc++ symbols.

After changing a binding signature in `_core.cpp`, run `make stubs` to regenerate `src/nanofaust/_core.pyi`.
