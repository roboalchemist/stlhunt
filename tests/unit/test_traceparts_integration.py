"""Integration tests for TraceParts auth, CLI parsing, and download wiring."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from typer.testing import CliRunner

from stlhunt.config import Config
from stlhunt.main import AUTH_KEY_MAP, _download_async, _parse_ref, app
from stlhunt.models import ModelDetail, SourceName
from stlhunt.sources import SOURCES, get_source

runner = CliRunner()


def test_traceparts_registered() -> None:
    assert SourceName.TRACEPARTS in SOURCES
    src = get_source(SourceName.TRACEPARTS)
    assert src is not None
    assert src.name == SourceName.TRACEPARTS


def test_parse_ref_traceparts_url() -> None:
    url = (
        "https://www.traceparts.com/en/product/jiashan-anchi-oilless-washer-jtw1030?"
        "CatalogPath=TRACEPARTS%3ATP01002001010007&Product=50-02022015-087242&"
        "PartNumber=JTW-10-30"
    )
    source, model_id = _parse_ref(url)
    assert source == SourceName.TRACEPARTS
    assert model_id == url


def test_traceparts_auth_slot_registered() -> None:
    assert AUTH_KEY_MAP["traceparts"] == "traceparts_session_cookie"


def test_auth_set_traceparts(cli) -> None:
    result = cli("auth", "set", "traceparts", "apollo_auth=abc; tp_hv=def")
    assert result.exit_code == 0, result.output
    cfg = Config.load()
    assert cfg.traceparts_session_cookie == "apollo_auth=abc; tp_hv=def"


def test_auth_status_includes_traceparts(cli) -> None:
    result = cli("auth", "status", "--format", "json")
    assert result.exit_code == 0
    rows = {r["source"]: r for r in json.loads(result.output)}
    assert "traceparts" in rows
    assert rows["traceparts"]["auth_method"] == "cookie"


def test_auth_import_state_traceparts(cli, tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "apollo_auth", "value": "auth123", "domain": ".traceparts.com"},
                    {"name": "tp_hv", "value": "hv456", "domain": ".traceparts.com"},
                    {"name": "aws-waf-token", "value": "waf789", "domain": ".www.traceparts.com"},
                    {"name": "mtv1", "value": "skip", "domain": "service.mtcaptcha.com"},
                ],
                "origins": [],
            }
        )
    )
    result = cli("auth", "import-state", "traceparts", str(state))
    assert result.exit_code == 0, result.output
    cfg = Config.load()
    assert cfg.traceparts_session_cookie == (
        "apollo_auth=auth123; tp_hv=hv456; aws-waf-token=waf789"
    )
    assert "mtv1" not in cfg.traceparts_session_cookie


def test_auth_import_state_traceparts_no_cookies_errors(cli, tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"cookies": [{"name": "x", "value": "y", "domain": ".example.com"}]})
    )
    result = cli("auth", "import-state", "traceparts", str(state))
    assert result.exit_code == 1


def test_sources_info_traceparts(cli) -> None:
    result = cli("sources", "info", "traceparts")
    assert result.exit_code == 0
    assert "traceparts" in result.output.lower()


def test_download_command_uses_traceparts_download_files(tmp_path: Path) -> None:
    detail = ModelDetail(
        id="some-slug",
        source=SourceName.TRACEPARTS,
        title="Some Part",
        url="https://www.traceparts.com/en/product/some-slug",
        images=[],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)
    mock_source.download_files = AsyncMock(return_value=[tmp_path / "some.stl"])
    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(app, ["download", "traceparts:some-slug", "--dest", str(tmp_path)])
    assert result.exit_code == 0, result.output
    mock_source.download_files.assert_awaited_once()
    args, _kwargs = mock_source.download_files.call_args
    assert args[0] == detail
    assert args[1].name == "traceparts_some-slug"


@pytest.mark.asyncio
async def test_download_async_traceparts_no_stl_skips_cad(tmp_path: Path) -> None:
    detail = ModelDetail(
        id="some-slug",
        source=SourceName.TRACEPARTS,
        title="Some Part",
        url="https://www.traceparts.com/en/product/some-slug",
        images=[],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)
    mock_source.download_files = AsyncMock(return_value=[tmp_path / "x.stl"])
    with patch("stlhunt.sources.get_source", return_value=mock_source):
        paths = await _download_async("traceparts:some-slug", tmp_path, no_images=True, no_stl=True)
    assert paths == []
    mock_source.download_files.assert_not_awaited()


def test_auth_import_state_traceparts_updates_unified_store_and_dedupes(
    cli, tmp_path: Path
) -> None:
    from stlhunt.session_store import CookieStore

    store = CookieStore()
    store.add("apollo_auth", "stale", ".traceparts.com")
    store.add("stale-extra", "old", ".traceparts.com")
    store.add("sid", "keep", ".example.com")
    store.save()

    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "apollo_auth", "value": "auth123", "domain": ".traceparts.com"},
                    {
                        "name": "aws-waf-token",
                        "value": "old-waf",
                        "domain": ".traceparts.com",
                    },
                    {"name": "tp_hv", "value": "hv456", "domain": ".traceparts.com"},
                    {
                        "name": "aws-waf-token",
                        "value": "fresh-waf",
                        "domain": ".www.traceparts.com",
                    },
                    {"name": "mtv1", "value": "skip", "domain": "service.mtcaptcha.com"},
                ],
                "origins": [],
            }
        )
    )
    result = cli("auth", "import-state", "traceparts", str(state))
    assert result.exit_code == 0, result.output
    cfg = Config.load()
    assert cfg.traceparts_session_cookie == (
        "apollo_auth=auth123; aws-waf-token=fresh-waf; tp_hv=hv456"
    )

    reloaded = CookieStore()
    header = reloaded.header_for_url("https://www.traceparts.com/en/search")
    assert "apollo_auth=auth123" in header
    assert "aws-waf-token=fresh-waf" in header
    assert "aws-waf-token=old-waf" not in header
    assert "stale-extra" not in header
    assert "mtv1" not in header
    assert "sid=keep" in reloaded.header_for_url("https://api.example.com/")


def test_auth_import_state_traceparts_failure_does_not_persist_store(cli, tmp_path: Path) -> None:
    from stlhunt.session_store import CookieStore

    store = CookieStore()
    store.add("apollo_auth", "keep", ".traceparts.com")
    store.save()
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"cookies": [{"name": "x", "value": "y", "domain": ".example.com"}]})
    )
    result = cli("auth", "import-state", "traceparts", str(state))
    assert result.exit_code == 1
    reloaded = CookieStore()
    assert "apollo_auth=keep" in reloaded.header_for_url("https://www.traceparts.com/")


def test_auth_set_traceparts_replaces_unified_store_cookies(cli) -> None:
    from stlhunt.session_store import CookieStore

    store = CookieStore()
    store.add("apollo_auth", "stale", ".traceparts.com")
    store.add("stale-extra", "old", ".traceparts.com")
    store.save()
    result = cli("auth", "set", "traceparts", "apollo_auth=new; aws-waf-token=waf")
    assert result.exit_code == 0, result.output
    reloaded = CookieStore()
    header = reloaded.header_for_url("https://www.traceparts.com/en/search")
    assert "apollo_auth=new" in header
    assert "aws-waf-token=waf" in header
    assert "stale-extra" not in header
