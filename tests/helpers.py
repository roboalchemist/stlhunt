"""Compatibility helpers shared by the test suite."""

from __future__ import annotations

from typing import Any

from typer.testing import CliRunner as _TyperCliRunner


def cli_runner() -> Any:
    """Return a Typer CliRunner that captures stdout and stderr separately.

    Click 8.1 mixes stderr into stdout by default and only separates the two
    when ``mix_stderr=False`` is passed. Click >= 8.2 always captures them
    separately and removed the ``mix_stderr`` argument (newer Typer also ships
    its own runner that only accepts charset/env).
    """
    try:
        return _TyperCliRunner(mix_stderr=False)
    except TypeError:
        return _TyperCliRunner()


def combined_output(result: Any) -> str:
    """Return stdout + stderr for a CliRunner result across Click versions.

    With older Click's default mixed capture, accessing ``result.stderr``
    raises ``ValueError`` because stderr is already folded into
    ``result.output``. Newer Click always exposes stderr separately, and a
    Click 8.1 runner created with ``mix_stderr=False`` puts only stdout in
    ``result.output``.
    """
    output = result.output or ""
    try:
        stderr = result.stderr or ""
    except ValueError:
        stderr = ""
    if stderr and stderr not in output:
        return output + stderr
    return output
