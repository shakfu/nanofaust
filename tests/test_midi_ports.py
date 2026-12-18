"""Tests for MIDI ports. They play through virtual ports, without hardware."""

import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from itertools import pairwise
from typing import Any, TypeVar

import numpy as np
import pytest

from nanofaust import (
    AudioDevice,
    Dsp,
    Factory,
    MidiInput,
    MidiOutput,
    midi_inputs,
    midi_outputs,
)
from nanofaust._core import _MidiDestination, _MidiSource

VOICE = 'process = hslider("freq", 0, 0, 20000, 0.001) * button("gate");'
A4_ON, A4_OFF = bytes([0x90, 69, 127]), bytes([0x80, 69, 0])
# Other MIDI programs, or a parallel test run, may be active.
NAME = f"nanofaust test {os.getpid()}"


T = TypeVar("T")


def open_port(make_port: Callable[[str], T], name: str) -> T:
    try:
        opened = make_port(name)
        found = find(name)
    except RuntimeError:
        found = None
    if not found:
        if sys.platform == "darwin":
            pytest.fail("cannot create a virtual MIDI port")
        pytest.skip("no ALSA sequencer")  # usual in containers
    return opened


def find(name: str) -> str | None:
    # ALSA names also contain the client's name.
    return next((n for n in midi_inputs() + midi_outputs() if name in n), None)


@pytest.fixture(scope="session")
def midi_service() -> Iterator[None]:
    """Hold a port open in another process for the whole run.

    macOS starts its MIDI service with the first client and stops it after the last. A
    process that connects while it stops can never use MIDI, and that must not be this one.
    """
    code = """
from nanofaust._core import _MidiSource
port = _MidiSource("nanofaust service")
print("ready", flush=True)
input()
"""
    service = None
    for _ in range(10 if sys.platform == "darwin" else 1):
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        assert proc.stdout
        if proc.stdout.readline():
            service = proc
            break
        proc.communicate()
        time.sleep(0.5)
    yield
    # Without ALSA the child exits at once; it has nothing left to stop.
    if service:
        service.communicate(b"\n")


@pytest.fixture
def source(midi_service: None) -> Iterator[_MidiSource]:
    yield open_port(_MidiSource, NAME)


@pytest.fixture
def destination(midi_service: None) -> Iterator[_MidiDestination]:
    yield open_port(_MidiDestination, NAME)


def port() -> str:
    name = find(NAME)
    assert name
    return name


def make(code: str = VOICE, nvoices: int = 4) -> Dsp:
    dsp = Factory.from_string(code).create_dsp(nvoices=nvoices)
    dsp.init(48000)
    return dsp


def last(dsp: Dsp) -> float:
    out = np.zeros((dsp.num_outputs, 64), dtype=np.float32)
    dsp.compute(np.zeros((0, 64), dtype=np.float32), out)
    return float(out[0, -1])


def wait_for(dsp: Dsp, value: float, timeout: float = 5.0) -> None:
    deadline = time.monotonic() + timeout
    while (got := last(dsp)) != pytest.approx(value):
        assert time.monotonic() < deadline, f"{got}, expected {value}"
        time.sleep(0.001)


def test_notes_from_a_port(source: _MidiSource) -> None:
    dsp = make()
    with MidiInput(dsp, port=port()) as midi:
        assert midi.ports == [port()]
        source.send(A4_ON)
        wait_for(dsp, 440)
        source.send(A4_OFF)
        wait_for(dsp, 0)


def test_default_opens_every_port(source: _MidiSource) -> None:
    second = open_port(_MidiSource, NAME + " b")
    dsp = make()
    with MidiInput(dsp) as midi:
        assert len([p for p in midi.ports if NAME in p]) == 2
        source.send(A4_ON)
        second.send(bytes([0x90, 81, 127]))
        wait_for(dsp, 440 + 880)


def test_one_port_plays_several_dsps(source: _MidiSource) -> None:
    a, b = make(), make()
    with MidiInput(a, port=port()), MidiInput(b, port=port()):
        source.send(A4_ON)
        wait_for(a, 440)
        wait_for(b, 440)


def test_close(source: _MidiSource) -> None:
    dsp, still_open = make(), make()
    midi = MidiInput(dsp, port=port())
    with MidiInput(still_open, port=port()):
        midi.close()
        midi.close()  # no effect
        source.send(A4_ON)
        wait_for(still_open, 440)  # the message was delivered
    assert last(dsp) == 0.0


def test_clock_and_sysex(source: _MidiSource) -> None:
    dsp = make('process = checkbox("x [midi:clock]");', 0)
    with MidiInput(dsp, port=port()):
        source.send(bytes([0xF0, 1, 2, 3, 0xF7]))  # ignored
        source.send(bytes([0xF8]))
        wait_for(dsp, 1)


def test_unknown_port_lists_names(source: _MidiSource) -> None:
    with pytest.raises(ValueError, match=f"no MIDI input 'nope'.*{NAME}"):
        MidiInput(make(), port="nope")


