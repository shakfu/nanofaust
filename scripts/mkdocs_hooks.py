"""MkDocs hook: fill docs/cli.md with the CLI's --help, so the page cannot drift from cli.py."""

import argparse
import functools
from typing import Any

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
