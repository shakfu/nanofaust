"""Minimal wrapper of the libfaust LLVM backend"""

from collections.abc import Sequence

from typing_extensions import Buffer


def _set_library_dir(arg: str, /) -> None: ...

def version() -> str:
    """libfaust version."""

def machine_target() -> str:
    """LLVM target (triple:cpu) of this machine."""

class Factory:
    """A Faust program compiled to native code by LLVM."""

    @staticmethod
    def from_string(code: str, name: str = 'nanofaust', args: Sequence[str] = [], opt_level: int = -1) -> Factory:
        """Compile Faust source. opt_level -1 means maximum."""

    @staticmethod
    def from_file(path: str, args: Sequence[str] = [], opt_level: int = -1) -> Factory:
        """Compile a Faust source file."""

    @staticmethod
    def from_bitcode(bitcode: Buffer, opt_level: int = -1) -> Factory:
        """Load a factory from LLVM bitcode (bytes-like)."""

    @staticmethod
    def from_ir(ir: str, opt_level: int = -1) -> Factory:
        """Load a factory from textual LLVM IR."""

    @staticmethod
    def from_machine(machine_code: Buffer) -> Factory:
        """Load a factory from machine code (bytes-like) made on this machine."""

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

    def create_dsp(self) -> Dsp:
        """Create a DSP instance."""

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
