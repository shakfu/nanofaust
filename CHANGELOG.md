# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `Factory` and `Dsp`: wrap the libfaust LLVM backend with `libfaustwithllvm.a` linked statically. They compile Faust to native code, serialize it to bitcode, IR, machine code, or an object file, and run it on numpy buffers. The interpreter, box, and signal APIs are omitted to keep the module minimal.
- `to_bitcode` and `to_machine` return raw `bytes`, which are an LLVM `.bc` file and a native object file. The matching `from_*` take any bytes-like object. libfaust's base64 strings are decoded at the binding boundary, so callers can write the data to files or pass it to LLVM tools directly.
- `from_machine` rejects data without a Mach-O, ELF, or COFF header. LLVM aborts the process on machine code it cannot parse, and wrong-format input is the common case. Truncated objects still abort.
- `scripts/setup_faust.py` (`make faust`) fetches the official Faust 2.95.5 release for macOS or Linux. Windows is unsupported because the prebuilt library is not MSVC ABI compatible.
- `Dsp.compute` takes any buffer-protocol or DLPack object, such as memoryview, array.array, or numpy. Each side is either a 2-D `(channels, frames)` block or a sequence of 1-D per-channel buffers. Inputs may be read-only. Buffers that would need conversion raise `TypeError`, because a converted copy of `outputs` would be written and then discarded.

## [0.1.0] - 2026-12-16

### Added

- Initial project structure
- Core module with example functions
- Test suite with pytest
- Build system using scikit-build-core
