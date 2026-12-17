"""Tests for voices, MIDI input, effects, and control descriptions."""

import threading
from typing import Any

import numpy as np
import pytest

from nanofaust import AudioDevice, Dsp, Factory

# Each voice outputs freq while its gate is on, so the sum shows which notes sound.
VOICE = """
freq = hslider("freq", 0, 0, 20000, 0.001);
gain = hslider("gain", 0, 0, 1, 0.001);
gate = button("gate");
scale = hslider("scale [midi:ctrl 7]", 1, 0, 2, 0.001);
process = freq * gate * scale + 0 * gain;
"""
A4, A5 = [0x90, 69, 127], [0x90, 81, 127]


def render(dsp: Dsp, frames: int = 64) -> np.ndarray:
    out = np.zeros((dsp.num_outputs, frames), dtype=np.float32)
    dsp.compute(np.zeros((dsp.num_inputs, frames), dtype=np.float32), out)
    return out


def last(dsp: Dsp) -> float:
    return float(render(dsp)[0, -1])


def synth(nvoices: int | None = 4, source: str = VOICE) -> Dsp:
    dsp = Factory.from_string(source, "voice").create_dsp(nvoices=nvoices)
    dsp.init(48000)
    return dsp


# -- voices ------------------------------------------------------------------


def test_notes_play_and_stop() -> None:
    dsp = synth()
    assert (dsp.num_voices, dsp.active_voices, last(dsp)) == (4, 0, 0.0)
    dsp.midi(A4)
    dsp.midi(A5)
    assert last(dsp) == pytest.approx(440 + 880)
    assert dsp.active_voices == 2
    dsp.midi([0x80, 69, 0])
    assert last(dsp) == pytest.approx(880)
    dsp.midi([0x90, 81, 0])  # velocity 0 means note off
    assert last(dsp) == 0.0
    assert dsp.active_voices == 0


def test_velocity_sets_gain() -> None:
    dsp = synth(source='process = hslider("gain", 0, 0, 1, 0.001) * button("gate");')
    dsp.midi([0x90, 60, 64])
    assert last(dsp) == pytest.approx(64 / 127)


def test_controls_reach_every_voice() -> None:
    dsp = synth()
    dsp.midi(A4)
    dsp.midi(A5)
    dsp.set_param("scale", 0.5)
    assert last(dsp) == pytest.approx(660)
    assert dsp.get_param("scale") == 0.5


def test_voice_stealing() -> None:
    dsp = synth(nvoices=1)
    dsp.midi(A4)
    last(dsp)
    dsp.midi(A5)
    last(dsp)  # crossfade
    assert last(dsp) == pytest.approx(880)
    assert dsp.active_voices == 1


def test_all_notes_off_is_per_channel() -> None:
    dsp = synth()
    dsp.midi(A4)
    dsp.midi([0x91, 81, 127])  # channel 2
    dsp.midi([0xB0, 123, 0])
    assert last(dsp) == pytest.approx(880)


def test_init_frees_voices() -> None:
    dsp = synth()
    dsp.midi(A4)
    last(dsp)
    dsp.init(44100)
    assert dsp.active_voices == 0
    assert last(dsp) == 0.0


def test_nvoices_from_program_options() -> None:
    source = 'declare options "[midi:on][nvoices:3]";' + VOICE
    assert synth(None, source).num_voices == 3
    assert synth(0, source).num_voices == 0
    assert synth(5, source).num_voices == 5
    assert synth(None).num_voices == 0
    with pytest.raises(ValueError, match="negative"):
        synth(-1)


def test_long_buffers_are_split() -> None:
    # Faust's voice mixer has a 4096-frame buffer and only asserts on longer calls.
    source = 'process = (+(1) ~ _) * button("gate");'
    dsp = synth(2, source)
    dsp.midi(A4)
    out = render(dsp, 10_001)
    np.testing.assert_array_equal(out[0], np.arange(1, 10_002))


def test_voices_share_soundfiles(tmp_path: Any) -> None:
    import wave

    with wave.open(str(tmp_path / "s.wav"), "wb") as w:
        w.setparams((1, 2, 48000, 0, "NONE", ""))
        w.writeframes((8192).to_bytes(2, "little") * 64)
    code = (
        'process = 0, 0 : soundfile("s[url:{\'s.wav\'}]", 1) : !, !, *(button("gate"));'
    )
    dsp = Factory.from_string(code).create_dsp([str(tmp_path)], nvoices=3)
    dsp.init(48000)
    dsp.midi(A4)
    dsp.midi(A5)
    assert last(dsp) == 0.5


# -- effect ------------------------------------------------------------------


def test_effect_runs_once_after_the_mix() -> None:
    source = VOICE + 'effect = +(hslider("offset", 1, 0, 9, 1));'
    voice = Factory.from_string(source, "voice")
    effect = Factory.from_string(source, "effect", ["-pn", "effect"])
    dsp = voice.create_dsp(nvoices=4, effect=effect)
    del voice, effect  # the instance keeps both alive
    dsp.init(48000)
    assert last(dsp) == 1.0
    dsp.midi(A4)
    dsp.midi(A5)
    dsp.set_param("offset", 2)
    assert last(dsp) == pytest.approx(1322)


