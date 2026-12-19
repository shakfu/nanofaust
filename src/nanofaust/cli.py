"""Command-line interface: `nanofaust COMMAND ...` or `python3 -m nanofaust COMMAND ...`.

Run `nanofaust -h` for the commands. Audio is read and written with miniaudio,
so the CLI needs no numpy: input may be WAV, FLAC, or MP3, and output is WAV.
Soundfiles and a --input of another rate are resampled to the DSP rate.
"""

import argparse
import array
import shlex
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import nanofaust
from nanofaust import (
    AudioDevice,
    Dsp,
    Factory,
    MidiInput,
    audio_devices,
    expand,
    generate,
    midi_inputs,
    midi_outputs,
    resample,
    write_svg,
)
from nanofaust._core import _read_audio, _write_wav

BLOCK = 4096
COMPILED = (".bc", ".ll", ".mc")


class CliError(Exception):
    """An error reported as one line on stderr, with exit status 1."""


# -- loading ------------------------------------------------------------------


def _faust_args(ns: argparse.Namespace) -> list[str]:
    args: list[str] = []
    for d in ns.include:
        args += ["-I", d]
    return args + shlex.split(ns.faust_args)


def _source(ns: argparse.Namespace) -> tuple[str, str, list[str]]:
    """Faust source, program name, and compile args. A file's directory is searched for imports."""
    args = _faust_args(ns)
    if ns.code is not None:
        return ns.code, "nanofaust", args
    path = Path(ns.file)
    if path.suffix in (*COMPILED, ".o"):
        raise CliError(f"{path}: this command needs Faust source, not compiled code")
    return path.read_text(encoding="utf-8"), path.stem, [*args, "-I", str(path.parent)]


def _factory(ns: argparse.Namespace, *extra: str) -> Factory:
    opt = ns.opt_level
    if ns.code is not None:
        return Factory.from_string(
            ns.code, args=[*_faust_args(ns), *extra], opt_level=opt
        )
    path = Path(ns.file)
    if path.suffix == ".o":
        # from_machine rejects these where they crash; one message works on every platform.
        raise CliError(
            f"{path}: a linkable object cannot be loaded; compile to .mc or .bc"
        )
    if extra and path.suffix in COMPILED:
        raise CliError(f"{path}: --effect needs Faust source, not compiled code")
    if path.suffix == ".bc":
        return Factory.from_bitcode(path.read_bytes(), opt)
    if path.suffix == ".ll":
        return Factory.from_ir(path.read_text(encoding="utf-8"), opt)
    if path.suffix == ".mc":
        return Factory.from_machine(path.read_bytes())
    return Factory.from_file(str(path), [*_faust_args(ns), *extra], opt)


def _set_params(dsp: Dsp, assignments: Sequence[str]) -> None:
    for item in assignments:
        key, sep, value = item.rpartition("=")
        if not sep or not key:
            raise CliError(f"--set {item!r}: expected NAME=VALUE")
        try:
            dsp.set_param(key, float(value))
        except ValueError:
            raise CliError(f"--set {item!r}: {value!r} is not a number") from None


# -- commands -----------------------------------------------------------------


def cmd_version(ns: argparse.Namespace) -> None:
    print(f"nanofaust {nanofaust.__version__}")
    print(f"libfaust {nanofaust.version()}")
    print(f"target {nanofaust.machine_target()}")


def cmd_devices(ns: argparse.Namespace) -> None:
    devices = audio_devices(ns.backend)
    for kind in ("output", "input"):
        print(f"audio {kind}s:")
        for name in devices[kind]:
            print(f"  {name}")
    for kind, names in (("input", midi_inputs()), ("output", midi_outputs())):
        print(f"midi {kind}s:")
        for name in names:
            print(f"  {name}")


def cmd_info(ns: argparse.Namespace) -> None:
    factory = _factory(ns)
    if ns.json:
        print(factory.json)
        return
    dsp = factory.create_dsp(nvoices=0)
    print(f"name:    {factory.name}")
    print(f"inputs:  {dsp.num_inputs}")
    print(f"outputs: {dsp.num_outputs}")
    for w in factory.warnings:
        print(f"warning: {w}")
    for c in dsp.controls:
        rng = (
            ""
            if c.kind == "button"
            else f" {c.init:g} [{c.min:g}, {c.max:g}] step {c.step:g}"
        )
        print(f"  {c.kind:<10} {c.path}{rng}")


def cmd_compile(ns: argparse.Namespace) -> None:
    factory = _factory(ns)
    out = Path(ns.output)
    if out.suffix == ".bc":
        out.write_bytes(factory.to_bitcode())
    elif out.suffix == ".ll":
        out.write_text(factory.to_ir(), encoding="utf-8")
    elif out.suffix == ".mc":
        out.write_bytes(factory.to_machine())
    elif out.suffix == ".o":
        factory.write_object_file(str(out))
    else:
        raise CliError(f"{out}: suffix must be .bc, .ll, .mc, or .o")


