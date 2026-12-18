# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.2.0] - 2026-12-19

### Added

- `AudioDevice` which plays a `Dsp` instance, returned by `Factory.create_dsp`, through a sound card. The device's audio thread renders each buffer from it in C++, without taking the GIL. A Python callback would drop out whenever the GIL or the garbage collector delayed it. If another thread holds the `Dsp`, the audio thread plays silence and counts the period in `skipped`. Waiting could last a whole offline `compute`. A machine without audio raises `RuntimeError`, where miniaudio would fall back to silent output.

- `audio_devices` lists device names, and `AudioDevice(dsp, output=..., input=...)` opens one by name. An unknown name raises `ValueError` with the available names. Names must match exactly, since a partial match could open the wrong device.

- `soundfile` primitives load WAV, FLAC, and MP3 files in `create_dsp`, searching `soundfile_dirs`. They used to play silence without an error, because `MapUI` ignores them. A missing or unreadable file raises `RuntimeError`. Faust's own `SoundUI` loader is not used, because it substitutes silence.

- `create_dsp(nvoices=N)` allocates voices with Faust's `mydsp_poly`, and `effect=` runs one factory after the mix. `effect` must be passed explicitly. Compiling a program's `effect` definition needs the source and flags, and reloaded factories lack them.

- `Dsp.midi` plays notes and drives `[midi:...]` controls. It queues messages and applies them at the start of a block. Taking the `Dsp` lock instead would make the audio thread skip a period.

- `MidiInput` and `midi_inputs` play a `Dsp` from MIDI ports. By default every port is opened, as in Faust's own applications, because systems have no default MIDI input.

- `MidiOutput` and `midi_outputs` send `[midi:...]` bargraphs to a MIDI port. Sending can block, so it runs on a separate thread.
  - A value that rounds to the last one sent is skipped. Faust sends on every change of the float, so a meter would repeat itself in every block.
  - Only bargraphs are sent. Faust also sends sliders and buttons, which can feed input back through a loopback port.
  - Closing sends a note-off for each note still on, so the receiving instrument does not hold it.

- libremidi is vendored in `thirdparty/libremidi` for the MIDI ports. It loads ALSA at run time, so Linux wheels need no ALSA library; Faust's RtMidi links ALSA instead. It is pinned to upstream commit `01d8ad5`, because the newest release, 5.4.3, crashes when the ALSA sequencer exists but cannot be opened. libremidi requires C++20, and building on Linux now needs the ALSA headers.

- `Dsp.controls` gives the range, step, kind, and metadata of each control.

- `AudioDevice.record` and `stop_recording` write the device output to a WAV file. A separate thread writes the file, because file writes can block the audio thread.

- `generate`, `write_svg`, and `expand` wrap libfaust's other backends, block diagrams, and import inlining. `wasm` and `wast` are rejected, because libfaust returns before writing all of their output.

- miniaudio 0.11.26 is vendored in `thirdparty/miniaudio`. The Faust headers include 0.11.21, which lacks two fixes: a ring-buffer overflow in resampled duplex audio, and ALSA playback that fails to start.

- Examples:
  - `13_effect.py` plays a WAV dry, then through four effects.
  - `14_process_file.py` processes a WAV offline.
  - `15_live_input.py` runs live input through an echo and meters its level.
  - `16_errors.py` shows compile errors and warnings.
  - `17_from_file.py` compiles a `.dsp` file that imports a local library.

### Changed

- A program that declares `[nvoices:N]` now gets N voices from `create_dsp`. It is silent until it receives notes, and its control paths start with `/Polyphonic/Voices`. Pass `nvoices=0` for the old behavior.

- Unknown compile flags raise `ValueError`. libfaust ignored them and left a warning, which was then dropped.

- `create_dsp` raises `RuntimeError` when a program's soundfiles cannot be loaded. It used to succeed.

- `.gitignore` and `make distclean` now cover only `thirdparty/faust`, because `thirdparty/miniaudio` and `thirdparty/libremidi` are committed.

- `Factory.from_file` also searches the file's own directory for imports, as the faust CLI does. Before, imports resolved only against the working directory and `-I` paths. The file's directory takes precedence over the Faust libraries, and `-I` paths in `args` take precedence over both.

