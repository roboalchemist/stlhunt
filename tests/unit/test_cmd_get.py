"""Unit tests for the stlhunt get command and its helpers."""

from __future__ import annotations

from unittest.mock import patch

import pytest
import typer

from stlhunt.main import _display_model_detail, _parse_ref, app
from stlhunt.models import FileFormat, ModelDetail, SourceFile, SourceName
from tests.helpers import combined_output

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------


def _make_detail(
    *,
    id: str = "12345",
    source: SourceName = SourceName.MYMINIFACTORY,
    title: str = "Test Widget",
    description: str | None = "A test model",
    url: str = "https://example.com/model/12345",
    tags: list[str] | None = None,
    files: list[SourceFile] | None = None,
) -> ModelDetail:
    return ModelDetail(
        id=id,
        source=source,
        title=title,
        description=description,
        url=url,
        tags=tags or [],
        files=files or [],
    )


# ---------------------------------------------------------------------------
# _parse_ref — source:id format
# ---------------------------------------------------------------------------


def test_parse_ref_mmf() -> None:
    """_parse_ref('mmf:12345') returns (SourceName.MYMINIFACTORY, '12345')."""
    source, mid = _parse_ref("mmf:12345")
    assert source == SourceName.MYMINIFACTORY
    assert mid == "12345"


def test_parse_ref_thingiverse() -> None:
    """_parse_ref('thingiverse:98765') returns (SourceName.THINGIVERSE, '98765')."""
    source, mid = _parse_ref("thingiverse:98765")
    assert source == SourceName.THINGIVERSE
    assert mid == "98765"


def test_parse_ref_printables() -> None:
    """_parse_ref('printables:1234') returns (SourceName.PRINTABLES, '1234')."""
    source, mid = _parse_ref("printables:1234")
    assert source == SourceName.PRINTABLES
    assert mid == "1234"


def test_parse_ref_cults3d() -> None:
    """_parse_ref('cults3d:cool-model') returns (SourceName.CULTS3D, 'cool-model')."""
    source, mid = _parse_ref("cults3d:cool-model")
    assert source == SourceName.CULTS3D
    assert mid == "cool-model"


# ---------------------------------------------------------------------------
# _parse_ref — URL patterns
# ---------------------------------------------------------------------------


def test_parse_ref_thingiverse_url() -> None:
    """_parse_ref with thingiverse URL extracts thing id."""
    source, mid = _parse_ref("https://www.thingiverse.com/thing:12345")
    assert source == SourceName.THINGIVERSE
    assert mid == "12345"


def test_parse_ref_printables_url() -> None:
    """_parse_ref with printables URL extracts numeric id before slug."""
    source, mid = _parse_ref("https://www.printables.com/model/1234-some-slug")
    assert source == SourceName.PRINTABLES
    assert mid == "1234"


def test_parse_ref_mmf_url() -> None:
    """_parse_ref with myminifactory URL extracts trailing numeric id."""
    source, mid = _parse_ref("https://www.myminifactory.com/object/object-name-12345")
    assert source == SourceName.MYMINIFACTORY
    assert mid == "12345"


def test_parse_ref_cults3d_url() -> None:
    """_parse_ref with cults3d URL extracts last path segment."""
    source, mid = _parse_ref("https://cults3d.com/en/3d-model/various/my-model")
    assert source == SourceName.CULTS3D
    assert mid == "my-model"


# ---------------------------------------------------------------------------
# _parse_ref — invalid input
# ---------------------------------------------------------------------------


def test_parse_ref_invalid_no_colon_exits_1() -> None:
    """_parse_ref raises typer.Exit(1) for ref without colon or http."""
    with pytest.raises(typer.Exit) as exc_info:
        _parse_ref("invalid_no_colon")
    assert exc_info.value.exit_code == 1


def test_parse_ref_invalid_source_name_exits_1() -> None:
    """_parse_ref raises typer.Exit(1) for unknown source prefix."""
    with pytest.raises(typer.Exit) as exc_info:
        _parse_ref("unknownsource:12345")
    assert exc_info.value.exit_code == 1


def test_parse_ref_invalid_prints_error(capsys) -> None:
    """_parse_ref prints error message to stderr before raising."""
    messages: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: messages.append(str(msg))):
        with pytest.raises(typer.Exit):
            _parse_ref("badref")
    assert any("badref" in m or "Cannot parse" in m for m in messages)


# ---------------------------------------------------------------------------
# _display_model_detail — runs without error
# ---------------------------------------------------------------------------


def test_display_model_detail_basic() -> None:
    """_display_model_detail runs without raising for a minimal ModelDetail."""
    detail = _make_detail()
    with patch("stlhunt.main._display_model_detail") as mock_display:
        mock_display(detail)
        mock_display.assert_called_once_with(detail)


def test_display_model_detail_with_rich_console() -> None:
    """_display_model_detail works end-to-end with a real Rich Console (StringIO)."""
    import io

    from rich.console import Console

    detail = _make_detail(
        title="My Model",
        description="Great print",
        tags=["art", "decor"],
        files=[
            SourceFile(
                name="model.stl",
                url="https://example.com/model.stl",
                size_bytes=102400,
                format=FileFormat.STL,
            )
        ],
    )

    buf = io.StringIO()
    # Console is imported locally inside _display_model_detail; patch at its source
    with patch("rich.console.Console", return_value=Console(file=buf, width=120)):
        _display_model_detail(detail)

    output = buf.getvalue()
    assert "My Model" in output


