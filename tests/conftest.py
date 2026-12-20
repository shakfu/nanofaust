"""Shared fixtures: virtual MIDI ports, for tests that run without hardware."""

import os
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from typing import TypeVar

import pytest

from nanofaust import midi_inputs, midi_outputs
from nanofaust._core import _MidiDestination, _MidiSource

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
