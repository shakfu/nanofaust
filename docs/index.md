# nanofaust

Compile [Faust](https://faust.grame.fr) programs to native code with the libfaust LLVM
backend. Run them on buffers, audio devices, and MIDI ports.

```sh
pip install nanofaust
```

The wheel links libfaust and LLVM statically, and bundles the Faust libraries. It needs
no Faust install. macOS and Linux only.

## How it fits together

Two objects carry every workflow:

- `Factory`: a compiled program. Compile once, then create any number of instances.
- `Dsp`: one instance, with its own state and control values. Something must call its
  `compute` for it to produce audio: your code, or an `AudioDevice`.

```text
Faust source --compile--> Factory --create_dsp--> Dsp --compute--> buffers (offline)
                             |                     |
                             |                     +--> AudioDevice   speakers, microphone
                             |                     +--> MidiInput     notes and controls in
                             |                     +--> MidiOutput    bargraphs out
                             |
                             +--> to_machine / from_machine   reload without compiling
                             +--> write_object_file           link into a C program

Faust source --> generate, write_svg, expand                  no Factory needed
```

`MidiInput` and `MidiOutput` act once per computed block. Pair them with an `AudioDevice`,
or call `compute` yourself.

| Workflow | Chain | Section | Example | CLI |
|-|-|-|-|-|
| Render to an array or WAV | source, `Factory`, `Dsp`, `compute` | [Render offline](#render-offline) | [01](https://github.com/shakfu/nanofaust/blob/main/examples/01_render_wav.py) | `render` |
| Process an audio file | WAV in, `compute` per block, WAV out | [Render offline](#render-offline) | [14](https://github.com/shakfu/nanofaust/blob/main/examples/14_process_file.py) | `render -i` |
| Play live | `Dsp`, `AudioDevice` | [Play live](#play-live) | [08](https://github.com/shakfu/nanofaust/blob/main/examples/08_play.py) | `play` |
| Effect on live input | `Dsp` with inputs, `AudioDevice` | [Play live](#play-live) | [15](https://github.com/shakfu/nanofaust/blob/main/examples/15_live_input.py) | `play --input` |
| MIDI instrument | `create_dsp(nvoices, effect)`, `AudioDevice`, `MidiInput` | [MIDI instrument](#midi-instrument) | [10](https://github.com/shakfu/nanofaust/blob/main/examples/10_synth.py) | `play --midi --nvoices` |
| MIDI sequencer | `Dsp` with bargraphs, `AudioDevice`, `MidiOutput` | [MIDI output](#midi-output) | [12](https://github.com/shakfu/nanofaust/blob/main/examples/12_midi_output.py) | |
| Start fast | `to_machine` once, `from_machine` after | [Cache and link](#cache-and-link) | [04](https://github.com/shakfu/nanofaust/blob/main/examples/04_machine_code_cache.py) | `compile -o x.mc` |
| Ship in C | `write_object_file`, link with a C host | [Cache and link](#cache-and-link) | [05](https://github.com/shakfu/nanofaust/blob/main/examples/05_link_object/build.py) | `compile -o x.o` |
| Translate or inspect | source, `generate` / `write_svg` / `expand` | [Export](#export) | [11](https://github.com/shakfu/nanofaust/blob/main/examples/11_export.py) | `generate`, `svg`, `expand` |

## Compile

A `Factory` is a compiled program. Build one from source, a `.dsp` file, bitcode, IR, or
cached machine code. Compile errors raise `RuntimeError`.

```python
from nanofaust import Factory

f = Factory.from_string('import("stdfaust.lib"); process = os.osc(440);')
f = Factory.from_file("synth.dsp", args=["-vec"])    # extra Faust compiler flags
```

## Render offline

A `Dsp` is one instance of a program, with its own state. `compute` reads and writes
float32 buffers shaped `(channels, frames)`, in place, without copying.

```python
import numpy as np

dsp = f.create_dsp()
dsp.init(48000)
inputs = np.zeros((dsp.num_inputs, 256), dtype=np.float32)
outputs = np.zeros((dsp.num_outputs, 256), dtype=np.float32)
dsp.compute(inputs, outputs)
```

numpy is optional. Any buffer-protocol or DLPack object works, one per channel:

```python
from array import array

out = array("f", bytes(4 * 256))
dsp.compute([], [out])
```

To process an audio file, read it into arrays, call `compute` once per block, and write
the outputs. [Example 14](https://github.com/shakfu/nanofaust/blob/main/examples/14_process_file.py)
does this with the stdlib `wave` module. From a shell:
`nanofaust render fx.dsp -i in.wav -o out.wav`.

## Controls

Sliders, buttons, and bargraphs are read and set by path, short name, or label.

```python
dsp = Factory.from_string("""
import("stdfaust.lib");
process = os.osc(hslider("freq [unit:Hz]", 440, 20, 2000, 1));
""").create_dsp()
dsp.init(48000)

dsp.controls            # [Control('/nanofaust/freq', hslider, init=440, range=20..2000)]
dsp.set_param("freq", 220)
dsp.get_param("freq")   # 220.0
```

## Play live

`AudioDevice` plays a `Dsp` on a sound card. Its audio thread calls `compute` in C++,
without the GIL, so controls can change while it plays. A `Dsp` with inputs also opens
the default input, such as a microphone; use headphones to avoid feedback.

```python
import time
from nanofaust import AudioDevice, audio_devices

audio_devices()                     # {"input": [...], "output": [...]}

with AudioDevice(dsp) as audio:     # default output; default input if the DSP has inputs
    audio.record("take.wav")        # 32-bit float WAV of what it plays
    dsp.set_param("freq", 330)
    time.sleep(2)
```

## MIDI instrument

`nvoices` allocates voices to notes, through controls named `freq`, `gain`, and `gate`.
An `effect` runs once on the mix of the voices. `MidiInput` feeds notes and controls
from MIDI ports; the `AudioDevice` computes the sound.

```python
source = """
import("stdfaust.lib");
freq = hslider("freq", 440, 20, 2000, 1);
gain = hslider("gain", 0.5, 0, 1, 0.01);
gate = button("gate");
process = os.sawtooth(freq) * gain * en.adsr(0.01, 0.1, 0.8, 0.3, gate) <: _, _;
effect = dm.zita_light;
"""
voice = Factory.from_string(source)
reverb = Factory.from_string(source, args=["-pn", "effect"])
synth = voice.create_dsp(nvoices=8, effect=reverb)
synth.init(48000)
synth.midi([0x90, 60, 100])         # or queue a message yourself; played at the next compute
```

```python
from nanofaust import MidiInput, midi_inputs

midi_inputs()                                   # port names
with AudioDevice(synth), MidiInput(synth):      # every input port, or port="..."
    input("Play; press Enter to stop")
```

## MIDI output

`MidiOutput` sends the bargraphs that have `[midi:...]` metadata to a port. It reads
them after each computed block, so an `AudioDevice` runs the program as a clock, even
when its audio is silent.

```python
from nanofaust import MidiOutput, midi_outputs

# Sends note 60 on channel 1 twice a second.
seq = Factory.from_string("""
import("stdfaust.lib");
process = attach(0, os.lf_pulsetrain(2, 0.5) * 100 : hbargraph("n [midi:keyon 60 1]", 0, 127));
""").create_dsp()
with AudioDevice(seq), MidiOutput(seq, port=midi_outputs()[0]):
    time.sleep(5)
```

## Cache and link

Machine code reloads without recompiling, over 100x faster for a large program. An
object file links into a C program.

```python
code = f.to_machine()               # bytes; reload only on this CPU and libfaust version
f2 = Factory.from_machine(code)

f.write_object_file("osc.o")        # link into C; from_machine cannot load it
f.to_bitcode()                      # LLVM .bc bytes; also to_ir() -> str
```

Do not load untrusted machine code: LLVM aborts the process on a corrupt object.

## Soundfiles and resampling

`create_dsp` loads the WAV, FLAC, or MP3 files named by `soundfile` primitives, and
resamples them to the DSP rate. `resample` converts audio offline.

```python
player = Factory.from_file("player.dsp").create_dsp(soundfile_dirs=["samples"])

from nanofaust import resample
left, right = resample(stereo, 44100, 48000)    # stereo: float32, shape (2, frames)
```

## Threads

Compiling and `compute` release the GIL. Each `Dsp` can run on its own thread, also on
free-threaded CPython 3.14t and 3.15t.

```python
from concurrent.futures import ThreadPoolExecutor

dsps = [f.create_dsp() for _ in range(4)]
for d in dsps:
    d.init(48000)
bufs = [np.zeros((1, 48000), dtype=np.float32) for _ in dsps]
with ThreadPoolExecutor() as pool:
    list(pool.map(lambda d, b: d.compute([], b), dsps, bufs))
```

## Export

Translate Faust to another language, draw its block diagram, or inline its imports.

```python
from nanofaust import expand, generate, write_svg

src = 'import("stdfaust.lib"); process = os.osc(440);'
generate(src, lang="rust")          # also c, cpp, cmajor, julia, ...
write_svg(src, "diagrams")          # returns diagrams/nanofaust-svg/process.svg
expand(src)                         # the source with every import inlined
```

The diagram of `src`. Open it to follow the blue boxes into their definitions.

[![Block diagram of os.osc(440)](diagrams/process.svg)](diagrams/process.svg)

## Command line

The `nanofaust` command, also `python3 -m nanofaust`, does the same from a shell.

```sh
nanofaust info synth.dsp                        # inputs, outputs, and controls
nanofaust render synth.dsp -o out.wav -d 2      # offline into a WAV file
nanofaust play synth.dsp --midi --nvoices 8     # on the default device, from MIDI
```

## More

- [Python API](api.md): every class and function, from the package's docstrings.
- [Command line](cli.md): every command and option.
- The [README](https://github.com/shakfu/nanofaust#readme) covers each feature's limits,
  threading rules, and building from source.
