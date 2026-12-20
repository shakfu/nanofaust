"""Run the Python examples on docs/index.md in order, so they stay working."""

import re
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from conftest import NAME, find

import nanofaust
from nanofaust._core import _MidiDestination, _write_wav

DOC = Path(__file__).parent.parent / "docs" / "index.md"
BLOCKS = re.findall(r"```python\n(.*?)```", DOC.read_text(encoding="utf-8"), re.DOTALL)
MIDI = [b for b in BLOCKS if "MidiInput(" in b or "MidiOutput(" in b]


class NullDevice(nanofaust.AudioDevice):
    def __init__(self, dsp: nanofaust.Dsp, **kwargs: Any) -> None:
        super().__init__(dsp, backend="Null", **kwargs)


@pytest.fixture
def docdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The files the examples name, no audio hardware, and no waiting on the user."""
    (tmp_path / "synth.dsp").write_text(
        'import("stdfaust.lib"); process = os.osc(440);'
    )
    (tmp_path / "player.dsp").write_text(
        "process = 0, (+(1) ~ _) : soundfile(\"s[url:{'tone.wav'}]\", 1) : !, !, _;"
    )
    (tmp_path / "samples").mkdir()
    _write_wav(
        str(tmp_path / "samples" / "tone.wav"), np.zeros((1, 4410), np.float32), 44100
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(nanofaust, "AudioDevice", NullDevice)
    monkeypatch.setattr("builtins.input", lambda *args: "")
    sleep = time.sleep
    monkeypatch.setattr(time, "sleep", lambda s: sleep(min(s, 1.0)))
    return tmp_path


def run(blocks: list[str]) -> dict[str, Any]:
    ns: dict[str, Any] = {"stereo": np.zeros((2, 4410), np.float32)}
    for block in blocks:
        exec(block, ns)  # noqa: S102 (the docs are ours)
    return ns


def test_home_examples(docdir: Path) -> None:
    assert len(MIDI) == 2
    ns = run([b for b in BLOCKS if b not in MIDI])
    assert np.abs(ns["outputs"]).max() > 0
    assert ns["dsp"].get_param("freq") == 330
    assert ns["synth"].num_voices == 8
    assert len(ns["left"]) == 4800
    assert all(np.abs(b).max() > 0 for b in ns["bufs"])
    for name in ["osc.o", "take.wav", "diagrams/nanofaust-svg/process.svg"]:
        assert (docdir / name).stat().st_size > 0


def test_home_midi_example(
    docdir: Path, destination: _MidiDestination, monkeypatch: pytest.MonkeyPatch
) -> None:
    port = find(NAME)
    monkeypatch.setattr(nanofaust, "midi_outputs", lambda: [port])
    run(BLOCKS)
    assert [0x90, 60, 100] in destination.take()
