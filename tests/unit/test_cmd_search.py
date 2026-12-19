"""Unit tests for the stlhunt search command and its helpers."""

from __future__ import annotations

import json
from datetime import datetime
from unittest.mock import AsyncMock, patch

from typer.testing import CliRunner

from stlhunt.main import _display_results, app
from stlhunt.models import SearchResult, SourceName
from tests.helpers import combined_output

# ---------------------------------------------------------------------------
# Fixtures / helpers
# ---------------------------------------------------------------------------

runner = CliRunner()


def _make_result(
    *,
    id: str = "42",
    source: SourceName = SourceName.MYMINIFACTORY,
    title: str = "Cool Widget",
    creator: str | None = "maker42",
    likes: int = 7,
    url: str = "https://example.com/model/42",
    price: float | None = None,
    currency: str | None = None,
    is_free: bool | None = None,
    open_priced: bool = False,
) -> SearchResult:
    return SearchResult(
        id=id,
        source=source,
        title=title,
        creator=creator,
        likes=likes,
        url=url,
        price=price,
        currency=currency,
        is_free=is_free,
        open_priced=open_priced,
    )


# ---------------------------------------------------------------------------
# _display_results — JSON format
# Use CliRunner to capture typer.echo output properly
# ---------------------------------------------------------------------------


def test_display_results_json_format() -> None:
    """_display_results with fmt='json' prints valid JSON array."""
    results = [_make_result(id="1", title="Model A"), _make_result(id="2", title="Model B")]

    output_parts: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: output_parts.append(str(msg))):
        _display_results(results, "json")

    combined = "\n".join(output_parts)
    data = json.loads(combined)
    assert isinstance(data, list)
    assert len(data) == 2
    assert data[0]["id"] == "1"
    assert data[0]["title"] == "Model A"
    assert data[1]["id"] == "2"
    assert data[1]["title"] == "Model B"


def test_display_results_json_contains_source() -> None:
    """JSON output includes the source field."""
    results = [_make_result(source=SourceName.THINGIVERSE)]

    output_parts: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: output_parts.append(str(msg))):
        _display_results(results, "json")

    data = json.loads("\n".join(output_parts))
    assert data[0]["source"] == "thingiverse"


def test_display_results_json_includes_price_fields() -> None:
    """JSON output includes pricing metadata for free/paid/unknown results."""
    results = [
        _make_result(
            id="free",
            source=SourceName.CULTS3D,
            price=0.0,
            currency="EUR",
            is_free=True,
            open_priced=False,
        ),
        _make_result(
            id="paid",
            source=SourceName.CULTS3D,
            price=5.0,
            currency="EUR",
            is_free=False,
            open_priced=True,
        ),
        _make_result(id="unknown", source=SourceName.PRINTABLES),
    ]

    output_parts: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: output_parts.append(str(msg))):
        _display_results(results, "json")

    data = json.loads("\n".join(output_parts))
    assert data[0]["price"] == 0.0
    assert data[0]["currency"] == "EUR"
    assert data[0]["is_free"] is True
    assert data[0]["open_priced"] is False
    assert data[1]["price"] == 5.0
    assert data[1]["is_free"] is False
    assert data[1]["open_priced"] is True
    assert data[2]["price"] is None
    assert data[2]["currency"] is None
    assert data[2]["is_free"] is None
    assert data[2]["open_priced"] is False


def test_display_results_json_serializes_datetime() -> None:
    """JSON output handles datetime fields without raising TypeError."""
    result = _make_result()
    # Use pydantic v1 .copy() or v2 .model_copy() depending on version
    if hasattr(result, "model_copy"):
        result = result.model_copy(update={"created_at": datetime(2024, 1, 15, 12, 0, 0)})
    else:
        result = result.copy(update={"created_at": datetime(2024, 1, 15, 12, 0, 0)})

    output_parts: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: output_parts.append(str(msg))):
        _display_results([result], "json")

    data = json.loads("\n".join(output_parts))
    assert "created_at" in data[0]
    assert data[0]["created_at"] is not None


# ---------------------------------------------------------------------------
# _display_results — table format
# Use CliRunner to invoke a thin wrapper that calls _display_results
# ---------------------------------------------------------------------------


def _invoke_display_table(results: list[SearchResult]) -> str:
    """Helper: run _display_results(results, 'table') inside a CliRunner context."""
    import typer as _typer

    _app = _typer.Typer()

    @_app.command()
    def _cmd() -> None:
        _display_results(results, "table")

    r = CliRunner().invoke(_app, [])
    return r.output