def test_effect_channels_must_match() -> None:
    stereo = Factory.from_string("process = _, _;")
    with pytest.raises(ValueError, match="effect has 2 inputs, the DSP has 1"):
        Factory.from_string(VOICE).create_dsp(nvoices=2, effect=stereo)


# -- MIDI --------------------------------------------------------------------


@pytest.mark.parametrize("nvoices", [0, 2])
def test_midi_controls(nvoices: int) -> None:
    dsp = synth(nvoices)
    dsp.midi(bytes([0xB0, 7, 127]))
    last(dsp)
    assert dsp.get_param("scale") == 2.0
    dsp.midi(bytearray([0xB0, 8, 0]))  # not mapped
    last(dsp)
    assert dsp.get_param("scale") == 2.0


@pytest.mark.parametrize(
    ("mapping", "message", "expected"),
    [
        ("pitchwheel", [0xE0, 127, 127], 4.0),
        ("pitchwheel", [0xE0, 0, 0], 0.0),
        ("chanpress", [0xD0, 127], 4.0),
        ("pgm", [0xC0, 3], 3.0),
        ("keyon 60", [0x90, 60, 127], 4.0),
        ("keypress 60", [0xA0, 60, 127], 4.0),
        ("ctrl 1 2", [0xB1, 1, 127], 4.0),
        ("ctrl 1 2", [0xB0, 1, 127], 1.0),  # wrong channel
        ("start", [0xFA], 1.0),
    ],
)
def test_midi_mappings(mapping: str, message: list[int], expected: float) -> None:
    dsp = synth(0, f'process = hslider("x [midi:{mapping}]", 1, 0, 4, 0.001);')
    dsp.midi(message)
    assert last(dsp) == pytest.approx(expected, abs=1e-4)


def test_midi_clock_toggles() -> None:
    dsp = synth(0, 'process = checkbox("x [midi:clock]");')
    seen = []
    for _ in range(2000):  # more than Faust's own clock queue holds
        dsp.midi([0xF8])
        seen.append(last(dsp))
    assert seen == [1.0, 0.0] * 1000


def test_midi_timestamp_mode_still_applies_values() -> None:
    dsp = synth(
        0, 'process = hslider("x [midi:ctrl 1][midi:timestamp]", 0, 0, 1, 0.01);'
    )
    dsp.midi([0xB0, 1, 127])
    assert last(dsp) == 1.0


def test_midi_channel_option() -> None:
    dsp = synth(2, 'declare options "[midichannel:2]";' + VOICE)
    dsp.midi(A4)
    assert last(dsp) == 0.0
    dsp.midi([0x91, 69, 127])
    assert last(dsp) == pytest.approx(440)


def test_midi_rejects_bad_messages() -> None:
    dsp = synth()
    for bad in ([], [60, 100], [0x90, 60], [0x90, 60, 200], [0xC0, 1, 2], [0xF8, 0]):
        with pytest.raises(ValueError):
            dsp.midi(bad)
    wrong_types: list[Any] = ["abc", 5, [1.5]]
    for wrong in wrong_types:
        with pytest.raises(TypeError):
            dsp.midi(wrong)
    dsp.midi([0xFE])  # active sensing
    dsp.midi([0xF0, 1, 2, 3, 0xF7])  # SysEx


def test_midi_during_playback_never_skips() -> None:
    dsp = synth(8)
    with AudioDevice(dsp, block_size=64, backend="Null") as audio:

        def play() -> None:
            for i in range(5000):
                dsp.midi([0x90 if i % 2 else 0x80, i % 128, 100])
                _ = dsp.active_voices

        threads = [threading.Thread(target=play) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert audio.skipped == 0


# -- controls ----------------------------------------------------------------


def test_control_descriptions() -> None:
    dsp = synth(
        0,
        'process = hslider("g/vol [unit:dB][midi:ctrl 7]", -6, -60, 12, 0.5)'
        ' + nentry("n", 1, 0, 8, 1) + checkbox("c") + button("b")'
        ' : vbargraph("level", -70, 5);',
    )
    by_label = {c.label: c for c in dsp.controls}
    vol = by_label["vol"] if "vol" in by_label else by_label["g/vol"]
    assert (vol.kind, vol.init, vol.min, vol.max, vol.step) == (
        "hslider",
        -6,
        -60,
        12,
        0.5,
    )
    assert vol.metadata == {"unit": "dB", "midi": "ctrl 7"}
    kinds = {label: c.kind for label, c in by_label.items() if c is not vol}
    assert kinds == {
        "n": "nentry",
        "c": "checkbox",
        "b": "button",
        "level": "vbargraph",
    }
    assert by_label["n"].metadata == {}  # metadata does not leak to the next control
    assert {c.path for c in dsp.controls} == set(dsp.params)
    assert "range=-60..12" in repr(vol)


def test_poly_controls_and_bargraphs() -> None:
    dsp = synth(2, VOICE.replace("+ 0 * gain", ': hbargraph("level", 0, 1)'))
    assert {"freq", "gate", "scale", "level", "Panic"} <= {
        c.label.split(" ")[0] for c in dsp.controls
    }
    dsp.midi(A4)
    last(dsp)
    assert dsp.get_param("level") == pytest.approx(440)
