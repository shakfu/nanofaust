"""Tests for nanofaust.resample."""

import array

import numpy as np
import pytest

from nanofaust import resample


def tone(freq: float, frames: int, rate: int) -> np.ndarray:
    return np.sin(2 * np.pi * freq * np.arange(frames) / rate).astype(np.float32)


@pytest.mark.parametrize("quality", ["best", "medium", "fastest"])
@pytest.mark.parametrize(
    ("src", "dst"), [(44100, 48000), (48000, 44100), (48000, 8000)]
)
def test_length_pitch_and_level(quality: str, src: int, dst: int) -> None:
    (out,) = resample(tone(1000, src, src)[None, :], src, dst, quality)
    assert isinstance(out, array.array) and out.typecode == "f"
    assert len(out) == dst  # one second in, one second out
    y = np.asarray(out)
    assert abs(np.argmax(np.abs(np.fft.rfft(y))) - 1000) <= 1  # 1 Hz bins
    assert abs(np.abs(y[dst // 10 : -dst // 10]).max() - 1) < 0.01


def test_channel_layouts() -> None:
    block = np.stack([np.full(100, 0.5, np.float32), np.full(100, -0.25, np.float32)])
    planes = [array.array("f", [0.5] * 100), array.array("f", [-0.25] * 100)]
    for data in (block, planes):
        out = resample(data, 8000, 16000)
        assert [len(c) for c in out] == [200, 200]
        # Away from the edges, where the sinc filter rings on the step from silence.
        middle = np.asarray(out)[:, 80:120]
        np.testing.assert_allclose(
            middle, np.broadcast_to([[0.5], [-0.25]], middle.shape), atol=2e-3
        )
    assert resample(np.zeros((0, 10), np.float32), 8000, 16000) == []


def test_errors() -> None:
    x = np.zeros((1, 10), np.float32)
    with pytest.raises(ValueError, match="unknown quality"):
        resample(x, 8000, 16000, "nope")
    for src, dst in [(0, 48000), (48000, -1), (1000, 257000)]:
        with pytest.raises(ValueError, match="factor of at most 256"):
            resample(x, src, dst)
    with pytest.raises(TypeError, match="float32"):
        resample(np.zeros((1, 10)), 8000, 16000)
    with pytest.raises(ValueError, match="differ in length"):
        resample([np.zeros(3, np.float32), np.zeros(4, np.float32)], 8000, 16000)