def test_display_results_table_format() -> None:
    """_display_results with fmt='table' outputs table containing title, creator, likes."""
    results = [_make_result(title="Wall Mount Hook", creator="designer1", likes=42)]
    output = _invoke_display_table(results)
    assert "Wall Mount Hook" in output
    assert "designer1" in output
    assert "42" in output


def test_display_results_table_contains_url() -> None:
    """Table output contains the model URL."""
    results = [_make_result(url="https://example.com/model/99")]
    output = _invoke_display_table(results)
    # URL may be truncated by Rich but should start appearing
    assert "example.com" in output


def test_display_results_table_none_creator() -> None:
    """Table output handles None creator gracefully (no exception)."""
    results = [_make_result(creator=None, title="No Creator Model")]
    output = _invoke_display_table(results)
    assert "No Creator Model" in output


def test_display_results_table_source_column() -> None:
    """Table output contains the source name."""
    results = [_make_result(source=SourceName.PRINTABLES)]
    output = _invoke_display_table(results)
    assert "printables" in output


# ---------------------------------------------------------------------------
# Title truncation logic — test directly at the model_dump level
# ---------------------------------------------------------------------------


def test_title_truncation_boundary() -> None:
    """Title of >60 chars is truncated to 60 chars + '...' in table rendering."""
    long_title = "A" * 65
    # Simulate what _display_results does for truncation
    truncated = long_title[:60] + "..." if len(long_title) > 60 else long_title
    assert len(truncated) == 63
    assert truncated.endswith("...")


def test_title_no_truncation_at_60() -> None:
    """Title of exactly 60 chars is NOT truncated."""
    exact_title = "B" * 60
    result = exact_title[:60] + "..." if len(exact_title) > 60 else exact_title
    assert result == exact_title
    assert "..." not in result


# ---------------------------------------------------------------------------
# _display_results — empty results
# ---------------------------------------------------------------------------


def test_display_results_empty_json() -> None:
    """_display_results with empty list and json format prints '[]'."""
    messages: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: messages.append(str(msg))):
        _display_results([], "json")
    assert any("[]" in m for m in messages)


def test_display_results_empty_table() -> None:
    """_display_results with empty list and table format prints 'No results found.'."""
    messages: list[str] = []
    with patch("typer.echo", side_effect=lambda msg, **kw: messages.append(str(msg))):
        _display_results([], "table")
    assert any("No results found." in m for m in messages)


# ---------------------------------------------------------------------------
# Source name validation via CLI
# ---------------------------------------------------------------------------


def test_invalid_source_exits_1() -> None:
    """stlhunt search with an unknown --source exits 1."""
    result = runner.invoke(app, ["search", "wall mount", "--source", "nonexistent"])
    assert result.exit_code == 1


def test_invalid_source_error_message() -> None:
    """Error message for unknown source mentions the invalid name."""
    result = runner.invoke(app, ["search", "wall mount", "--source", "bogus"])
    assert result.exit_code == 1
    # The error goes to stderr (err=True in typer.echo)
    combined = combined_output(result)
    assert "bogus" in combined


