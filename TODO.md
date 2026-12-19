# TODO

## Critical

## High

- [ ] Run the CI workflows; they pass actionlint but have not run.
  - The Linux branch of `scripts/setup_faust.py` installs correctly from the real 2.95.5 assets, but downloads were stubbed.

  - Building and testing on Linux (GCC 14, manylinux_2_28) passed locally in Apple `container`: cp312 abi3 on aarch64 and x86_64 (Rosetta), and cp315t on aarch64. CI itself has not run, and x86_64 has not run on real hardware.

  - Also unverified: whether `CIBW_ENABLE: cpython-freethreading` is valid for cibuildwheel 4.4, and whether numpy has cp315t wheels for Linux.

- [x] `make docs` fails: `docs/` has no `conf.py`. Fixed with MkDocs: the API page comes from the docstrings and `_core.pyi` (mkdocstrings), and a hook generates the CLI page from `--help`.

- [x] `AudioDevice` cannot open at the hardware rate. Fixed: an uninitialized `Dsp` is initialized at the output's native rate, and `nanofaust play` uses it unless `-r` is given.

## Medium

- [ ] macOS x86_64 wheels: needs an Intel runner, or a `--arch` option in `setup_faust.py` to fetch the x64 DMG.

- [ ] Run several `Dsp`s in sync on one audio device. Not required for the next release.
  - Each `AudioDevice` opens its own stream, so separate devices start at different times and can drift.

  - Likely API: `AudioDevice` also accepts a sequence of `Dsp`s, computed in order in one callback and summed. `AudioDevice(dsp)` stays valid.

  - To decide: sum or route channels, per-`Dsp` gain, adding or removing a `Dsp` while running, and whether one busy `Dsp` silences only itself.

  - All `Dsp`s must share one sample rate.

  - Workaround: combine them in one Faust program.

  - Voices of one program are already in sync: `create_dsp(nvoices=N, effect=...)`.

- [ ] Test `AudioDevice` on hardware: capture on any platform, and playback on Linux. Only macOS playback has run on a real device.

- [ ] Test `MidiInput` and `MidiOutput` on Linux and with hardware. They have only run with virtual ports on macOS. CI runners may lack `/dev/snd/seq`, where `tests/test_midi_ports.py` skips.

- [x] Check if libsamplerate is useful for changing sample rates: vendored for soundfiles, `resample`, and `render -r`.

- [ ] Render a standard MIDI file offline: `render --midi song.mid`. Synths and voices can only be played live today.
  - Needs an SMF parser: about 150 lines, or a vendored one.

  - Notes reach `Dsp.midi` at block boundaries, so timing is accurate to one block unless blocks are split at each event.

- [ ] Reload on save: `play --watch` recompiles a changed `.dsp` and swaps the `Dsp` under the device.
  - To decide: how the device, `MidiInput`, `MidiOutput`, and control values move to the new `Dsp`.

- [ ] Soundfiles from memory: `create_dsp(soundfiles={"name": array})`, for audio already held in arrays. Reuse the soundfile parts and resampling code.

## Low

- [ ] Control changes over time in `render`, such as `-s 'cutoff=200..8000'` for a linear ramp. Python already covers this (`examples/14_process_file.py`).

## Not planned

- OSC or HTTP control (Faust's `OSCUI`, `httpdUI`). A server is beyond a minimal wrapper, and `set_param` lets Python drive any control protocol.
