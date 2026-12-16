"""Tests for the nanofaust LLVM backend wrapper."""

import array
import json
from pathlib import Path

import numpy as np
import pytest

import nanofaust
from nanofaust import Factory

GAIN = """
declare name "gain";
process = *(hslider("gain", 0.5, 0, 1, 0.01));
"""

OSC = 'import("stdfaust.lib"); process = os.osc(440);'


def zeros(rows: int, frames: int) -> np.ndarray:
    return np.zeros((rows, frames), dtype=np.float32)


@pytest.fixture
def gain() -> Factory:
    return Factory.from_string(GAIN, "gain")


def test_version_and_target() -> None:
    assert nanofaust.version().startswith("2.")
    assert nanofaust.machine_target()


def test_bundled_libraries() -> None:
    assert (nanofaust.LIBRARY_DIR / "stdfaust.lib").is_file()


def test_factory_metadata(gain: Factory) -> None:
    assert gain.name == "gain"
    assert len(gain.sha_key) == 40
    assert "-single" in gain.compile_options.split()
    assert json.loads(gain.json)["name"] == "gain"


def test_compute_gain(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    assert (dsp.num_inputs, dsp.num_outputs, dsp.sample_rate) == (1, 1, 48000)
    inp = np.ones((1, 64), dtype=np.float32)
    out = zeros(1, 64)
    dsp.compute(inp, out)
    np.testing.assert_allclose(out, 0.5)


def test_params(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    (path,) = dsp.params
    assert dsp.get_param(path) == pytest.approx(0.5)
    dsp.set_param("gain", 0.25)
    assert dsp.params[path] == pytest.approx(0.25)
    out = zeros(1, 8)
    dsp.compute(np.ones((1, 8), dtype=np.float32), out)
    np.testing.assert_allclose(out, 0.25)
    dsp.instance_reset_user_interface()
    assert dsp.get_param("gain") == pytest.approx(0.5)
    with pytest.raises(KeyError):
        dsp.get_param("nope")
    with pytest.raises(KeyError):
        dsp.set_param("nope", 1.0)


def test_stdlib_import() -> None:
    dsp = Factory.from_string(OSC).create_dsp()
    dsp.init(48000)
    out = zeros(1, 480)
    dsp.compute(zeros(0, 480), out)
    lib_dir = str(nanofaust.LIBRARY_DIR)
    f = Factory.from_string(OSC)
    assert all(p.startswith(lib_dir) for p in f.library_list), f.library_list
    t = np.arange(480) / 48000
    np.testing.assert_allclose(out[0], np.sin(2 * np.pi * 440 * t), atol=1e-3)


def test_compute_validates_shapes(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    with pytest.raises(ValueError, match="channels"):
        dsp.compute(zeros(2, 8), zeros(1, 8))
    with pytest.raises(ValueError, match="frames"):
        dsp.compute(zeros(1, 4), zeros(1, 8))
    with pytest.raises(TypeError):
        dsp.compute(np.zeros((1, 8)), np.zeros((1, 8)))  # float64
    with pytest.raises(TypeError):
        dsp.compute(zeros(1, 16)[:, ::2], zeros(1, 8))  # not contiguous
    with pytest.raises(TypeError):
        dsp.compute(zeros(1, 8), np.zeros((1, 8)))  # float64 output is not converted


# -- buffer protocol, stdlib only -------------------------------------------


def floats(values: list[float]) -> "array.array[float]":
    return array.array("f", values)


def block(rows: int, frames: int, value: float = 0.0) -> "memoryview[float]":
    """Writable (rows, frames) float32 memoryview."""
    return (
        memoryview(floats([value] * rows * frames)).cast("B").cast("f", (rows, frames))
    )


def test_compute_2d_memoryview(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    out = block(1, 8)
    dsp.compute(block(1, 8, 1.0), out)
    assert out.tolist() == [[0.5] * 8]  # type: ignore[comparison-overlap]  # typeshed: list[int]


def test_compute_planar_buffers(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    out = floats([0.0] * 8)
    dsp.compute([floats([2.0] * 8)], [memoryview(out)])
    assert out.tolist() == [1.0] * 8


def test_compute_mixed_forms(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    out = floats([0.0] * 4)
    dsp.compute(block(1, 4, 1.0), (out,))
    assert out.tolist() == [0.5] * 4


def test_compute_planar_slices_of_one_buffer() -> None:
    # Channels need not be adjacent: slices of a shared buffer work.
    dsp = Factory.from_string("process = _, _ : *(2), *(3);").create_dsp()
    dsp.init(48000)
    buf = memoryview(floats([1.0] * 8 + [0.0] * 8))
    dsp.compute([buf[0:4], buf[4:8]], [buf[8:12], buf[12:16]])
    assert buf[8:].tolist() == [2.0] * 4 + [3.0] * 4


def test_compute_no_inputs() -> None:
    dsp = Factory.from_string("process = 1;").create_dsp()
    dsp.init(48000)
    out = floats([0.0] * 4)
    dsp.compute([], [out])
    assert out.tolist() == [1.0] * 4


def test_compute_readonly_input(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    readonly = memoryview(floats([1.0] * 4).tobytes()).cast("f")
    out = floats([0.0] * 4)
    dsp.compute([readonly], [out])
    assert out.tolist() == [0.5] * 4


def test_compute_rejects_bad_buffers(gain: Factory) -> None:
    dsp = gain.create_dsp()
    dsp.init(48000)
    ones = floats([1.0] * 4)
    readonly_2d = memoryview(bytes(16)).cast("f", (1, 4))
    with pytest.raises(TypeError, match="writable"):
        dsp.compute([ones], readonly_2d)
    with pytest.raises(TypeError, match="writable"):
        dsp.compute([ones], [memoryview(bytes(16)).cast("f")])
    with pytest.raises(TypeError):
        dsp.compute([ones], [array.array("d", [0.0] * 4)])  # float64
    with pytest.raises(TypeError):
        dsp.compute([ones], floats([0.0] * 4))  # bare 1-D buffer: wrap it in a list
    with pytest.raises(TypeError):
        dsp.compute([ones], [memoryview(floats([0.0] * 8))[::2]])  # strided
    with pytest.raises(TypeError):
        dsp.compute([ones], [1.0])
    with pytest.raises(ValueError, match="channels"):
        dsp.compute([ones, ones], [floats([0.0] * 4)])
    with pytest.raises(ValueError, match="frames"):
        dsp.compute([ones], [floats([0.0] * 5)])


def test_compute_planar_lengths_must_match() -> None:
    dsp = Factory.from_string("process = _, _;").create_dsp()
    dsp.init(48000)
    with pytest.raises(ValueError, match="length"):
        dsp.compute([floats([0.0] * 4), floats([0.0] * 5)], block(2, 4))


def test_compile_error() -> None:
    with pytest.raises(RuntimeError, match="undefined symbol"):
        Factory.from_string("process = foo;")


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(RuntimeError):
        Factory.from_file(str(tmp_path / "missing.dsp"))


def test_double_precision_rejected() -> None:
    with pytest.raises(ValueError, match="single precision"):
        Factory.from_string("process = _;", "dbl", ["-double"])


def test_from_file(tmp_path: Path) -> None:
    src = tmp_path / "gain.dsp"
    src.write_text(GAIN)
    assert Factory.from_file(str(src)).create_dsp().num_inputs == 1


@pytest.mark.parametrize("fmt", ["bitcode", "ir", "machine"])
def test_round_trip(gain: Factory, fmt: str) -> None:
    data = getattr(gain, f"to_{fmt}")()
    assert data
    dsp = getattr(Factory, f"from_{fmt}")(data).create_dsp()
    dsp.init(48000)
    out = zeros(1, 16)
    dsp.compute(np.ones((1, 16), dtype=np.float32), out)
    np.testing.assert_allclose(out, 0.5)


BITCODE_MAGICS = (b"BC\xc0\xde", b"\xde\xc0\x17\x0b")  # raw, wrapper
OBJECT_MAGICS = (b"\xcf\xfa\xed\xfe", b"\x7fELF")  # Mach-O 64, ELF


def test_binary_formats_are_raw_bytes(gain: Factory) -> None:
    bitcode, machine = gain.to_bitcode(), gain.to_machine()
    assert isinstance(bitcode, bytes) and bitcode.startswith(BITCODE_MAGICS)
    assert isinstance(machine, bytes) and machine.startswith(OBJECT_MAGICS)
    assert isinstance(gain.to_ir(), str)


@pytest.mark.parametrize("wrap", [bytearray, memoryview])
def test_binary_formats_accept_bytes_like(gain: Factory, wrap: type) -> None:
    for fmt in ("bitcode", "machine"):
        data = wrap(getattr(gain, f"to_{fmt}")())
        assert getattr(Factory, f"from_{fmt}")(data).create_dsp().num_inputs == 1


@pytest.mark.parametrize("fmt", ["bitcode", "machine"])
def test_binary_formats_reject_str(gain: Factory, fmt: str) -> None:
    with pytest.raises(TypeError):
        getattr(Factory, f"from_{fmt}")("not bytes")


def test_invalid_bitcode() -> None:
    with pytest.raises(RuntimeError):
        Factory.from_bitcode(b"garbage")


def test_machine_code_header_check(gain: Factory) -> None:
    # LLVM aborts the process on unparseable objects, so these must fail before it.
    for data in (b"", b"garbage", gain.to_bitcode()):
        with pytest.raises(ValueError, match="not an object file"):
            Factory.from_machine(data)


def test_write_object_file(gain: Factory, tmp_path: Path) -> None:
    obj = tmp_path / "gain.o"
    gain.write_object_file(str(obj))
    assert obj.stat().st_size > 0


def test_dsp_outlives_factory_reference() -> None:
    dsp = Factory.from_string(GAIN, "gain").create_dsp()  # factory dropped here
    dsp.init(48000)
    out = zeros(1, 8)
    dsp.compute(np.ones((1, 8), dtype=np.float32), out)
    np.testing.assert_allclose(out, 0.5)
