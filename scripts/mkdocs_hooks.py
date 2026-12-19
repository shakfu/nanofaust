"""MkDocs hook: fill docs/cli.md with the CLI's --help, so the page cannot drift from cli.py."""

import argparse
from typing import Any

MARKER = "<!-- cli-help -->"


def cli_help() -> str:
    from nanofaust.cli import build_parser

    parser = build_parser()
    parts = [f"```text\n{parser.format_help()}```"]
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    for name, p in sub.choices.items():
        parts.append(f"## {name}\n\n```text\n{p.format_help()}```")
    return "\n\n".join(parts)


def on_page_markdown(markdown: str, **kwargs: Any) -> str:
    return markdown.replace(MARKER, cli_help()) if MARKER in markdown else markdown
