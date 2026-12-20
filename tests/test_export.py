"""Tests for source expansion and the other Faust backends."""

from pathlib import Path

import pytest

from nanofaust import Factory, expand, generate, write_svg

OSC = 'import("stdfaust.lib"); process = os.osc(440);'


def test_expand_inlines_imports() -> None:
    out = expand(OSC)
    assert "import(" not in out and "process" in out
    assert Factory.from_string(out).create_dsp().num_outputs == 1


@pytest.mark.parametrize(
    ("lang", "start", "end"),
    [
        ("cpp", "class osc", "#endif"),
        ("c", "computeosc", "#endif"),
        ("rust", "impl osc", "}"),
    ],
)
def test_generate(
    lang: str, start: str, end: str, capfd: pytest.CaptureFixture[str]
) -> None:
    out = generate(OSC, lang, args=["-cn", "osc"])
    assert start in out and out.rstrip().endswith(end)
    assert capfd.readouterr().out == ""  # libfaust prints to stdout by default


def test_generate_errors() -> None:
    with pytest.raises(RuntimeError, match="undefined symbol"):
        generate("process = foo;")
    with pytest.raises(RuntimeError, match="cannot find backend"):
        generate(OSC, "nope")
    for lang in ("wasm", "wast"):  # libfaust truncates them
        with pytest.raises(ValueError, match="not supported"):
            generate(OSC, lang)
    with pytest.raises(RuntimeError, match="undefined symbol"):
        expand("process = foo;")


def test_write_svg(tmp_path: Path) -> None:
    for _ in range(2):  # the second call replaces the first
        svg = write_svg(OSC, tmp_path, "osc")
    assert svg == tmp_path / "osc-svg" / "process.svg"
    assert "<svg" in svg.read_text()
    assert [p.name for p in tmp_path.iterdir()] == ["osc-svg"]


# -- compile flags -----------------------------------------------------------


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["-sch"], "not supported"),
        (["-fm", "def"], "not supported"),
        (["-lang", "cpp"], "must be llvm"),
        (["-bogus", "-vec"], "unknown compile flags: -bogus$"),
        (["-vec", "-cn"], "-cn needs a value"),
        (["-ct"], "-ct needs a value"),
    ],
)
def test_bad_flags_raise(args: list[str], message: str, tmp_path: Path) -> None:
    src = tmp_path / "osc.dsp"
    src.write_text(OSC)
    for _ in range(2):  # libfaust caches factories; the error must not depend on it
        with pytest.raises(ValueError, match=message):
            Factory.from_string(OSC, "osc", args)
        with pytest.raises(ValueError, match=message):
            Factory.from_file(str(src), args)


def test_bad_flags_raise_in_exports(tmp_path: Path) -> None:
    for args in (["-bogus"], ["-nope", "-vec"]):
        with pytest.raises(ValueError, match="unknown compile flags"):
            expand(OSC, args=args)
        with pytest.raises(ValueError, match="unknown compile flags"):
            generate(OSC, args=args)
        with pytest.raises(ValueError, match="unknown compile flags"):
            write_svg(OSC, tmp_path, args=args)


def test_good_flags_still_work() -> None:
    f = Factory.from_string(
        OSC, "osc", ["-vec", "-vs", "16", "-cn", "Foo", "-lang", "llvm"]
    )
    assert "-vs 16" in f.compile_options and "-cn Foo" in f.compile_options
    # A cache hit, while f holds the factory, reports no flag warnings to check.
    g = Factory.from_string(
        OSC, "osc", ["-vec", "-vs", "16", "-cn", "Foo", "-lang", "llvm"]
    )
    assert g.sha_key == f.sha_key
    assert "end-of-args" not in f.compile_options + f.json + expand(OSC, args=["-vec"])
