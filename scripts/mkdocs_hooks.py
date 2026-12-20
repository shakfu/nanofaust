"""MkDocs hooks that generate docs content from nanofaust, so it cannot drift from the code.

- docs/cli.md: the CLI's --help.
- diagrams/: the block diagram of the Export example's src on docs/index.md.
"""

import argparse
import functools
import re
import tempfile
from pathlib import Path
from typing import Any

from mkdocs.config.defaults import MkDocsConfig
from mkdocs.structure.files import File, Files

MARKER = "<!-- cli-help -->"
WIDTH = 100


def cli_help() -> str:
    from nanofaust.cli import build_parser

    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    # Fix width and drop colour, which argparse otherwise takes from the terminal.
    for p in (parser, *sub.choices.values()):
        p.color = False
        p.formatter_class = functools.partial(argparse.HelpFormatter, width=WIDTH)
    parts = [f"```text\n{parser.format_help()}```"]
    for name, p in sub.choices.items():
        parts.append(f"## {name}\n\n```text\n{p.format_help()}```")
    return "\n\n".join(parts)


def on_page_markdown(markdown: str, **kwargs: Any) -> str:
    return markdown.replace(MARKER, cli_help()) if MARKER in markdown else markdown


def on_files(files: Files, config: MkDocsConfig) -> Files:
    from nanofaust import write_svg

    page = Path(config.docs_dir, "index.md").read_text(encoding="utf-8")
    match = re.search(r"^src = '(.+)'$", page, re.MULTILINE)
    if not match:
        raise ValueError("index.md: no src = '...' line for the block diagram")
    with tempfile.TemporaryDirectory() as tmp:
        for svg in write_svg(match[1], tmp).parent.iterdir():
            files.append(
                File.generated(config, f"diagrams/{svg.name}", content=svg.read_bytes())
            )
    return files
