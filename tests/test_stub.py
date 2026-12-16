"""The committed type stub must match the compiled module."""

import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("nanobind.stubgen")

STUB = Path(__file__).parent.parent / "src" / "nanofaust" / "_core.pyi"


def test_stub_is_current(tmp_path: Path) -> None:
    out = tmp_path / "_core.pyi"
    cmd = [
        sys.executable,
        "-m",
        "nanobind.stubgen",
        "-q",
        "-P",
        "-m",
        "nanofaust._core",
    ]
    subprocess.run([*cmd, "-o", str(out)], check=True, capture_output=True)
    assert out.read_text() == STUB.read_text(), "stub is stale: run `make stubs`"