def cmd_generate(ns: argparse.Namespace) -> None:
    code, name, args = _source(ns)
    text = generate(code, ns.lang, name, args)
    if ns.output:
        Path(ns.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def cmd_expand(ns: argparse.Namespace) -> None:
    code, name, args = _source(ns)
    text = expand(code, name, args)
    if ns.output:
        Path(ns.output).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)


def cmd_svg(ns: argparse.Namespace) -> None:
    code, name, args = _source(ns)
    print(write_svg(code, ns.output_dir, name, args))


def cmd_render(ns: argparse.Namespace) -> None:
    dsp = _factory(ns).create_dsp(nvoices=0)
    if dsp.num_outputs == 0:
        raise CliError("the program has no outputs")
    inputs: list[array.array[float]] = []
    rate = ns.rate or 48000
    if ns.input:
        inputs, file_rate = _read_audio(ns.input)
        rate = ns.rate or file_rate
        if rate != file_rate and inputs:
            inputs = resample(inputs, file_rate, rate)
        if len(inputs) != dsp.num_inputs:
            raise CliError(
                f"{ns.input} has {len(inputs)} channels; the program takes {dsp.num_inputs}"
            )
    frames = round(ns.duration * rate) if ns.duration is not None else None
    if frames is None:
        frames = len(inputs[0]) if inputs else rate
    # Pad or trim the input to the length rendered; silence if no --input.
    if inputs:
        inputs = [
            ch[:frames] + array.array("f", bytes(4 * max(0, frames - len(ch))))
            for ch in inputs
        ]
    else:
        inputs = [array.array("f", bytes(4 * frames)) for _ in range(dsp.num_inputs)]

    dsp.init(rate)
    _set_params(dsp, ns.set)
    outputs = [array.array("f", bytes(4 * frames)) for _ in range(dsp.num_outputs)]
    ins = [memoryview(b) for b in inputs]
    outs = [memoryview(b) for b in outputs]
    for start in range(0, frames, BLOCK):
        end = min(start + BLOCK, frames)
        dsp.compute([b[start:end] for b in ins], [b[start:end] for b in outs])
    _write_wav(ns.output, outputs, rate, ns.format)
    print(
        f"wrote {ns.output}: {len(outputs)} ch, {rate} Hz, {frames} frames",
        file=sys.stderr,
    )


def cmd_play(ns: argparse.Namespace) -> None:
    factory = _factory(ns)
    effect = _factory(ns, "-pn", "effect") if ns.effect else None
    dsp = factory.create_dsp(nvoices=ns.nvoices, effect=effect)
    if ns.rate:
        dsp.init(ns.rate)
    # Without --rate the device opens at the hardware rate and initializes dsp, which resets
    # controls, so --set is applied after it opens and before it starts.
    audio = AudioDevice(
        dsp,
        output=ns.output,
        input=ns.input,
        block_size=ns.block_size,
        backend=ns.backend,
    )
    _set_params(dsp, ns.set)
    with audio:
        midi = MidiInput(dsp, port=ns.midi) if ns.midi is not None else None
        try:
            if ns.record:
                audio.record(ns.record)
            print(f"playing on {audio.output} at {dsp.sample_rate} Hz", file=sys.stderr)
            if ns.duration is not None:
                time.sleep(ns.duration)
            else:
                input("press Enter to stop\n")
        except (KeyboardInterrupt, EOFError):
            pass
        finally:
            if midi:
                midi.close()


# -- parser -------------------------------------------------------------------


def _add_program(p: argparse.ArgumentParser, compiled: bool = True) -> None:
    src = p.add_mutually_exclusive_group(required=True)
    kinds = "a .dsp file (- for stdin)" + (
        ", or .bc, .ll, or .mc made by `compile`" if compiled else ""
    )
    src.add_argument("file", nargs="?", help=kinds)
    src.add_argument("-c", "--code", help="Faust source given inline, instead of FILE")
    p.add_argument(
        "-I", dest="include", action="append", default=[], metavar="DIR",
        help="search DIR for imports; may repeat",
    )  # fmt: skip
    p.add_argument(
        "--faust-args", default="", metavar="ARGS",
        help="other compiler flags, as one shell-quoted string, e.g. '-vec -vs 32'",
    )  # fmt: skip
    if compiled:
        p.add_argument(
            "-O", "--opt-level", type=int, default=-1, metavar="N",
            help="LLVM optimization level; -1 (default) means maximum",
        )  # fmt: skip


