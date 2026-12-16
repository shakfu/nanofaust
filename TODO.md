# TODO

## Critical

## High

- [ ] Run the CI workflows; they pass actionlint but have not run.
  - The Linux branch of `scripts/setup_faust.py` installs correctly from the real 2.95.5 assets, but downloads were stubbed.
  - Building and testing on Linux (GCC 14, manylinux_2_28) is unverified.
  - Also unverified: whether `CIBW_ENABLE: cpython-freethreading` is valid for cibuildwheel 4.4, and whether numpy has cp315t wheels for Linux.

## Medium


- [ ] macOS x86_64 wheels: needs an Intel runner, or a `--arch` option in `setup_faust.py` to fetch the x64 DMG.


## Low