def test_idle_dsp_keeps_a_bounded_queue(source: _MidiSource) -> None:
    # Nothing computes, so messages pile up. The queue is cut without leaving A4 playing,
    # although its note-off is among the messages dropped.
    dsp, probe = make(), make()
    with MidiInput(dsp, port=port()), MidiInput(probe, port=port()):
        source.send(A4_ON)
        wait_for(dsp, 440)
        source.send(A4_OFF)
        for i in range(5000):
            source.send(bytes([0xB0, 1, i % 128]))
            if i % 500 == 0:
                last(probe)
        source.send(bytes([0x90, 81, 127]))
        wait_for(probe, 880)  # everything was delivered
        wait_for(dsp, 880)


def test_open_and_close_while_messages_arrive(source: _MidiSource) -> None:
    dsp = make()
    stop = threading.Event()

    def play() -> None:
        while not stop.is_set():
            for _ in range(50):
                source.send(A4_ON)
            time.sleep(0.0005)

    def reopen() -> None:
        for i in range(50):
            midi = MidiInput(dsp, port=port())
            if i % 2:
                midi.close()

    player = threading.Thread(target=play)
    openers = [threading.Thread(target=reopen) for _ in range(4)]
    with AudioDevice(dsp, block_size=64, backend="Null") as audio:
        for t in [player, *openers]:
            t.start()
        for t in openers:
            t.join()
        stop.set()
        player.join()
        assert audio.skipped == 0


