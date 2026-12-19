"""Smoke tests for the scaffolded CLI structure."""

from __future__ import annotations

from typer.testing import CliRunner

from stlhunt import __version__
from stlhunt.main import app

runner = CliRunner()


def test_version_command() -> None:
    """stlhunt version prints the version string."""
    result = runner.invoke(app, ["version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_version_flag() -> None:
    """stlhunt --version prints the version and exits."""
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert __version__ in result.output


def test_help_exits_zero() -> None:
    """stlhunt --help exits 0."""
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0


def test_search_runs_without_stub() -> None:
    """stlhunt search no longer prints the stub message."""
    from unittest.mock import AsyncMock, patch

    # Mock the search implementation so no live network call is made
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[])):
        result = runner.invoke(app, ["search", "test query"])
    assert result.exit_code == 0
    assert "[stub]" not in result.output


def test_download_help() -> None:
    """stlhunt download --help exits 0 and no longer prints a stub message."""
    result = runner.invoke(app, ["download", "--help"])
    assert result.exit_code == 0
    assert "[stub]" not in result.output


def test_render_no_longer_stub() -> None:
    """stlhunt render is fully implemented — exits 1 for missing file, no stub message."""
    result = runner.invoke(app, ["render", "nonexistent_model.stl"])
    assert result.exit_code == 1
    assert "[stub]" not in result.output


def test_gallery_no_longer_stub() -> None:
    """stlhunt gallery is implemented — no longer prints a stub message."""
    result = runner.invoke(app, ["gallery", "--help"])
    assert result.exit_code == 0
    assert "[stub]" not in result.output


def test_assess_no_longer_stub() -> None:
    """stlhunt assess is implemented — exits 1 for missing/empty dir, no stub message."""
    result = runner.invoke(app, ["assess", "./downloads/"])
    assert result.exit_code == 1
    assert "[stub]" not in result.output


def test_get_requires_credentials() -> None:
    """stlhunt get thingiverse:12345 exits non-zero when credentials are not configured."""
    result = runner.invoke(app, ["get", "thingiverse:12345"])
    # Real implementation: exits 1 when source credentials are missing
    assert result.exit_code == 1


def test_sources_list() -> None:
    """stlhunt sources list exits 0 and shows source names."""
    result = runner.invoke(app, ["sources", "list"])
    assert result.exit_code == 0
    assert "[stub]" not in result.output


def test_config_list() -> None:
    """stlhunt config list exits 0 and shows known keys."""
    result = runner.invoke(app, ["config", "list"])
    assert result.exit_code == 0
    assert "mmf_api_key" in result.output
    assert "default_format" in result.output


def test_skill_print() -> None:
    """stlhunt skill print outputs SKILL.md content."""
    result = runner.invoke(app, ["skill", "print"])
    assert result.exit_code == 0
    assert "stlhunt" in result.output


def test_docs_command() -> None:
    """stlhunt docs exits 0."""
    result = runner.invoke(app, ["docs"])
    assert result.exit_code == 0


def test_version_string() -> None:
    """Package version matches expected value."""
    assert __version__ == "0.1.3"
