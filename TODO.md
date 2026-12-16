# TODO

## Critical

## High

- [ ] Run the CI workflows; they pass actionlint but have not run.
  - The Linux branch of `scripts/setup_faust.py` installs correctly from the real 2.95.5 assets, but downloads were stubbed.

  - Building and testing on Linux (GCC 14, manylinux_2_28) is unverified.

  - Also unverified: whether `CIBW_ENABLE: cpython-freethreading` is valid for cibuildwheel 4.4, and whether numpy has cp315t wheels for Linux.

## Medium

- [ ] macOS x86_64 wheels: needs an Intel runner, or a `--arch` option in `setup_faust.py` to fetch the x64 DMG.

- [ ] Audio support. Options, smallest first:
  1. `examples/08_play.py` using `sounddevice` as an optional extra. No core change. The callback array is interleaved `(frames, channels)`, so it needs a planar scratch buffer and one copy per block.

  2. Accept strided per-channel views in `Dsp.compute`, so `outdata[:, i]` works without the copy. Helps any audio library and adds no dependency.

  3. A native audio thread that calls `compute` without the GIL. Only this option removes GIL and GC dropouts from the audio path. Use single-file miniaudio (`miniaudio.c`/`.h`); it links only OS frameworks, so there are no system libraries to ship. Overlaps with cyfaust's RtAudio support. Prior art, neither reusable as-is:
     - `aldakit/src/aldakit/_tsf.cpp`: nanobind, `STABLE_ABI`, miniaudio playback device. Closest template. Coupled to TinySoundFont. Link flags are in `aldakit/src/CMakeLists.txt` (CoreAudio, AudioToolbox, CoreFoundation on macOS; `pthread dl m` on Linux). It releases the GIL before taking the mutex that the audio callback also takes.

     - `minihost/projects/libminihost_audio/minihost_audio.c`: C device layer, coupled to `MH_Plugin`.

     Both use interleaved f32. `compute` is planar, so the callback needs preallocated planar buffers and `ma_interleave_pcm_frames` (or `ma_deinterleave_pcm_frames` for input). The per-`Dsp` lock would be taken on the audio thread; a Python caller holding it causes a dropout.

  Decide first: is playback for listening during development (option 1) or live performance (option 3)? Measure Python-callback dropouts before building option 3.

## Low
