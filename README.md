# nanofaust

Minimal nanobind wrapper of the [Faust](https://faust.grame.fr) LLVM backend. `libfaustwithllvm.a` is linked statically, so the wheel has no runtime dependency on Faust or LLVM.

Compile Faust code to machine code for the host CPU, and run it on numpy arrays or any [buffer-protocol](https://docs.python.org/3/c-api/buffer.html) compatible object. Save the result as an object file to link into a C program, or as bytes that reload without recompiling.

Wheels include free-threaded CPython 3.14t and 3.15t, and importing does not re-enable the GIL. `compute` releases the GIL on every build, so threads run DSPs in parallel on regular builds too.

Key features:

- Compile Faust code from a string, a `.dsp` file, LLVM bitcode or IR, or cached machine code. Export to bitcode, IR, or machine code. In `examples/04_machine_code_cache.py`, reloading machine code is over 100x faster than compiling from source.

- Process audio held in numpy arrays, `array.array`, or any buffer-protocol or DLPack object. `Dsp.compute` reads the input buffers and writes the output buffers in place, without copying.

- Write a native object file to link into a C program.

- Play a compiled DSP instance on an audio device, with live input and WAV recording ([miniaudio](https://miniaud.io)).

- Play a compiled DSP instance from MIDI input ports, and send its bargraphs to a MIDI output port ([libremidi](https://github.com/celtera/libremidi)).

- Polyphony: voice allocation, with an effect run once after the mix.

- Load WAV, FLAC, and MP3 files for `soundfile` primitives, resampled to the DSP rate.

- Resample audio offline with [libsamplerate](https://github.com/libsndfile/libsamplerate).

- Translate Faust to other languages, draw block diagrams, and inline imports.

- The Faust 2.95.5 libraries are bundled, including the embedded-target `platform.lib`.

- macOS and Linux only.

To install:

```sh
pip install nanofaust
```

Note that nanofaust does not wrap the faust interpreter, box, and signal APIs. If this is something you need, use our sibling project [cyfaust](https://github.com/shakfu/cyfaust), which wraps the interpreter and LLVM backends, the box and signal APIs, and RtAudio. It also supports Windows.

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

- `Factory` is a compiled program: `from_string`, `from_file`, `from_bitcode`, `from_ir`, `from_machine`. Compile errors raise `RuntimeError`. Compiler warnings are collected in `Factory.warnings`, but only with `-wall`, which also flags some correct library code.

- `from_file` also looks for imports in the file's own directory, as the faust CLI does. That directory takes precedence over the Faust libraries, and a `-I` path in `args` takes precedence over both.

- `from_bitcode` and `from_machine` take any bytes-like object, and `str` raises `TypeError`.

- LLVM aborts the process when it cannot parse machine code. `from_machine` raises `ValueError` for data without an object-file header. Truncated or corrupt objects still abort, so do not load untrusted machine code.

- `from_machine` loads only `to_machine` output. Objects from `write_object_file` use addresses that are wrong under the JIT, and running them crashes on arm64 macOS and x86_64 Linux. There `from_machine` detects them and raises `ValueError`. On aarch64 Linux they run. macOS x86_64 is untested.

- `Dsp` is one instance of a program, from `Factory.create_dsp()`, with its own state and control values. `params`, `get_param`, and `set_param` access controls by path, short name, or label.

- `Dsp.compute(inputs, outputs)`: each argument is a C-contiguous float32 buffer shaped `(channels, frames)`, or a sequence of 1-D float32 buffers, one per channel. Any buffer-protocol or DLPack object works, so numpy is optional. Inputs may be read-only. Buffers are never copied or converted; a wrong dtype or layout raises `TypeError`.

```python
from array import array
out = array("f", bytes(4 * 256))
dsp.compute([], [out])          # planar, stdlib only
```

- Soundfiles: `create_dsp` loads the WAV, FLAC, or MP3 files that a program's `soundfile` primitives name. Relative names are tried from the working directory, then from each of `soundfile_dirs`. A missing or unreadable file raises `RuntimeError`.

- `init` resamples soundfiles to its rate, and the rate output of `soundfile` reports that rate. Each later `init` converts again from the decoded file. `create_dsp(resample=False)` keeps each file at its own rate; the program then corrects the speed with the rate output. `resample_quality` picks the converter: `best`, `medium` (default, about 200x real time per channel on an M1), or `fastest`.

```python
dsp = f.create_dsp(soundfile_dirs=["samples"])
```

- `resample(data, from_rate, to_rate, quality="best")` converts audio shaped like `compute`'s arguments, and returns one `array("f")` per channel. `quality` is `best`, `medium`, or `fastest`. The output has `round(frames * to_rate / from_rate)` frames.

```python
from nanofaust import resample
left, right = resample(stereo, 44100, 48000)   # stereo: float32, shape (2, frames)
```

- `Dsp.controls`: each control's path, label, kind, range, step, and metadata such as `{"unit": "Hz"}`.

- Polyphony: `create_dsp(nvoices=8)` plays notes on up to 8 voices, through the controls named `freq` (or `key`), `gain` (or `vel`, `velocity`), and `gate`. The default is the program's `declare options "[nvoices:8]"`, if any. `nvoices=0` turns voices off. Setting any other control changes every voice.

- `Dsp.midi(message)`: queues a MIDI message for the start of the next block. Notes play voices, and controls with `[midi:...]` metadata follow their messages.

- `MidiInput(dsp)`: plays a `Dsp` from MIDI ports, on a system thread that never takes the GIL. It opens every port present, or one named by `midi_inputs()`: `MidiInput(dsp, port="Keystation")`. Ports plugged in later are not opened.

```python
with AudioDevice(dsp), MidiInput(dsp):
    input("Play; press Enter to stop")
```

- `MidiOutput(dsp, port=...)`: sends the bargraphs that have `[midi:...]` metadata, such as `hbargraph("level [midi:ctrl 7 1]", 0, 1)`, to a port named by `midi_outputs()`. It sends the current values, then each change, read once per computed block.
  - The port is required, unlike for `MidiInput`, so that messages do not reach every connected instrument.

  - Without a channel (`[midi:ctrl 7]`), a message goes to all 16, as in Faust.

  - Sliders and buttons are not sent, unlike in Faust's own applications.

  - With voices, the bargraphs of the first voice are sent. Put bargraphs in `effect` to follow the mix.

  - A value that rounds to the last one sent is not sent again.

  - Closing sends a note-off for each note still on, so the receiving instrument does not hold it.

- On macOS, opening MIDI occasionally fails if the last program using MIDI quit within the past few seconds. This is a fault in the system service, and only restarting your program clears it. The error says so.

- Effects: `effect` runs once, after the voices are mixed. nanofaust does not look for an `effect` definition in the program; compile it with `-pn` and pass it. Its inputs must match the voice's outputs.

```python
voice = Factory.from_string(source)
reverb = Factory.from_string(source, args=["-pn", "effect"])
dsp = voice.create_dsp(nvoices=8, effect=reverb)
dsp.init(48000)
dsp.midi([0x90, 60, 100])       # note on; also accepts bytes
```

- Export: `generate(code, lang="cpp")` translates Faust to another language, `write_svg(code, out_dir)` draws its block diagram, and `expand(code)` inlines its imports. The `wasm` and `wast` backends are not supported.

- Compile flags that are unknown or lack a value raise `ValueError`.

- `AudioDevice(dsp)` plays a `Dsp` through a sound card. The device's audio thread renders each buffer in C++, without taking the GIL.

```python
import time
from nanofaust import AudioDevice

with AudioDevice(dsp) as audio: # or audio.start() / audio.stop()
    time.sleep(2)               # dsp.set_param() works while it plays
```

- `AudioDevice` opens the OS default output, and the default input if the DSP has inputs. An input and output on the same machine can feed back, so use headphones. macOS asks for microphone permission.

- An uninitialized `Dsp` is initialized at the output's native rate, so its output is not resampled. Controls set before that are reset by `init`, so set them after opening.

- A `Dsp` already initialized keeps its rate, and miniaudio resamples to the hardware with its linear resampler when `dsp.sample_rate` differs from `audio.native_sample_rate`.

- If another thread holds the `Dsp` (for example in `compute`), the device plays silence for that period and increments `audio.skipped`.

- `block_size` is a hint in frames. `backend` picks a [miniaudio](https://miniaud.io) backend by name; `"Null"` runs without hardware.

- To use another device, pass a name from `audio_devices()`. Names must match exactly. If two devices share a name, the first one opens.

```python
nanofaust.audio_devices()       # {"input": [...], "output": [...]}, OS default first
AudioDevice(dsp, output="USB Audio", input="USB Audio")
```

- `audio.record("take.wav")` writes what the device plays to a 32-bit float WAV file, until `stop_recording()` or `stop()`.

- The Faust `*.lib` libraries are vendored in `src/nanofaust/libraries` (Faust 2.95.5, about 3 MB). Their path is exposed as `nanofaust.LIBRARY_DIR` and passed as `-I` on every compile. A user `-I` path in `args` overrides them.

- `nanofaust.EMBEDDED_DIR` (`libraries/embedded`, as upstream) holds Faust's `platform.lib` for embedded targets. It fixes `SR` at 48000 and shrinks the oscillator tables. Pass `args=["-I", str(nanofaust.EMBEDDED_DIR)]` to use it.

- Threads: compiling, serialization, and `compute` run without the GIL.
  - libfaust's global state allows one compile or serialization call at a time.

  - Calls on one `Dsp` are serialized.

  - `set_param` is unlocked, so a control thread can change values during `compute`.

  - The module supports free-threaded CPython (3.13t and later) and does not re-enable the GIL.

- Code is generated for this machine only. There is no `target` parameter: the prebuilt libfaust aborts the process when asked for another CPU architecture.

- Single precision only. `-double`, `-quad`, and `-fx` raise `ValueError`.

## Command line

Installing nanofaust adds a `nanofaust` command. `python3 -m nanofaust` runs the same CLI. Use it when the scripts directory is not on `PATH`, or to pick an interpreter, such as a virtual environment's `python3`. Both go through `nanofaust/__main__.py`.

```sh
nanofaust -h                 # the commands
nanofaust render -h          # one command's options
python3 -m nanofaust -h      # the same, without the script
```

| Command | Does |
|-|-|
| `version` | nanofaust and libfaust versions, and the LLVM target |
| `devices` | audio devices and MIDI ports |
| `info` | inputs, outputs, and controls; `--json` for the Faust JSON |
| `compile` | write `.bc` (bitcode), `.ll` (IR), `.mc` (machine code to reload), or `.o` (to link into C) |
| `generate` | translate to another language, such as `-l c` or `-l rust` |
| `expand` | the source with every import inlined |
| `svg` | the block diagram |
| `render` | run offline into a WAV file |
| `play` | run on an audio device, optionally from MIDI input |

Each command that takes a program accepts a `.dsp` file, `-` for stdin, or `-c CODE`. `info`, `render`, and `play` also load `.bc`, `.ll`, and `.mc` files. Other shared options:

- `-I DIR` adds an import path. The file's own directory is searched too.

- `--faust-args '-vec -vs 32'` passes other compiler flags as one quoted string.

- `-s NAME=VALUE` sets a control (`render`, `play`).

Errors print one line, `nanofaust: error: ...`, and exit with status 1.

```sh
nanofaust info synth.dsp
nanofaust render synth.dsp -s freq=220 -d 2 -o out.wav
nanofaust render fx.dsp -i in.flac -f f32 -o out.wav        # WAV, FLAC, or MP3 in
nanofaust render fx.dsp -i in44k.wav -r 48000 -o out.wav     # resamples the input
nanofaust render -c 'process = _;' -i in.wav -r 48000 -o out.wav  # plain conversion
nanofaust play synth.dsp --midi --nvoices 8                  # until Enter
nanofaust play synth.dsp -d 5 --record take.wav
nanofaust compile synth.dsp -o synth.mc && nanofaust render synth.mc -o out.wav
nanofaust generate synth.dsp -l rust -o synth.rs
```

`render` writes 16-bit WAV unless `-f s24` or `-f f32` is given; integer formats clip to [-1, 1]. Its length defaults to the input's, or 1 second, and its rate to the input's, or 48000 Hz.

See [`examples/`](examples/README.md) for a script per feature. They include linking the machine code into a C program, processing a WAV file offline, running live input through an effect, and compiling a `.dsp` file with a local library.

## Build

macOS and Linux only. Releases are wheels only; there is no sdist. CPython 3.12+ uses one stable-ABI (`abi3`) wheel per platform. 3.10, 3.11, and the free-threaded builds (3.14t, 3.15t) get their own wheels. The prebuilt Windows library is not MSVC ABI compatible.

```bash
make faust   # fetch the Faust 2.95.5 static lib and headers into thirdparty/faust (~170 MB)
make build
make test
```

After a Faust version bump, run `python3 scripts/setup_faust.py --force --libraries` on macOS. It refetches the build inputs and refreshes the vendored libraries. Use macOS because the Linux source tarball lacks `dx7.lib` and the legacy libraries.

`make faust FAUST_FROM=<prefix>` copies an existing Faust install prefix instead of downloading. The prefix needs `lib/libfaustwithllvm.a`, `include/faust`, and `share/faust`. On Linux, use GCC 14 or newer (`CXX=g++-14`). The prebuilt library references GCC 14 libstdc++ symbols. Linux also needs the zlib, ncurses, and ALSA headers to build (`zlib1g-dev libncurses-dev libasound2-dev` on Debian). ALSA is loaded at run time and only the audio and MIDI classes use it.

After changing a binding signature in `_core.cpp`, run `make stubs` to regenerate `src/nanofaust/_core.pyi`.
