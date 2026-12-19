"""Tests for the command-line interface (python -m nanofaust)."""

import subprocess
import sys
import wave
from importlib.metadata import entry_points
from pathlib import Path

import pytest

from nanofaust import Factory
from nanofaust._core import _read_audio
from nanofaust.cli import main

TONE = 'import("stdfaust.lib"); freq = hslider("freq", 440, 50, 2000, 1); process = os.osc(freq) * 0.5 <: _, _;'
GAIN = 'process = *(hslider("gain", 1, 0, 2, 0.01));'


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    status = main(list(argv))
    out, err = capsys.readouterr()
    return status, out, err


def read_wav(path: Path) -> tuple[int, int, int, bytes]:
    with wave.open(str(path)) as r:
        return (
            r.getnchannels(),
            r.getframerate(),
            r.getnframes(),
            r.readframes(r.getnframes()),
        )


def write_wav(path: Path, frames: bytes, rate: int = 22050) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def test_script_entry_point() -> None:
    (script,) = entry_points(group="console_scripts", name="nanofaust")
    assert script.value == "nanofaust.__main__:main" and script.load() is main


def test_module_entry_point() -> None:
    result = subprocess.run(
        [sys.executable, "-m", "nanofaust", "version"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.startswith("nanofaust ") and "libfaust" in result.stdout


def test_info(capsys: pytest.CaptureFixture[str]) -> None:
    status, out, _ = run(capsys, "info", "-c", TONE)
    assert status == 0
    assert "outputs: 2" in out and "hslider    /nanofaust/freq 440 [50, 2000]" in out
    status, out, _ = run(capsys, "info", "--json", "-c", TONE)
    assert status == 0 and '"outputs": 2' in out


def test_file_imports_from_its_directory(capsys: pytest.CaptureFixture[str]) -> None:
    dsp = Path(__file__).parent.parent / "examples" / "dsp" / "tremolo.dsp"
    status, out, _ = run(capsys, "info", str(dsp))
    assert status == 0 and "name:    tremolo" in out
    status, out, _ = run(capsys, "expand", str(dsp))
    assert status == 0 and "import(" not in out


def test_compile_round_trip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    for suffix in (".bc", ".ll", ".mc"):
        out = tmp_path / f"tone{suffix}"
        assert run(capsys, "compile", "-c", TONE, "-o", str(out))[0] == 0
        wav = tmp_path / f"tone{suffix}.wav"
        assert run(capsys, "render", str(out), "-d", "0.1", "-o", str(wav))[0] == 0
        assert read_wav(wav)[:3] == (2, 48000, 4800)
    linkable = tmp_path / "tone.o"
    assert run(capsys, "compile", "-c", TONE, "-o", str(linkable))[0] == 0
    assert linkable.read_bytes() != (tmp_path / "tone.mc").read_bytes()
    status, _, err = run(capsys, "render", str(linkable), "-o", str(tmp_path / "x.wav"))
    assert status == 1 and "cannot be loaded" in err
    status, _, err = run(capsys, "compile", "-c", TONE, "-o", str(tmp_path / "x.txt"))
    assert status == 1 and "suffix must be" in err


def test_generate_and_svg(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    status, out, _ = run(capsys, "generate", "-l", "c", "-c", TONE)
    assert status == 0 and "computemydsp" in out
    status, out, _ = run(capsys, "svg", "-c", TONE, "-d", str(tmp_path))
    assert (
        status == 0 and Path(out.strip()) == tmp_path / "nanofaust-svg" / "process.svg"
    )
    status, _, err = run(capsys, "generate", str(tmp_path / "x.bc"))
    assert status == 1 and "needs Faust source" in err


def test_render_sets_controls(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wav = tmp_path / "dc.wav"
    status, _, err = run(capsys, "render", "-c", "process = hslider(\"v\", 0, 0, 1, 0.01);",
                         "-s", "v=0.5", "-r", "8000", "-o", str(wav))  # fmt: skip
    assert status == 0 and "1 ch, 8000 Hz, 8000 frames" in err
    channels, rate, frames, data = read_wav(wav)
    assert (channels, rate, frames) == (1, 8000, 8000)
    assert data[-2:] == (16383).to_bytes(2, "little", signed=True)


def test_render_input_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src, dst = tmp_path / "in.wav", tmp_path / "out.wav"
    write_wav(src, (8192).to_bytes(2, "little", signed=True) * 100)
    assert (
        run(
            capsys, "render", "-c", GAIN, "-s", "gain=2", "-i", str(src), "-o", str(dst)
        )[0]
        == 0
    )
    channels, rate, frames, data = read_wav(dst)
    assert (channels, rate, frames) == (1, 22050, 100)  # the input's rate and length
    assert data[:2] == (16383).to_bytes(2, "little", signed=True)
    # A longer duration pads the input with silence.
    assert (
        run(capsys, "render", "-c", GAIN, "-i", str(src), "-d", "0.01", "-o", str(dst))[
            0
        ]
        == 0
    )
    assert read_wav(dst)[2] == 220


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (["-c", "process = _, _;"], "has 1 channels; the program takes 2"),
        (["-c", GAIN, "-r", "22050000"], "factor of at most 256"),
        (["-c", GAIN, "-s", "gain"], "expected NAME=VALUE"),
        (["-c", GAIN, "-s", "gain=loud"], "is not a number"),
        (["-c", GAIN, "-s", "nope=1"], "nope"),
        (["-c", "process = foo;"], "undefined symbol"),
    ],
)
def test_render_errors(
    argv: list[str], message: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src = tmp_path / "in.wav"
    write_wav(src, bytes(20))
    status, _, err = run(
        capsys, "render", *argv, "-i", str(src), "-o", str(tmp_path / "o.wav")
    )
    assert status == 1 and err.startswith("nanofaust: error:") and message in err
    assert err.count("\n") == 1


def test_play_null_backend(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    take = tmp_path / "take.wav"
    status, _, err = run(capsys, "play", "-c", TONE, "--backend", "Null", "-d", "0.1",
                         "--record", str(take))  # fmt: skip
    assert status == 0 and "playing on" in err
    assert take.stat().st_size > 44


@pytest.mark.parametrize("rate", [[], ["-r", "22050"]])
def test_play_rate_and_set(
    rate: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Without -r, opening the device calls init at the native rate, which resets controls:
    # --set must still apply.
    take = tmp_path / "take.wav"
    code = 'process = hslider("v", 0, 0, 1, 0.01);'
    status, _, err = run(capsys, "play", "-c", code, "--backend", "Null", "-d", "0.1",
                         "-s", "v=0.5", "--record", str(take), *rate)  # fmt: skip
    (samples,), recorded_rate = _read_audio(str(take))
    assert status == 0 and f"at {recorded_rate} Hz" in err
    assert recorded_rate == 22050 if rate else recorded_rate > 0
    assert len(samples) > 0 and set(samples) == {0.5}


def test_play_effect_and_voices(capsys: pytest.CaptureFixture[str]) -> None:
    source = (
        'import("stdfaust.lib"); process = os.osc(hslider("freq", 440, 50, 2000, 1))'
        ' * hslider("gain", 0.5, 0, 1, 0.01) * button("gate"); effect = _ * 0.5;'
    )
    assert (
        Factory.from_string(source, args=["-pn", "effect"]).create_dsp().num_inputs == 1
    )
    status, _, _ = run(capsys, "play", "-c", source, "--backend", "Null", "-d", "0.05",
                       "--nvoices", "4", "--effect")  # fmt: skip
    assert status == 0


def test_usage_errors(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as e:
        main(["info"])  # neither FILE nor --code
    assert e.value.code == 2
    with pytest.raises(SystemExit):
        main(["info", "a.dsp", "-c", "process = 0;"])
    capsys.readouterr()


def test_effect_needs_source(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    bc = tmp_path / "v.bc"
    assert (
        run(capsys, "compile", "-c", "process = _; effect = _;", "-o", str(bc))[0] == 0
    )
    status, _, err = run(
        capsys, "play", str(bc), "--backend", "Null", "-d", "0", "--effect"
    )
    assert status == 1 and "--effect needs Faust source" in err


def test_render_resamples_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    src, dst = tmp_path / "in.wav", tmp_path / "out.wav"
    write_wav(
        src, (8192).to_bytes(2, "little", signed=True) * 2205
    )  # 0.1 s at 22050 Hz
    assert (
        run(
            capsys, "render", "-c", GAIN, "-i", str(src), "-r", "48000", "-o", str(dst)
        )[0]
        == 0
    )
    channels, rate, frames, data = read_wav(dst)
    assert (channels, rate, frames) == (1, 48000, 4800)
    middle = int.from_bytes(data[4800:4802], "little", signed=True)  # frame 2400
    assert abs(middle - 8191) < 40


@pytest.mark.parametrize(
    ("fmt", "tolerance"), [("s16", 1e-4), ("s24", 1e-6), ("f32", 1e-7)]
)
def test_render_formats(
    fmt: str, tolerance: float, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    wav = tmp_path / "out.wav"
    code = "process = 0.123456, 1.5;"  # the second channel is out of range
    assert (
        run(capsys, "render", "-c", code, "-d", "0.01", "-f", fmt, "-o", str(wav))[0]
        == 0
    )
    (a, b), rate = _read_audio(str(wav))
    assert rate == 48000 and len(a) == 480
    assert abs(a[0] - 0.123456) <= tolerance
    assert b[0] == pytest.approx(
        1.5 if fmt == "f32" else 1.0, abs=1e-4
    )  # integers clip


def test_render_flac_input(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    flac = Path(__file__).parent / "data" / "s.flac"  # 4 frames, stereo, 44100 Hz
    wav = tmp_path / "out.wav"
    assert (
        run(capsys, "render", "-c", "process = _, _;", "-i", str(flac), "-o", str(wav))[
            0
        ]
        == 0
    )
    assert read_wav(wav)[:3] == (2, 44100, 4)
