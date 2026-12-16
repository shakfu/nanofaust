"""Tests for nanofaust nanobind extension module."""

import nanofaust


def test_add() -> None:
    """Test add function."""
    assert nanofaust.add(1, 2) == 3
    assert nanofaust.add(-1, 1) == 0
    assert nanofaust.add(0, 0) == 0


def test_greet() -> None:
    """Test greet function."""
    assert nanofaust.greet("World") == "Hello, World!"
    assert nanofaust.greet("Python") == "Hello, Python!"
