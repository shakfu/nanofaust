"""Translate Faust source to other languages and to block diagrams."""

import shutil
import tempfile
from collections.abc import Sequence
from pathlib import Path

from nanofaust._core import _generate_files


def generate(
    code: str, lang: str = "cpp", name: str = "nanofaust", args: Sequence[str] = ()
) -> str:
    """Translate Faust source with another Faust backend, such as cpp, c, or rust.

    Raises RuntimeError if the code or lang is invalid, and ValueError for wasm and wast:
    libfaust returns before their output is completely written.
    """
    if lang.startswith("was"):
        raise ValueError(f"the {lang} backend is not supported")
    with tempfile.TemporaryDirectory() as tmp:
        # Without -o, libfaust prints the result to stdout.
        _generate_files(code, name, ["-lang", lang, *args, "-O", tmp, "-o", "out"])
        return (Path(tmp) / "out").read_text(encoding="utf-8")


def write_svg(
    code: str, out_dir: str | Path, name: str = "nanofaust", args: Sequence[str] = ()
) -> Path:
    """Write the block diagram of Faust source as linked SVG files.

    Creates out_dir/NAME-svg, replacing it if present, and returns its process.svg.
    """
    with tempfile.TemporaryDirectory() as tmp:
        _generate_files(code, name, ["-svg", *args, "-O", tmp, "-o", "unused"])
        dest = Path(out_dir) / f"{name}-svg"
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(Path(tmp) / f"{name}-svg", dest)
    return dest / "process.svg"
