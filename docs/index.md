# nanofaust

Compile [Faust](https://faust.grame.fr) programs to native code with the libfaust LLVM
backend. Run them on buffers, audio devices, and MIDI ports.

```sh
pip install nanofaust
```

The wheel links libfaust and LLVM statically, and bundles the Faust libraries. It needs
no Faust install. macOS and Linux only.

## Compile

A `Factory` is a compiled program. Build one from source, a `.dsp` file, bitcode, IR, or
cached machine code. Compile errors raise `RuntimeError`.

```python
from nanofaust import Factory

f = Factory.from_string('import("stdfaust.lib"); process = os.osc(440);')
f = Factory.from_file("synth.dsp", args=["-vec"])    # extra Faust compiler flags
```

## Process buffers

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

## Audio devices

`AudioDevice` plays a `Dsp` on a sound card. The audio thread runs in C++ and never
takes the GIL, so controls can change while it plays.

```python
import time
from nanofaust import AudioDevice, audio_devices

audio_devices()                     # {"input": [...], "output": [...]}

with AudioDevice(dsp) as audio:     # default output; default input if the DSP has inputs
    audio.record("take.wav")        # 32-bit float WAV of what it plays
    dsp.set_param("freq", 330)
    time.sleep(2)
```

## Polyphony and effects

`nvoices` allocates voices to notes, through controls named `freq`, `gain`, and `gate`.
An `effect` runs once on the mix of the voices.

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
synth.midi([0x90, 60, 100])         # note on, applied at the next compute
```

## MIDI

`MidiInput` plays a `Dsp` from MIDI ports, such as `synth` above. `MidiOutput` sends bargraphs that have
`[midi:...]` metadata to a port.

```python
from nanofaust import MidiInput, MidiOutput, midi_inputs, midi_outputs

midi_inputs(), midi_outputs()                   # port names
with AudioDevice(synth), MidiInput(synth):      # every input port, or port="..."
    input("Play; press Enter to stop")

# Sends note 60 on channel 1 twice a second.
seq = Factory.from_string("""
import("stdfaust.lib");
process = attach(0, os.lf_pulsetrain(2, 0.5) * 100 : hbargraph("n [midi:keyon 60 1]", 0, 127));
""").create_dsp()
with AudioDevice(seq), MidiOutput(seq, port=midi_outputs()[0]):
    time.sleep(5)
```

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
