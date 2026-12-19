"""Minimal wrapper of the libfaust LLVM backend"""

import array
from collections.abc import Iterable, Sequence
import os

from typing_extensions import Buffer


def expand(code: str, name: str = 'nanofaust', args: Sequence[str] = []) -> str:
    """
    Faust source with every import inlined, so it compiles without the libraries.
    """

def _generate_files(arg0: str, arg1: str, arg2: Sequence[str], /) -> None: ...

def _set_library_dir(arg: str, /) -> None: ...

def version() -> str:
    """libfaust version."""

def machine_target() -> str:
    """LLVM target (triple:cpu) of this machine."""

def _read_audio(path: str) -> tuple[list[array.array[float]], int]: ...

def _write_wav(path: str, data: Buffer | Sequence[Buffer], rate: int, format: str = 's16') -> None: ...

def resample(data: Buffer | Sequence[Buffer], from_rate: int, to_rate: int, quality: str = 'best') -> list[array.array[float]]:
    """
    Convert audio from from_rate to to_rate with libsamplerate.

    data is shaped like compute's arguments: a C-contiguous float32 buffer shaped
    (channels, frames), or a sequence of 1-D float32 buffers. Returns one array('f') per
    channel. quality is best, medium, or fastest. Raises ValueError for an unknown quality,
    or rates that differ by a factor above 256.
    """

class Factory:
    """A Faust program compiled to native code by LLVM."""

    @staticmethod
    def from_string(code: str, name: str = 'nanofaust', args: Sequence[str] = [], opt_level: int = -1) -> Factory:
        """Compile Faust source. opt_level -1 means maximum."""

    @staticmethod
    def from_file(path: str, args: Sequence[str] = [], opt_level: int = -1) -> Factory:
        """
        Compile a Faust source file. Its imports are also searched for in the file's
        directory, after any -I paths in args and before the Faust libraries.
        """

    @staticmethod
    def from_bitcode(bitcode: Buffer, opt_level: int = -1) -> Factory:
        """Load a factory from LLVM bitcode (bytes-like)."""

    @staticmethod
    def from_ir(ir: str, opt_level: int = -1) -> Factory:
        """Load a factory from textual LLVM IR."""

    @staticmethod
    def from_machine(machine_code: Buffer) -> Factory:
        """
        Load a factory from machine code (bytes-like) made by to_machine on this machine.
        """

    @property
    def name(self) -> str: ...

    @property
    def sha_key(self) -> str: ...

    @property
    def dsp_code(self) -> str: ...

    @property
    def json(self) -> str: ...

    @property
    def compile_options(self) -> str: ...

    @property
    def library_list(self) -> list[str]: ...

    @property
    def warnings(self) -> list[str]: ...

    def to_bitcode(self) -> bytes:
        """LLVM bitcode, as written to a .bc file."""

    def to_ir(self) -> str:
        """Textual LLVM IR."""

    def to_machine(self) -> bytes:
        """Native machine code (an object file) for this machine."""

    def write_object_file(self, path: str) -> None:
        """Write a native object file (.o) for this machine."""

    def create_dsp(self, soundfile_dirs: Sequence[str] = [], nvoices: int | None = None, effect: Factory | None = None, resample: bool = True, resample_quality: str = 'medium') -> Dsp:
        """
        Create a DSP instance.

        soundfile_dirs: where soundfile primitives look for relative names (WAV, FLAC, MP3)
        after the working directory. Raises RuntimeError if a file cannot be loaded.

        nvoices: number of voices played by midi() notes, through the controls named freq
        (or key), gain (or vel, velocity), and gate. 0 means one plain instance. None uses
        the program's nvoices option, or 0.

        effect: a factory run once on the output, after the voices are mixed. It must have
        as many inputs as this one has outputs.

        resample: convert soundfiles to the rate passed to init, which the soundfile rate
        output then reports. False keeps each file at its own rate.

        resample_quality: best, medium, or fastest, as for resample(). medium is 3.4x
        faster than best, with a 90% passband.
        """

class Control:
    """A control or bargraph of a Dsp."""

    @property
    def path(self) -> str: ...

    @property
    def label(self) -> str: ...

    @property
    def kind(self) -> str:
        """button, checkbox, hslider, vslider, nentry, hbargraph, or vbargraph."""

    @property
    def init(self) -> float: ...

    @property
    def min(self) -> float: ...

    @property
    def max(self) -> float: ...

    @property
    def step(self) -> float: ...

    @property
    def metadata(self) -> dict[str, str]:
        """Such as {"unit": "Hz", "midi": "ctrl 1"}."""

    def __repr__(self) -> str: ...

