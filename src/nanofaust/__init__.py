"""
nanofaust - A Python extension module built with nanobind.

Example usage:
    >>> import nanofaust
    >>> nanofaust.add(1, 2)
    3
    >>> nanofaust.greet("World")
    'Hello, World!'
"""

from nanofaust._core import add, greet

__all__ = ["add", "greet"]
__version__ = "0.1.0"