def _add_set(p: argparse.ArgumentParser) -> None:
    p.add_argument(
        "-s", "--set", action="append", default=[], metavar="NAME=VALUE",
        help="set a control by path, short name, or label; may repeat",
    )  # fmt: skip


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="nanofaust",
        description="Compile and run Faust programs with libfaust's LLVM backend.",
    )
    parser.add_argument(
        "-V", "--version", action="version", version=nanofaust.__version__
    )
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    p = sub.add_parser(
        "version", help="show nanofaust and libfaust versions and the LLVM target"
    )
    p.set_defaults(func=cmd_version)

    p = sub.add_parser("devices", help="list audio devices and MIDI ports")
    p.add_argument(
        "--backend", default="", help="miniaudio backend name, e.g. CoreAudio, ALSA"
    )
    p.set_defaults(func=cmd_devices)

    p = sub.add_parser("info", help="show a program's inputs, outputs, and controls")
    _add_program(p)
    p.add_argument(
        "--json", action="store_true", help="print the full Faust JSON description"
    )
    p.set_defaults(func=cmd_info)

    p = sub.add_parser(
        "compile",
        help="write LLVM bitcode (.bc), IR (.ll), machine code to reload (.mc), "
        "or an object file to link into C (.o)",
    )
    _add_program(p)
    p.add_argument(
        "-o", "--output", required=True, help="output path; its suffix picks the format"
    )
    p.set_defaults(func=cmd_compile)

    p = sub.add_parser(
        "generate", help="translate to another language with a Faust backend"
    )
    _add_program(p, compiled=False)
    p.add_argument(
        "-l", "--lang", default="cpp", help="backend, e.g. cpp, c, rust (default: cpp)"
    )
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("expand", help="print the source with every import inlined")
    _add_program(p, compiled=False)
    p.add_argument("-o", "--output", help="output file (default: stdout)")
    p.set_defaults(func=cmd_expand)

    p = sub.add_parser("svg", help="draw the block diagram as SVG files")
    _add_program(p, compiled=False)
    p.add_argument(
        "-d",
        "--output-dir",
        default=".",
        help="where NAME-svg/ is created (default: .)",
    )
    p.set_defaults(func=cmd_svg)

    p = sub.add_parser("render", help="run a program offline into a WAV file")
    _add_program(p)
    _add_set(p)
    p.add_argument("-o", "--output", required=True, help="WAV file to write")
    p.add_argument(
        "-i", "--input", help="WAV, FLAC, or MP3 fed to the program's inputs"
    )
    p.add_argument(
        "-f", "--format", choices=("s16", "s24", "f32"), default="s16",
        help="output samples: 16-bit or 24-bit integer (clipped), or 32-bit float (default: s16)",
    )  # fmt: skip
    p.add_argument(
        "-d", "--duration", type=float,
        help="seconds to render (default: the input's length, or 1)",
    )  # fmt: skip
    p.add_argument(
        "-r", "--rate", type=int,
        help="sample rate; the input is resampled to it (default: the input's rate, or 48000)",
    )  # fmt: skip
    p.set_defaults(func=cmd_render)

    p = sub.add_parser("play", help="play a program on an audio device")
    _add_program(p)
    _add_set(p)
    p.add_argument(
        "-r",
        "--rate",
        type=int,
        help="sample rate (default: the output's native rate, so nothing is resampled)",
    )
    p.add_argument(
        "--output", default="", help="output device name (default: OS default)"
    )
    p.add_argument(
        "--input", default="", help="input device name (default: OS default)"
    )
    p.add_argument(
        "--backend", default="", help='miniaudio backend; "Null" needs no hardware'
    )
    p.add_argument(
        "--block-size", type=int, default=0, help="frames per period, as a hint"
    )
    p.add_argument(
        "-d", "--duration", type=float, help="seconds to play (default: until Enter)"
    )
    p.add_argument(
        "--record", metavar="WAV", help="also write the output to a 32-bit float WAV"
    )
    p.add_argument(
        "--midi", nargs="?", const="", metavar="PORT",
        help="play from MIDI input: PORT, or every port if none is given",
    )  # fmt: skip
    p.add_argument(
        "--nvoices", type=int, metavar="N",
        help="voices for MIDI notes (default: the program's nvoices option)",
    )  # fmt: skip
    p.add_argument(
        "--effect", action="store_true",
        help="run the program's `effect` definition once after the voices",
    )  # fmt: skip
    p.set_defaults(func=cmd_play)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI and return its exit status."""
    parser = build_parser()
    ns = parser.parse_args(argv)
    if getattr(ns, "file", None) == "-":
        ns.code, ns.file = sys.stdin.read(), None
    try:
        ns.func(ns)
    except (CliError, RuntimeError, ValueError, KeyError, OSError) as e:
        msg = e.args[0] if isinstance(e, KeyError) and e.args else e
        print(f"nanofaust: error: {str(msg).strip()}", file=sys.stderr)
        return 1
    return 0
