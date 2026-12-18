# Examples

`make example` runs them all in order. Output goes to `build/out/`; scripts that write files also take an output directory argument.

| Script | Shows |
|-|-|
| `01_render_wav.py` | Compile, automate a control per block, render a stereo WAV. Stdlib only. |
| `02_buffers.py` | Every buffer form `compute` accepts (numpy, `array.array`, memoryview, read-only input), and what it rejects. |
| `03_inspect.py` | Factory metadata, the JSON UI tree, and control access by path, short name, or label. |
| `04_machine_code_cache.py` | Cache `to_machine()` output on disk and reload it with `from_machine()`. Also bitcode and IR. |
| `05_link_object/build.py` | Link `write_object_file()` output into a standalone C program (`host.c`). Needs `cc`. |
| `06_threads.py` | Compile in the background, and render instances in parallel. |
| `07_embedded.py` | Override `platform.lib` with the embedded variant via `-I`. |
| `08_play.py` | List output devices, play on one (`--output NAME`, or the OS default), and change a control while it runs. `--null` needs no audio hardware. |
| `09_soundfile.py` | Load a WAV with the `soundfile` primitive and play it at two speeds. Stdlib only. |
| `10_synth.py` | An 8-voice synth with a shared reverb, played by MIDI messages and recorded to a WAV. `--live` plays it aloud, and `--keyboard` plays it from your MIDI inputs. |
| `11_export.py` | Translate Faust to C++, draw its block diagram, and inline its imports. |
| `12_midi_output.py` | Play another instrument from a Faust sequencer over MIDI. Lists the ports unless given one. |
| `13_effect.py` | Play a WAV file dry, then through an echo, a reverb, a flanger, and a pitch shift. `--file PATH` picks the file, and `--null` needs no audio hardware. |
| `14_process_file.py` | Run a WAV file through a Faust filter and echo offline, sweeping the cutoff between blocks, into a new WAV. Stdlib only. |
| `15_live_input.py` | Run live input through a Faust echo and print its level from a bargraph. Use headphones. `--null` needs no audio hardware. |
| `16_errors.py` | What compile errors and unknown flags raise, and how `-wall` fills `Factory.warnings`. |
| `17_from_file.py` | Compile `dsp/tremolo.dsp`, which imports `dsp/tremolo.lib` from its own directory. Works from any working directory. |

```bash
uv run python examples/01_render_wav.py
```

## Using the machine code

`to_machine()` and `write_object_file()` produce a native object file for this machine. There are two ways to use it:

1. **Reload it in Python** (`04`). `Factory.from_machine()` takes 0.5 ms; compiling the same DSP from source takes 114 ms. Loading needs no Faust libraries. Key the cache by `nanofaust.version()` and `nanofaust.machine_target()`, because the code runs only on that CPU and libfaust version.
2. **Link it into another program** (`05`). The object exports a C API: `allocate`, `destroy`, `classInit`, `instanceConstants`, `instanceClear`, `compute`, and `getJSON`, each suffixed with the class name. Set the name with `args=["-cn", NAME]`. The DSP state is a block of `json["size"]` bytes, and each control is a float at its `index` byte offset. C++ hosts can use Faust's `faust/dsp/llvm-dsp-adapter1.h` instead.

   On Linux the object is not position-independent, because libfaust leaves LLVM's relocation model at the ELF default (static). Link executables with `-no-pie`. For a shared library, compile the bitcode instead: write `to_bitcode()` to `NAME.bc` and run `clang -c -fPIC NAME.bc`. The prebuilt libfaust 2.95.5 uses LLVM 23; an older clang may reject its bitcode.

Only load machine code you produced: LLVM aborts the process on a corrupt object. Output is always for the host CPU. The prebuilt libfaust crashes on cross-compilation, so nanofaust does not expose an LLVM target.
