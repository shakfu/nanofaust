"""Tests for the soundfile primitive."""

import array
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from nanofaust import Dsp, Factory


def write_wav(path: Path, channels: list[list[int]], sample_rate: int = 48000) -> None:
    frames = array.array("h", (s for frame in zip(*channels) for s in frame))
    with wave.open(str(path), "wb") as w:
        w.setnchannels(len(channels))
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(frames.tobytes())


def reader(url: str, channels: int, part: int = 0) -> Factory:
    """Outputs length, rate, then each channel, reading frame 0, 1, 2, ..."""
    return Factory.from_string(
        f'process = {part}, (+(1) ~ _) - 1 : soundfile("s[url:{url}]", {channels});'
    )


def render(dsp: Dsp, frames: int) -> np.ndarray:
    dsp.init(48000)
    out = np.zeros((dsp.num_outputs, frames), dtype=np.float32)
    dsp.compute(np.zeros((0, frames), dtype=np.float32), out)
    return out


def test_samples_length_and_rate(tmp_path: Path) -> None:
    left, right = [0, 8192, 16384], [-8192, 0, 24576]
    write_wav(tmp_path / "s.wav", [left, right], 44100)
    out = render(reader(f"{{'{tmp_path}/s.wav'}}", 2).create_dsp(), 3)
    assert out[:2, 0].tolist() == [3, 44100]
    assert (out[2:] * 32768).tolist() == [left, right]


def test_parts(tmp_path: Path) -> None:
    write_wav(tmp_path / "a.wav", [[100, 200]], 44100)
    write_wav(tmp_path / "b.wav", [[300, 400, 500]], 22050)
    url = "{'a.wav';'b.wav'}"
    for part, rate, samples in [(0, 44100, [100, 200]), (1, 22050, [300, 400, 500])]:
        dsp = reader(url, 1, part).create_dsp(soundfile_dirs=[str(tmp_path)])
        out = render(dsp, len(samples))
        assert out[:2, 0].tolist() == [len(samples), rate]
        assert (out[2] * 32768).tolist() == samples


def test_search_order(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for value, name in enumerate(["cwd", "first", "second"], 1):
        (tmp_path / name).mkdir()
        write_wav(tmp_path / name / "s.wav", [[value]])
    dirs = [
        str(tmp_path / "missing"),
        str(tmp_path / "first"),
        str(tmp_path / "second"),
    ]
    factory = reader("{'s.wav'}", 1)
    monkeypatch.chdir(tmp_path)
    assert render(factory.create_dsp(dirs), 1)[2, 0] * 32768 == 2
    monkeypatch.chdir(tmp_path / "cwd")
    assert render(factory.create_dsp(dirs), 1)[2, 0] * 32768 == 1


def test_missing_file_raises() -> None:
    with pytest.raises(RuntimeError, match=r"'nope\.wav' not found"):
        reader("{'nope.wav'}", 1).create_dsp()


def test_undecodable_file_raises(tmp_path: Path) -> None:
    (tmp_path / "bad.wav").write_bytes(b"not audio" * 100)
    with pytest.raises(RuntimeError, match=r"cannot decode soundfile .*bad\.wav"):
        reader("{'bad.wav'}", 1).create_dsp([str(tmp_path)])


def from_bitcode(f: Factory) -> Factory:
    return Factory.from_bitcode(f.to_bitcode())


def from_machine(f: Factory) -> Factory:
    return Factory.from_machine(f.to_machine())


@pytest.mark.parametrize("reload", [from_bitcode, from_machine])
def test_reloaded_factory_loads_files(
    tmp_path: Path, reload: Callable[[Factory], Factory]
) -> None:
    write_wav(tmp_path / "s.wav", [[8192]])
    dsp = reload(reader("{'s.wav'}", 1)).create_dsp([str(tmp_path)])
    assert render(dsp, 1)[2, 0] == 0.25


def test_library_player(tmp_path: Path) -> None:
    write_wav(tmp_path / "s.wav", [[8192] * 100])
    code = 'import("stdfaust.lib"); process = so.loop(soundfile("s[url:{\'s.wav\'}]", 1), 0);'
    out = render(Factory.from_string(code).create_dsp([str(tmp_path)]), 300)
    np.testing.assert_allclose(out[0, 10:], 0.25)
