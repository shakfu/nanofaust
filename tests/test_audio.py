"""Tests for AudioDevice. They use miniaudio's Null backend: a real thread, no hardware."""

import gc
import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from nanofaust import AudioDevice, Dsp, Factory, audio_devices

# n counts the samples computed since init.
COUNTER = 'n = +(1) ~ _; process = attach(0, n : hbargraph("n", 0, 1));'


def make(source: str, sample_rate: int = 48000) -> Dsp:
    dsp = Factory.from_string(source).create_dsp()
    dsp.init(sample_rate)
    return dsp


def wait_for(condition: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() > deadline:
            return False
        time.sleep(0.005)
    return True


def test_context_manager_runs_dsp() -> None:
    dsp = make(COUNTER)
    with AudioDevice(dsp, backend="Null") as audio:
        assert audio.running
        assert wait_for(lambda: dsp.get_param("n") > 0)
    assert not audio.running
    stopped_at = dsp.get_param("n")
    time.sleep(0.05)
    assert dsp.get_param("n") == stopped_at


def test_restart_keeps_state() -> None:
    dsp = make(COUNTER)
    audio = AudioDevice(dsp, backend="Null")
    assert not audio.running
    audio.start()
    audio.start()  # no effect
    assert wait_for(lambda: dsp.get_param("n") > 0)
    audio.stop()
    audio.stop()  # no effect
    before = dsp.get_param("n")
    audio.start()
    assert wait_for(lambda: dsp.get_param("n") > before)


def test_device_stops_when_block_raises() -> None:
    audio = AudioDevice(make(COUNTER), backend="Null")
    with pytest.raises(KeyError), audio:
        raise KeyError
    assert not audio.running


def test_duplex() -> None:
    # The Null backend captures silence, so the bargraph reads 0 + 1.
    dsp = make('process = _ : +(1) : hbargraph("n", 0, 1);')
    assert dsp.num_inputs == 1
    with AudioDevice(dsp, backend="Null"):
        assert wait_for(lambda: dsp.get_param("n") == 1.0)


def test_callback_channel_layout() -> None:
    # 3 inputs, 2 outputs, and a frame count above and not a multiple of the internal
    # block, so a wrong stride or offset changes the result.
    dsp = make("process(a, b, c) = a + 10 * b, c';")
    audio = AudioDevice(dsp, backend="Null")
    inp = np.random.default_rng(0).standard_normal((1300, 3)).astype(np.float32)
    out = np.zeros((1300, 2), dtype=np.float32)
    audio._process(inp, out)
    np.testing.assert_allclose(out[:, 0], inp[:, 0] + 10 * inp[:, 1], rtol=1e-4)
    np.testing.assert_array_equal(out[1:, 1], inp[:-1, 2])


def test_set_param_while_running() -> None:
    dsp = make('process = hslider("x", 0, 0, 1, 0.01) : hbargraph("y", 0, 1);')
    with AudioDevice(dsp, backend="Null"):
        dsp.set_param("x", 0.5)
        assert wait_for(lambda: dsp.get_param("y") == 0.5)


def test_busy_dsp_skips_periods() -> None:
    # The audio thread must not wait for an offline compute on the same instance.
    dsp = make('import("stdfaust.lib"); process = dm.zita_light;')
    frames = 1_000_000
    buf = np.zeros((2, frames), dtype=np.float32)
    with AudioDevice(dsp, block_size=64, backend="Null") as audio:
        deadline = time.monotonic() + 5
        while not audio.skipped and time.monotonic() < deadline:
            dsp.compute(buf, buf.copy())
        assert audio.skipped > 0


def test_concurrent_start_stop() -> None:
    audio = AudioDevice(make(COUNTER), block_size=64, backend="Null")

    def toggle(i: int) -> None:
        (audio.start if i % 2 else audio.stop)()

    with ThreadPoolExecutor(8) as pool:
        list(pool.map(toggle, range(100)))
    audio.stop()
    assert not audio.running


def test_device_keeps_dsp_alive_and_dies_running() -> None:
    for _ in range(20):
        audio = AudioDevice(make(COUNTER), block_size=64, backend="Null")
        audio.start()
        gc.collect()
        assert audio.running
        del audio  # destroyed while the audio thread runs


def test_uses_dsp_sample_rate() -> None:
    dsp = make(COUNTER, 44100)
    audio = AudioDevice(dsp, backend="Null")
    assert audio.native_sample_rate == 44100
    dsp.init(48000)
    with pytest.raises(RuntimeError, match="sample rate changed"):
        audio.start()


def test_uninitialized_dsp_opens_at_native_rate() -> None:
    dsp = Factory.from_string(COUNTER).create_dsp()
    assert dsp.sample_rate == 0
    with AudioDevice(dsp, backend="Null") as audio:
        assert dsp.sample_rate == audio.native_sample_rate > 0
        assert wait_for(lambda: dsp.get_param("n") > 0)
    dsp.init(22050)  # an initialized Dsp keeps its rate
    with AudioDevice(dsp, backend="Null"):
        assert dsp.sample_rate == 22050


def test_signature_leaves_room_to_grow() -> None:
    # dsp is positional-only and options keyword-only, so either can be extended later.
    dsp = make(COUNTER)
    call: Any = AudioDevice  # both calls are wrong on purpose
    with pytest.raises(TypeError):
        call(dsp=dsp, backend="Null")
    with pytest.raises(TypeError):
        call(dsp, "", backend="Null")


def test_unknown_backend() -> None:
    with pytest.raises(ValueError, match="expected one of: .*Null"):
        AudioDevice(make(COUNTER), backend="nope")


def test_select_device_by_name() -> None:
    devices = audio_devices("Null")
    (output,), (input_,) = devices["output"], devices["input"]
    assert output != input_
    dsp = make('process = _ : +(1) : hbargraph("n", 0, 1);')
    with AudioDevice(dsp, output=output, input=input_, backend="Null") as audio:
        assert (audio.output, audio.input) == (output, input_)
        assert wait_for(lambda: dsp.get_param("n") == 1.0)


def test_unknown_device_lists_names() -> None:
    (output,) = audio_devices("Null")["output"]
    dsp = make("process = _;")
    with pytest.raises(ValueError, match=f"no output device 'nope'.*{output}"):
        AudioDevice(dsp, output="nope", backend="Null")
    with pytest.raises(ValueError, match="no input device 'nope'"):
        AudioDevice(dsp, input="nope", backend="Null")


def test_input_name_needs_dsp_inputs() -> None:
    dsp = make(COUNTER)
    assert AudioDevice(dsp, backend="Null").input == ""
    with pytest.raises(ValueError, match="no inputs"):
        AudioDevice(dsp, input=audio_devices("Null")["input"][0], backend="Null")


# -- recording ---------------------------------------------------------------


def read_wav(path: Path, channels: int, frames: int) -> np.ndarray:
    """Read a WAV back with the soundfile primitive; prepends its length."""
    code = (
        f"process = 0, (+(1) ~ _) - 1 : soundfile(\"s[url:{{'{path}'}}]\", {channels});"
    )
    dsp = make(code)
    out = np.zeros((channels + 2, frames), dtype=np.float32)
    dsp.compute(np.zeros((0, frames), dtype=np.float32), out)
    assert out[1, 0] == 48000
    return np.vstack([out[:1], out[2:]])


def test_record_is_sample_exact(tmp_path: Path) -> None:
    # Runs the callback by hand on a stopped device, so the content is known. The second
    # half is longer than one ring buffer, and the writer thread must keep up.
    audio = AudioDevice(make("process = _, _;"), backend="Null")
    inp = np.random.default_rng(0).standard_normal((150_000, 2)).astype(np.float32)
    out = np.zeros_like(inp)
    audio._process(inp[:100], out[:100])  # before recording
    audio.record(tmp_path / "r.wav")
    with pytest.raises(RuntimeError, match="already recording"):
        audio.record(tmp_path / "other.wav")
    for start in range(100, len(inp), 5000):
        audio._process(inp[start : start + 5000], out[start : start + 5000])
        time.sleep(0.01)
    audio.stop_recording()
    audio.stop_recording()  # no effect
    audio._process(inp[:100], out[:100])  # after recording
    frames = len(inp) - 100
    got = read_wav(tmp_path / "r.wav", 2, frames)
    assert got[0, 0] == frames
    np.testing.assert_array_equal(got[1:].T, inp[100:])


def test_stop_finishes_recording(tmp_path: Path) -> None:
    path = tmp_path / "r.wav"
    with AudioDevice(make("process = 0.25;"), backend="Null") as audio:
        audio.record(str(path))
        time.sleep(0.2)
    got = read_wav(path, 1, 100)
    assert got[0, 0] > 1000
    assert (got[1] == 0.25).all()


def test_record_overrun_raises(tmp_path: Path) -> None:
    audio = AudioDevice(make("process = _;"), backend="Null")
    audio.record(tmp_path / "r.wav")
    big = np.zeros((1_000_000, 1), dtype=np.float32)
    audio._process(big, big.copy())  # 20 s at once; the buffer holds 2 s
    with pytest.raises(RuntimeError, match="incomplete"):
        audio.stop_recording()


def test_record_bad_path(tmp_path: Path) -> None:
    audio = AudioDevice(make(COUNTER), backend="Null")
    with pytest.raises(RuntimeError, match="cannot write"):
        audio.record(tmp_path / "missing" / "r.wav")


# -- interpreter exit --------------------------------------------------------


@pytest.mark.parametrize("keep", ["factory", "dsp", "audio"])
def test_clean_exit_with_live_objects(keep: str) -> None:
    # A daemon thread keeps the object alive, so Python never destroys it.
    code = f"""
import threading, time
from nanofaust import AudioDevice, Factory
factory = Factory.from_string("process = 0.5;")
dsp = factory.create_dsp(nvoices=2)
dsp.init(48000)
audio = AudioDevice(dsp, block_size=64, backend="Null")
audio.start()
if {keep!r} != "audio":
    audio.stop()
    del audio
def hold(obj):
    while True:
        time.sleep(1)
threading.Thread(target=hold, args=({keep},), daemon=True).start()
"""
    proc = subprocess.run(
        [sys.executable, "-c", code], check=False, capture_output=True, text=True
    )
    assert proc.returncode == 0, proc.stderr
