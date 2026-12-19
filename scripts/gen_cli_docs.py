#!/usr/bin/env python3
"""Generate docs/cli-reference.md from the Click/Typer command tree."""

from __future__ import annotations

from pathlib import Path

import click
from typer.main import get_command

from stlhunt.main import app


def _walk(command: click.Command, path: list[str], out: list[str]) -> None:
    ctx = click.Context(command, info_name=path[-1] if path else "stlhunt")
    out.append(f"## `{' '.join(path)}`\n")
    out.append("```text\n")
    out.append(command.get_help(ctx).rstrip() + "\n")
    out.append("```\n")
    if isinstance(command, click.Group):
        for name in sorted(command.commands):
            _walk(command.commands[name], path + [name], out)


def main() -> None:
    root = get_command(app)
    out = [
        "# stlhunt CLI Reference (generated)\n",
        "Generated with `make docs-gen`. See `docs/config.md` for configuration.\n",
    ]
    _walk(root, [], out)
    target = Path(__file__).resolve().parents[1] / "docs" / "cli-reference.md"
    target.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"Wrote {target}")


if __name__ == "__main__":
    main()