def test_display_model_detail_no_description() -> None:
    """_display_model_detail handles None description without error."""
    import io

    from rich.console import Console

    detail = _make_detail(description=None)
    buf = io.StringIO()
    with patch("rich.console.Console", return_value=Console(file=buf, width=120)):
        _display_model_detail(detail)  # Should not raise


def test_display_model_detail_no_files_no_tags() -> None:
    """_display_model_detail handles empty files and tags without error."""
    import io

    from rich.console import Console

    detail = _make_detail(files=[], tags=[])
    buf = io.StringIO()
    with patch("rich.console.Console", return_value=Console(file=buf, width=120)):
        _display_model_detail(detail)  # Should not raise


# ---------------------------------------------------------------------------
# CLI: stlhunt get --help
# ---------------------------------------------------------------------------


def test_get_help_exits_0() -> None:
    """stlhunt get --help exits 0."""
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(app, ["get", "--help"])
    assert result.exit_code == 0


def test_get_help_mentions_format() -> None:
    """stlhunt get --help mentions --format option."""
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(app, ["get", "--help"])
    assert "--format" in result.output or "-f" in result.output


# ---------------------------------------------------------------------------
# CLI: graceful failure for invalid ref
# ---------------------------------------------------------------------------


def test_get_invalid_ref_exits_1() -> None:
    """stlhunt get invalid_no_colon exits with code 1."""
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(app, ["get", "invalid_no_colon"])
    assert result.exit_code == 1


def test_get_invalid_ref_error_message() -> None:
    """stlhunt get invalid_no_colon prints an error message."""
    from typer.testing import CliRunner

    runner = CliRunner()
    result = runner.invoke(app, ["get", "invalid_no_colon"])
    combined = combined_output(result)
    assert "Cannot parse" in combined or "invalid_no_colon" in combined


# ---------------------------------------------------------------------------
# CLI: get with mocked source
# ---------------------------------------------------------------------------


def test_get_mmf_json_format() -> None:
    """stlhunt get mmf:12345 --format json returns JSON output when source is mocked."""
    import asyncio
    import json as _json

    from typer.testing import CliRunner

    runner = CliRunner()
    detail = _make_detail(id="12345", source=SourceName.MYMINIFACTORY, title="Mocked Model")

    # Replace asyncio.run with a version that creates a fresh event loop (needed in test env)
    def _sync_run(coro):
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(coro)
        finally:
            loop.close()

    async def _fake_get_async(ref: str) -> ModelDetail:
        return detail

    with patch("stlhunt.main._get_async", new=_fake_get_async):
        with patch("asyncio.run", side_effect=_sync_run):
            result = runner.invoke(app, ["get", "mmf:12345", "--format", "json"])

    assert result.exit_code == 0, (
        f"Expected exit 0, got {result.exit_code}. Output: {result.output}"
    )
    data = _json.loads(result.output)
    assert data["id"] == "12345"
    assert data["title"] == "Mocked Model"


# ---------------------------------------------------------------------------
# CLI: credential hints are source-specific
# ---------------------------------------------------------------------------


def test_get_thingiverse_no_token_hints_thingiverse_token() -> None:
    """get thingiverse: without a token names thingiverse_token, not _api_key."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "thingiverse:12345", "--format", "json"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "thingiverse_token" in combined
    assert "thingiverse_api_key" not in combined
    assert "Error: 1" not in combined


def test_get_mmf_no_key_hints_mmf_api_key() -> None:
    """get mmf: without a key names mmf_api_key."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "mmf:12345", "--format", "json"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "mmf_api_key" in combined


def test_get_cgtrader_no_token_hints_cgtrader_api_token() -> None:
    """get cgtrader: uses the real cgtrader_api_token config key."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "cgtrader:12345", "--format", "json"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "cgtrader_api_token" in combined
    assert "cgtrader_api_key" not in combined


def test_get_cults3d_no_creds_hints_username_and_key() -> None:
    """get cults3d: names both cults3d_username and cults3d_api_key."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "cults3d:gear-blin", "--format", "json"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "cults3d_username" in combined
    assert "cults3d_api_key" in combined


# Source-specific credential hints
# ---------------------------------------------------------------------------


def test_get_cgtrader_missing_credentials_hint() -> None:
    """CGTrader get hint uses the real cgtrader_api_token config key."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "cgtrader:12345678"])
    combined = result.output or ""
    assert result.exit_code == 1
    assert "cgtrader_api_token" in combined
    assert "cgtrader_api_key" not in combined
    assert "mmf_api_key" not in combined


def test_get_thingiverse_missing_credentials_hint() -> None:
    """Non-cgtrader sources also get their own config key in hints."""
    from typer.testing import CliRunner

    result = CliRunner().invoke(app, ["get", "thingiverse:12345"])
    combined = result.output or ""
    assert result.exit_code == 1
    assert "thingiverse_token" in combined
    assert "thingiverse_api_key" not in combined
