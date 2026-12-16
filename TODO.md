# TODO

## Critical

## High

- [ ] Exercise the Linux path of `scripts/setup_faust.py` and the updated CI workflows; neither has run yet.

## Medium

- [ ] macOS x86_64 wheels: needs an Intel runner, or a `--arch` option in `setup_faust.py` to fetch the x64 DMG.

- [ ] Free-threaded CPython: the module does not declare `FREE_THREADED`, so importing it re-enables the GIL. Declaring it needs a lock around libfaust's global compile state and `g_library_dir`.

## Low