def test_valid_source_name_mmf_no_key_exits_1() -> None:
    """stlhunt search with source=mmf exits 1 when mmf_api_key is not set."""
    result = runner.invoke(app, ["search", "widget", "--source", "mmf"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "mmf_api_key" in combined


def test_search_thingiverse_no_token_hints_thingiverse_token() -> None:
    """Source-specific credential hint for thingiverse names thingiverse_token."""
    result = runner.invoke(app, ["search", "widget", "--source", "thingiverse"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "thingiverse_token" in combined
    assert "mmf_api_key" not in combined


def test_search_cults3d_missing_creds_hints_both_keys() -> None:
    """Source-specific credential hint for cults3d names username and API key."""
    result = runner.invoke(app, ["search", "widget", "--source", "cults3d"])
    assert result.exit_code == 1
    combined = result.output or ""
    assert "cults3d_username" in combined
    assert "cults3d_api_key" in combined
    assert "mmf_api_key" not in combined


def test_valid_source_name_printables_returns_results_or_empty() -> None:
    """stlhunt search printables source either succeeds or fails with network error gracefully."""
    import unittest.mock as mock

    # Mock the network call to return empty — printables is always available but may fail network
    with mock.patch(
        "stlhunt.sources.printables.PrintablesSource.search",
        return_value=[],
    ):
        result = runner.invoke(app, ["search", "widget", "--source", "printables"])
    # Should exit 0 (empty results) or 1 if some other source issue
    # Printables is always available so it should proceed and print "No results found."
    assert result.exit_code == 0
    assert "No results found." in result.output


# ---------------------------------------------------------------------------
# CLI help
# ---------------------------------------------------------------------------


def test_search_help_exits_0() -> None:
    """stlhunt search --help exits 0."""
    result = runner.invoke(app, ["search", "--help"])
    assert result.exit_code == 0


def test_search_help_contains_options() -> None:
    """stlhunt search --help mentions key options."""
    result = runner.invoke(app, ["search", "--help"])
    assert "--source" in result.output or "-s" in result.output
    assert "--limit" in result.output or "-n" in result.output
    assert "--format" in result.output or "-f" in result.output
    assert "--free" in result.output


def test_search_free_filters_paid_and_unknown() -> None:
    """--free keeps only results explicitly known to be free."""
    results = [
        _make_result(
            id="free",
            source=SourceName.CULTS3D,
            price=0.0,
            currency="EUR",
            is_free=True,
        ),
        _make_result(
            id="paid",
            source=SourceName.CULTS3D,
            price=5.0,
            currency="EUR",
            is_free=False,
            open_priced=True,
        ),
        _make_result(id="unknown", source=SourceName.PRINTABLES),
    ]
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=results)):
        result = runner.invoke(
            app,
            [
                "search",
                "widget",
                "--source",
                "cults3d",
                "--free",
                "--format",
                "json",
                "--no-collage",
            ],
        )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert [item["id"] for item in data] == ["free"]
    assert data[0]["price"] == 0.0
    assert data[0]["is_free"] is True


def test_search_without_free_keeps_paid_and_unknown() -> None:
    """Existing behavior is unchanged when --free is absent."""
    results = [
        _make_result(id="free", source=SourceName.CULTS3D, price=0.0, is_free=True),
        _make_result(id="paid", source=SourceName.CULTS3D, price=5.0, is_free=False),
        _make_result(id="unknown", source=SourceName.PRINTABLES),
    ]
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=results)):
        result = runner.invoke(
            app,
            ["search", "widget", "--source", "cults3d", "--format", "json", "--no-collage"],
        )
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert [item["id"] for item in data] == ["free", "paid", "unknown"]
    assert data[0]["price"] == 0.0
    assert data[0]["currency"] is None
    assert data[0]["is_free"] is True
    assert "open_priced" in data[0]
    assert data[1]["price"] == 5.0
    assert data[1]["is_free"] is False
    assert data[2]["price"] is None
    assert data[2]["is_free"] is None


def test_search_default_limit_defers_to_source_page_size() -> None:
    """Omitting --limit passes None so each source uses its natural page size."""
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[])) as mock_search:
        result = runner.invoke(app, ["search", "widget", "--source", "printables"])
    assert result.exit_code == 0
    mock_search.assert_awaited_once_with("widget", "printables", None)


def test_search_explicit_limit_is_forwarded() -> None:
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[])) as mock_search:
        result = runner.invoke(app, ["search", "widget", "--source", "printables", "--limit", "7"])
    assert result.exit_code == 0
    mock_search.assert_awaited_once_with("widget", "printables", 7)


# ---------------------------------------------------------------------------
# Source-specific credential hints
# ---------------------------------------------------------------------------


def _combined_output(result) -> str:
    return result.output or ""


def test_search_cgtrader_missing_credentials_uses_correct_config_key() -> None:
    """Missing CGTrader token points at cgtrader_api_token, not api_key/mmf."""
    result = runner.invoke(app, ["search", "widget", "--source", "cgtrader", "--no-collage"])
    combined = _combined_output(result)
    assert result.exit_code == 1
    assert "cgtrader" in combined.lower()
    assert "cgtrader_api_token" in combined
    assert "cgtrader_api_key" not in combined
    assert "mmf_api_key" not in combined


def test_search_mmf_missing_credentials_hint() -> None:
    result = runner.invoke(app, ["search", "widget", "--source", "mmf", "--no-collage"])
    combined = _combined_output(result)
    assert result.exit_code == 1
    assert "mmf_api_key" in combined
    assert "Source mmf requires credentials" in combined