class Dsp:
    """An instance of a compiled Faust program."""

    @property
    def num_inputs(self) -> int: ...

    @property
    def num_outputs(self) -> int: ...

    @property
    def sample_rate(self) -> int: ...

    def init(self, sample_rate: int) -> None:
        """Initialize class tables and instance state."""

    def instance_clear(self) -> None:
        """Reset state, keep control values."""

    def instance_reset_user_interface(self) -> None:
        """Reset control values to their defaults."""

    @property
    def params(self) -> dict[str, float]:
        """Control values keyed by full path."""

    @property
    def controls(self) -> list[Control]:
        """Every control and bargraph, with its range and metadata."""

    @property
    def num_voices(self) -> int:
        """Number of voices, or 0 if not polyphonic."""

    @property
    def active_voices(self) -> int:
        """Voices playing or releasing a note."""

    def midi(self, message: Buffer | Iterable[int]) -> None:
        """
        Queue one MIDI message, such as [0x90, 60, 100], for the start of the next block.
        Notes play voices; controls with [midi:...] metadata follow their messages.
        SysEx and other messages Faust cannot map are ignored.
        """

    def get_param(self, key: str) -> float:
        """Read a control by full path, short name, or label."""

    def set_param(self, key: str, value: float) -> None:
        """Set a control by full path, short name, or label."""

    def compute(self, inputs: Buffer | Sequence[Buffer], outputs: Buffer | Sequence[Buffer]) -> None:
        """
        Process audio. Each argument is a C-contiguous float32 buffer shaped
        (channels, frames), or a sequence of 1-D float32 buffers, one per channel.
        Any buffer-protocol or DLPack object works (memoryview, array.array,
        numpy). Inputs may be read-only. Buffers are never copied or converted.
        Runs without the GIL; calls on one instance are serialized.
        """

def midi_inputs() -> list[str]:
    """Names of the MIDI input ports, hardware and software."""

class MidiInput:
    """
    Plays a Dsp from MIDI ports until closed. Use as a context manager, or
    call close.
    """

    def __init__(self, arg0: Dsp, /, *, port: str = '') -> None:
        """
        Open the port with this exact name from midi_inputs(); the first match wins if
        names repeat. "" opens every port present now, because systems have no default
        MIDI input. Messages go to Dsp.midi. Raises RuntimeError if there is no port.
        """

    def close(self) -> None:
        """Stop receiving. Notes still held keep playing. No effect if closed."""

    @property
    def ports(self) -> list[str]:
        """Names of the ports opened."""

    def __enter__(self) -> MidiInput: ...

    def __exit__(self, *args: object) -> None: ...

def midi_outputs() -> list[str]:
    """Names of the MIDI output ports, hardware and software."""

class MidiOutput:
    """
    Sends the bargraphs that have [midi:...] metadata to a MIDI port until
    closed. Use as a context manager, or call close.
    """

    def __init__(self, arg0: Dsp, /, *, port: str) -> None:
        """
        Open the port with this exact name from midi_outputs(); the first match wins if
        names repeat. Sends the current values, then changes, read once per computed block.
        Raises ValueError if the program has no such bargraph.
        """

    def close(self) -> None:
        """
        Send what is queued, then a note-off for each note still on. No effect if closed.
        """

    @property
    def port(self) -> str: ...

    @property
    def dropped(self) -> int:
        """Messages lost because the port was too slow or failed."""

    def __enter__(self) -> MidiOutput: ...

    def __exit__(self, *args: object) -> None: ...

class _MidiSource:
    def __init__(self, name: str) -> None: ...

    def send(self, message: bytes) -> None: ...

class _MidiDestination:
    def __init__(self, name: str) -> None: ...

    def take(self) -> list[list[int]]:
        """Messages received since the last call."""

def audio_devices(backend: str = '') -> dict[str, list[str]]:
    """
    Device names under the keys "output" and "input", the OS default first.
    """

class AudioDevice:
    """
    Runs a Dsp on an audio device, on a native thread without the GIL.
    Use as a context manager, or call start and stop.
    """

    def __init__(self, arg0: Dsp, /, *, output: str = '', input: str = '', block_size: int = 0, backend: str = '') -> None:
        """
        Open an output, and an input if the DSP has inputs, at the Dsp sample rate. If
        Dsp.init has not been called, open at the output's native rate and call it with
        that rate, so the output is not resampled. output and input are exact names from
        audio_devices(); "" means the OS default, and the first match wins if names
        repeat. block_size is a hint in frames; 0 means the backend default. backend is a
        miniaudio name such as "ALSA"; "Null" runs without hardware. Raises
        RuntimeError if no device opens.
        """

    def start(self) -> None:
        """Start audio. No effect if running."""

    def stop(self) -> None:
        """Stop audio and any recording, keeping DSP state. No effect if stopped."""

    def record(self, path: str | os.PathLike[str]) -> None:
        """
        Write what the device plays to a 32-bit float WAV file, until stop_recording or stop.
        """

    def stop_recording(self) -> None:
        """
        Finish the file. Raises RuntimeError if it is incomplete. No effect if not recording.
        """

    @property
    def running(self) -> bool: ...

    @property
    def output(self) -> str:
        """Name of the output device."""

    @property
    def input(self) -> str:
        """Name of the input device, or "" if the DSP has no inputs."""

    @property
    def native_sample_rate(self) -> int:
        """
        Output hardware rate. miniaudio resamples if it differs from dsp.sample_rate.
        """

    @property
    def skipped(self) -> int:
        """Periods played as silence because another thread was using the Dsp."""

    def __enter__(self) -> AudioDevice: ...

    def __exit__(self, *args: object) -> None: ...

    def _process(self, input: Buffer, output: Buffer) -> None: ...
