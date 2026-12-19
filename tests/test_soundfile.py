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
    out = render(reader(f"{{'{tmp_path}/s.wav'}}", 2).create_dsp(resample=False), 3)
    assert out[:2, 0].tolist() == [3, 44100]
    assert (out[2:] * 32768).tolist() == [left, right]


def test_parts(tmp_path: Path) -> None:
    write_wav(tmp_path / "a.wav", [[100, 200]], 44100)
    write_wav(tmp_path / "b.wav", [[300, 400, 500]], 22050)
    url = "{'a.wav';'b.wav'}"
    for part, rate, samples in [(0, 44100, [100, 200]), (1, 22050, [300, 400, 500])]:
        dsp = reader(url, 1, part).create_dsp([str(tmp_path)], resample=False)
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


DATA = Path(__file__).parent / "data"


def test_flac() -> None:
    """s.flac: lossless 16-bit stereo at 44100 Hz, so samples match exactly."""
    out = render(reader(f"{{'{DATA}/s.flac'}}", 2).create_dsp(resample=False), 4)
    assert out[:2, 0].tolist() == [4, 44100]
    assert (out[2:] * 32768).tolist() == [
        [0, 8192, 16384, -8192],
        [-8192, 0, 24576, 100],
    ]


def test_mp3() -> None:
    """sine.mp3: 0.25 s of 1000 Hz at 44100 Hz. Lossy, so check length and pitch."""
    out = render(reader(f"{{'{DATA}/sine.mp3'}}", 1).create_dsp(resample=False), 11025)
    length, rate = int(out[0, 0]), out[1, 0]
    assert rate == 44100
    assert abs(length - 11025) <= 1152  # one MP3 frame of encoder padding
    signal = out[2, : min(length, 11025)]
    peak_hz = np.argmax(np.abs(np.fft.rfft(signal))) * rate / len(signal)
    assert abs(peak_hz - 1000) < 10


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


# -- resampling to the init rate ---------------------------------------------


def sine(freq: float, frames: int, rate: int) -> list[int]:
    return [round(16000 * np.sin(2 * np.pi * freq * i / rate)) for i in range(frames)]


def peak_hz(signal: np.ndarray, rate: float) -> float:
    return float(np.argmax(np.abs(np.fft.rfft(signal))) * rate / len(signal))


def test_resampled_to_init_rate(tmp_path: Path) -> None:
    write_wav(tmp_path / "s.wav", [sine(1000, 11025, 44100)], 44100)
    dsp = reader("{'s.wav'}", 1).create_dsp([str(tmp_path)])
    for rate in (48000, 96000, 48000):  # each init converts from the decoded original
        dsp.init(rate)
        out = np.zeros((3, rate // 4), dtype=np.float32)
        dsp.compute(np.zeros((0, rate // 4), dtype=np.float32), out)
        assert out[:2, 0].tolist() == [rate // 4, rate]
        assert abs(peak_hz(out[2], rate) - 1000) < 5
        assert abs(np.abs(out[2]).max() - 16000 / 32768) < 0.01


def test_parts_resampled_to_init_rate(tmp_path: Path) -> None:
    write_wav(tmp_path / "a.wav", [[8192] * 441], 44100)
    write_wav(tmp_path / "b.wav", [[8192] * 220], 22050)
    for part, length in [(0, 480), (1, 479)]:  # round(220 * 48000 / 22050) = 479
        dsp = reader("{'a.wav';'b.wav'}", 1, part).create_dsp([str(tmp_path)])
        out = render(dsp, 480)
        assert out[:2, 0].tolist() == [length, 48000]
        np.testing.assert_allclose(
            out[2, 100:380], 0.25, atol=2e-3
        )  # away from the edges


def test_voices_share_resampled_file(tmp_path: Path) -> None:
    write_wav(tmp_path / "s.wav", [[8192] * 4410], 44100)
    code = (
        'f = hslider("freq", 440, 20, 2000, 1); g = hslider("gain", 1, 0, 1, 0.01);'
        ' process = button("gate") * g * (0, (+(1) ~ _) - 1 : soundfile("s[url:{\'s.wav\'}]", 1)'
        " : !, !, _);"
    )
    dsp = Factory.from_string(code).create_dsp([str(tmp_path)], nvoices=4)
    dsp.init(96000)
    dsp.init(48000)  # frees the 96 kHz copy: every voice must follow
    dsp.midi([0x90, 60, 127])
    dsp.midi([0x90, 64, 127])
    out = np.zeros((1, 1024), dtype=np.float32)
    dsp.compute(np.zeros((0, 1024), dtype=np.float32), out)
    np.testing.assert_allclose(out[0, 200:800], 0.5, atol=1e-3)  # two voices


def test_failed_resample_changes_nothing(tmp_path: Path) -> None:
    write_wav(tmp_path / "s.wav", [[8192] * 100], 8000)
    dsp = reader("{'s.wav'}", 1).create_dsp([str(tmp_path)])
    dsp.init(16000)
    with pytest.raises(ValueError, match="factor of at most 256"):
        dsp.init(8000 * 257)
    assert dsp.sample_rate == 16000
    out = np.zeros((3, 4), dtype=np.float32)
    dsp.compute(np.zeros((0, 4), dtype=np.float32), out)
    assert out[:2, 0].tolist() == [200, 16000]


def test_resample_quality(tmp_path: Path) -> None:
    write_wav(tmp_path / "s.wav", [sine(15000, 4410, 44100)], 44100)
    factory = reader("{'s.wav'}", 1)
    renders = {
        q: render(factory.create_dsp([str(tmp_path)], resample_quality=q), 4800)[2]
        for q in ("best", "medium", "fastest")
    }
    # fastest's shorter filter attenuates 15 kHz more than best's, so the setting must apply.
    level = {q: np.abs(y[1000:3800]).max() for q, y in renders.items()}
    assert level["best"] > level["fastest"] and not np.array_equal(
        renders["best"], renders["medium"]
    )
    with pytest.raises(ValueError, match="unknown quality"):
        factory.create_dsp([str(tmp_path)], resample_quality="nope")
