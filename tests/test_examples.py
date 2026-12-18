"""Run each example script, so the examples stay working."""

import re
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

from nanofaust import Factory

EXAMPLES = Path(__file__).parent.parent / "examples"


def run(script: Path, *args: str) -> str:
    proc = subprocess.run(
        [sys.executable, str(script), *args],
        check=False,  # asserted below, to show stderr on failure
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


@pytest.mark.parametrize(
    "name",
    [
        "01_render_wav",
        "02_buffers",
        "03_inspect",
        "04_machine_code_cache",
        "06_threads",
    ],
)
def test_example_runs(name: str, tmp_path: Path) -> None:
    run(EXAMPLES / f"{name}.py", str(tmp_path))


def test_render_wav_output(tmp_path: Path) -> None:
    run(EXAMPLES / "01_render_wav.py", str(tmp_path))
    assert (tmp_path / "sweep.wav").stat().st_size == 44 + 48000 * 2 * 2


def test_machine_code_cache_identical(tmp_path: Path) -> None:
    assert "identical output: True" in run(
        EXAMPLES / "04_machine_code_cache.py", str(tmp_path)
    )


def test_play_example() -> None:
    assert "skipped periods: 0" in run(EXAMPLES / "08_play.py", "--null")


def test_effect_example() -> None:
    out = run(EXAMPLES / "13_effect.py", "--null")
    assert out.count("skipped periods: 0") == 5


def test_process_file_example(tmp_path: Path) -> None:
    out = run(EXAMPLES / "14_process_file.py", str(tmp_path))
    assert "2 ch, 44100 Hz" in out
    # 2.3 s of input plus a 1.5 s tail, 16-bit stereo.
    assert (
        tmp_path / "tr-amazing-short-processed.wav"
    ).stat().st_size > 3.7 * 44100 * 4


def test_live_input_example() -> None:
    out = run(EXAMPLES / "15_live_input.py", "--null", "--seconds", "1")
    assert "NULL Capture Device -> NULL Playback Device" in out
    assert "input  -60.0 dB" in out  # the Null input is silence
    assert "skipped periods: 0" in out


def test_errors_example() -> None:
    out = run(EXAMPLES / "16_errors.py")
    assert (
        "undefined: RuntimeError: undefined:1 : ERROR : undefined symbol : foo" in out
    )
    assert "flags: ValueError: unknown compile flags: -bogus" in out
    assert "args=[]: 0 warning(s)" in out
    assert "args=['-wall']: 1 warning(s)" in out


def test_from_file_example(tmp_path: Path) -> None:
    # Run from elsewhere: the local library must resolve next to the .dsp file.
    proc = subprocess.run(
        [sys.executable, str(EXAMPLES / "17_from_file.py")],
        cwd=tmp_path,
        check=False,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert proc.returncode == 0, proc.stderr
    assert "local library:" in proc.stdout
    assert str(EXAMPLES / "dsp" / "tremolo.lib") in proc.stdout


def test_soundfile_example(tmp_path: Path) -> None:
    assert "speed 1.0: about 440 Hz" in run(EXAMPLES / "09_soundfile.py", str(tmp_path))


def test_synth_example(tmp_path: Path) -> None:
    assert "of 8 voices" in run(EXAMPLES / "10_synth.py", str(tmp_path))
    assert (tmp_path / "synth.wav").stat().st_size > 48000 * 8


def test_export_example(tmp_path: Path) -> None:
    run(EXAMPLES / "11_export.py", str(tmp_path))
    assert "class Tone" in (tmp_path / "tone.h").read_text()
    assert (tmp_path / "tone-svg" / "process.svg").is_file()


def test_midi_output_example() -> None:
    assert "keyon 57 1, keyon 60 1" in run(EXAMPLES / "12_midi_output.py")


def test_embedded_example() -> None:
    out = run(EXAMPLES / "07_embedded.py")
    assert "generic: init(44100) -> ma.SR = 44100" in out
    assert "embedded: init(44100) -> ma.SR = 48000" in out


@pytest.mark.skipif(shutil.which("cc") is None, reason="needs a C compiler")
def test_linked_object_matches_python(tmp_path: Path) -> None:
    # The C host sets rate=1000, depth=1 and feeds ones; nanofaust must agree.
    out = run(EXAMPLES / "05_link_object" / "build.py", str(tmp_path))
    c_values = {
        int(i): float(v) for i, v in re.findall(r"out\[\s*(\d+)\] = ([-\d.]+)", out)
    }
    assert len(c_values) == 8

    source = (EXAMPLES / "05_link_object" / "build.py").read_text()
    faust = source.split('SOURCE = """')[1].split('"""')[0]
    dsp = Factory.from_string(faust, "tremolo_py").create_dsp()
    dsp.init(48000)
    dsp.set_param("rate", 1000.0)
    dsp.set_param("depth", 1.0)
    py = np.zeros((1, 48), dtype=np.float32)
    dsp.compute(np.ones((1, 48), dtype=np.float32), py)
    for i, v in c_values.items():
        assert py[0, i] == pytest.approx(v, abs=1e-4)
