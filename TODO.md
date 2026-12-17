# TODO

## Critical

## High

- [ ] Run the CI workflows; they pass actionlint but have not run.
  - The Linux branch of `scripts/setup_faust.py` installs correctly from the real 2.95.5 assets, but downloads were stubbed.

  - Building and testing on Linux (GCC 14, manylinux_2_28) is unverified.

  - Also unverified: whether `CIBW_ENABLE: cpython-freethreading` is valid for cibuildwheel 4.4, and whether numpy has cp315t wheels for Linux.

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

## Low