def test_clean_exit_with_open_ports(
    source: _MidiSource, destination: _MidiDestination
) -> None:
    # A daemon thread keeps the ports alive, so Python never closes them.
    code = f"""
import threading, time
from nanofaust import AudioDevice, Factory, MidiInput, MidiOutput
code = {VOICE!r}.replace(";", ': hbargraph("x [midi:ctrl 1]", 0, 127);')
dsp = Factory.from_string(code).create_dsp(nvoices=2)
dsp.init(48000)
audio = AudioDevice(dsp, block_size=64, backend="Null")
audio.start()
midi = MidiInput(dsp, port={port()!r}), MidiOutput(dsp, port={port()!r})
def hold(*objects):
    while True:
        time.sleep(1)
threading.Thread(target=hold, args=(dsp, audio, midi), daemon=True).start()
print("ready", flush=True)
time.sleep(0.2)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout and proc.stdout.readline() == "ready\n"
    while proc.poll() is None:
        source.send(A4_ON)
        time.sleep(0.0005)
    _, err = proc.communicate()
    assert proc.returncode == 0, err


# -- output ------------------------------------------------------------------


def sender(mapping: str, lo: float = 0, hi: float = 127) -> Dsp:
    """A DSP that sends its control x, through a bargraph with this mapping."""
    return make(
        f'process = hslider("x", 0, {lo}, {hi}, 0.001)'
        f' : hbargraph("level [midi:{mapping}]", {lo}, {hi});',
        0,
    )


def receive(destination: _MidiDestination, count: int) -> list[list[int]]:
    """Wait for count messages, then check that no more follow."""
    got: list[list[int]] = []
    deadline = time.monotonic() + 5
    while len(got) < count and time.monotonic() < deadline:
        got += [list(m) for m in destination.take()]
        time.sleep(0.001)
    time.sleep(0.02)
    return got + [list(m) for m in destination.take()]


@pytest.mark.parametrize(
    ("mapping", "hi", "value", "first", "then"),
    [
        ("ctrl 7 1", 2, 1.0, [[0xB0, 7, 0]], [[0xB0, 7, 64]]),
        ("ctrl 7 16", 1, 1.0, [[0xBF, 7, 0]], [[0xBF, 7, 127]]),
        ("pitchwheel 2", 1, 1.0, None, [[0xE1, 127, 127]]),
        ("chanpress 1", 1, 1.0, [[0xD0, 0]], [[0xD0, 127]]),
        ("pgm 3", 127, 5.0, [[0xC2, 0]], [[0xC2, 5]]),
        ("keypress 60 1", 1, 1.0, [[0xA0, 60, 0]], [[0xA0, 60, 127]]),
        ("keyon 60 1", 127, 100.0, [], [[0x90, 60, 100]]),
        ("keyoff 60 1", 127, 100.0, [], [[0x80, 60, 100]]),
        ("start", 1, 1.0, [], [[0xFA]]),
        ("stop", 1, 1.0, [], [[0xFC]]),
        ("clock", 1, 1.0, [], [[0xF8]]),
    ],
)
def test_output_messages(
    destination: _MidiDestination,
    mapping: str,
    hi: float,
    value: float,
    first: list[list[int]] | None,
    then: list[list[int]],
) -> None:
    dsp = sender(mapping, 0, hi)
    midi = MidiOutput(dsp, port=port())
    assert midi.port == port()
    last(dsp)
    got = receive(destination, 1 if first != [] else 0)
    assert got == first if first is not None else len(got) == 1
    dsp.set_param("x", value)
    last(dsp)
    last(dsp)  # unchanged, so not sent again
    assert receive(destination, len(then)) == then


def test_output_without_a_channel_uses_all(destination: _MidiDestination) -> None:
    dsp = sender("ctrl 7")
    with MidiOutput(dsp, port=port()):
        last(dsp)
        assert sorted(receive(destination, 16)) == [[0xB0 + c, 7, 0] for c in range(16)]


def test_output_skips_repeated_values(destination: _MidiDestination) -> None:
    dsp = sender("ctrl 7 1")
    with MidiOutput(dsp, port=port()):
        for x in (10.0, 10.1, 10.2, 11.0):
            dsp.set_param("x", x)
            last(dsp)
        assert receive(destination, 2) == [[0xB0, 7, 10], [0xB0, 7, 11]]


def test_new_output_gets_current_values(destination: _MidiDestination) -> None:
    dsp = sender("ctrl 7 1")
    dsp.set_param("x", 20)
    for _ in range(2):
        with MidiOutput(dsp, port=port()):
            last(dsp)
            assert receive(destination, 1) == [[0xB0, 7, 20]]


def test_controls_are_not_sent(destination: _MidiDestination) -> None:
    dsp = make(
        'process = hslider("x [midi:ctrl 1 1]", 0, 0, 127, 1)'
        ' : hbargraph("y [midi:ctrl 2 1]", 0, 127);',
        0,
    )
    with MidiOutput(dsp, port=port()):
        dsp.midi([0xB0, 1, 50])
        dsp.set_param("x", 60)
        last(dsp)
        assert receive(destination, 1) == [[0xB0, 2, 50]]


def test_close_releases_notes(destination: _MidiDestination) -> None:
    dsp = make(
        'n(k) = hslider("v%k", 0, 0, 127, 1) : hbargraph("n%k [midi:keyon %k 2]", 0, 127);'
        "process = n(60), n(64);",
        0,
    )
    midi = MidiOutput(dsp, port=port())
    for name, value in [("v60", 100), ("v64", 90), ("v60", 0)]:
        dsp.set_param(name, value)
        last(dsp)
    midi.close()
    midi.close()  # no effect
    assert receive(destination, 4) == [
        [0x91, 60, 100],
        [0x91, 64, 90],
        [0x91, 60, 0],
        [0x81, 64, 0],
    ]
    dsp.set_param("v60", 1)
    last(dsp)
    assert receive(destination, 0) == []


def test_output_from_voices_and_effect(destination: _MidiDestination) -> None:
    code = (
        'process = hslider("freq", 0, 0, 1000, 1) * button("gate")'
        ' : hbargraph("voice [midi:ctrl 1 1]", 0, 1270);'
        'effect = hbargraph("mix [midi:ctrl 2 1]", 0, 1270);'
    )
    effect = Factory.from_string(code, args=["-pn", "effect"])
    dsp = Factory.from_string(code).create_dsp(nvoices=3, effect=effect)
    dsp.init(48000)
    with MidiOutput(dsp, port=port()):
        dsp.midi(A4_ON)
        last(dsp)
        got = receive(destination, 2)
    assert sorted(got) == [[0xB0, 1, 44], [0xB0, 2, 44]]


def test_every_message_arrives_in_order(destination: _MidiDestination) -> None:
    dsp = make(
        'import("stdfaust.lib");'
        'process = ba.time / 64 % 128 : int : hbargraph("n [midi:ctrl 1 1]", 0, 127);',
        0,
    )
    got: list[int] = []
    audio = AudioDevice(dsp, block_size=64, backend="Null")
    with audio, MidiOutput(dsp, port=port()) as midi:
        while len(got) < 500:
            got += [m[2] for m in destination.take()]
            time.sleep(0.001)
        assert midi.dropped == 0
    # The device may ask for several blocks at once, which skips values.
    assert all(0 < (b - a) % 128 < 64 for a, b in pairwise(got))


def test_output_errors(destination: _MidiDestination) -> None:
    with pytest.raises(ValueError, match="no bargraph"):
        MidiOutput(make(), port=port())
    with pytest.raises(ValueError, match=f"no MIDI output 'nope'.*{NAME}"):
        MidiOutput(sender("ctrl 1"), port="nope")
    call: Any = MidiOutput
    with pytest.raises(TypeError):
        call(sender("ctrl 1"))  # the port is required
    last(sender("ctrl 200 17"))  # bad numbers are ignored


def test_open_and_close_outputs_while_playing(destination: _MidiDestination) -> None:
    dsp = sender("ctrl 1")

    def reopen() -> None:
        for i in range(50):
            midi = MidiOutput(dsp, port=port())
            dsp.set_param("x", i)
            if i % 2:
                midi.close()

    threads = [threading.Thread(target=reopen) for _ in range(4)]
    with AudioDevice(dsp, block_size=64, backend="Null") as audio:
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert audio.skipped == 0