### Fixed

- The process aborted at exit if a `Factory` or `Dsp` was still referenced, for example by a daemon thread. libfaust's static factory table was destroyed after an LLVM mutex that the table uses. An exit handler now closes audio devices and deletes the factories first.

- `-sch`, `-fm`, and `-lang` with any backend but `llvm` crashed the process. So did a flag missing its value at the end of `args`. All of these now raise `ValueError`.

- `examples/09_soundfile.py` skipped the file's first frame, because its read index started at one step instead of 0.

## [0.1.0] - 2026-12-16

### Added

- `Factory` and `Dsp`: wrap the libfaust LLVM backend with `libfaustwithllvm.a` linked statically. They compile Faust to native code, serialize it to bitcode, IR, machine code, or an object file, and run it on numpy buffers. The interpreter, box, and signal APIs are omitted to keep the module minimal.

- `to_bitcode` and `to_machine` return raw `bytes`, which are an LLVM `.bc` file and a native object file. The matching `from_*` take any bytes-like object. libfaust's base64 strings are decoded at the binding boundary, so callers can write the data to files or pass it to LLVM tools directly.

- `from_machine` rejects data without a Mach-O, ELF, or COFF header. LLVM aborts the process on machine code it cannot parse, and wrong-format input is the common case. Truncated objects still abort.

- The Faust `*.lib` libraries are vendored in `src/nanofaust/libraries`, as cyfaust does, so the source tree carries them. `examples/` is left out.

- The embedded-target `platform.lib` stays in `libraries/embedded`, mirroring upstream, and is exposed as `EMBEDDED_DIR`. Flattening it would overwrite the generic `platform.lib`.

- The bundled library path goes before user `args`, because libfaust gives later `-I` paths precedence. Appended after them, it shadowed every user override.

- Stable ABI: CPython 3.12+ shares one `cp312-abi3` wheel per platform, built with nanobind's `STABLE_ABI` and `wheel.py-api`. Each wheel is 25-36 MB, so one abi3 wheel per platform replaces four. Free-threaded builds cannot use abi3 and keep `cp314t`/`cp315t` wheels.

- Releases publish wheels only. An sdist cannot build without the 161 MB prebuilt `libfaustwithllvm.a`, and the alternative, downloading it during `pip install`, was rejected.

- Compiling, serializing, and `compute` release the GIL. libfaust keeps global compiler and cache state, so one mutex serializes all calls into it. Compiles therefore run one at a time, but other Python threads keep running.

- Declared free-threaded (`FREE_THREADED`), so importing on 3.13t and later no longer re-enables the GIL. The library directory is now read and written under the libfaust mutex, which removes the last unlocked shared state.

- `compute`, `init`, and the instance resets hold a per-`Dsp` mutex. Concurrent `compute` on one instance would race on its delay-line indices. `set_param` stays unlocked, matching the Faust control model.

- No LLVM `target` parameter; code is always generated for this machine. With the prebuilt libfaust, a foreign-arch target aborts the process: an LLVM fatal error on export, or SIGILL at factory creation, which appears to run the generated code. A same-arch, other-OS target gives inconsistent object formats.

- `examples/`: one script per feature, run by `tests/test_examples.py`. The object-linking example checks a C host's output against `Dsp.compute`.

- `scripts/setup_faust.py` (`make faust`) fetches the official Faust 2.95.5 release for macOS or Linux. `--libraries` also refreshes the vendored libraries. That step is opt-in because the Linux source tarball lacks 10 of the 55, and a Linux CI run would have stripped them from the wheels. Windows is unsupported because the prebuilt library is not MSVC ABI compatible.

- `_core.pyi`: a nanobind-generated stub, so type checkers resolve `nanofaust._core` from the source tree. `make stubs` regenerates it, and `tests/test_stub.py` fails when it is stale. Buffer arguments are typed `Buffer`, so DLPack-only objects work at runtime but fail type checks.

- `Dsp.compute` takes any buffer-protocol or DLPack object, such as memoryview, array.array, or numpy. Each side is either a 2-D `(channels, frames)` block or a sequence of 1-D per-channel buffers. Inputs may be read-only. Buffers that would need conversion raise `TypeError`, because a converted copy of `outputs` would be written and then discarded.
