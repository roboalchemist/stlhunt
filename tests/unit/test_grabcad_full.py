"""Tests for GrabCAD extended details, pagination, and authenticated downloads."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from typer.testing import CliRunner

from stlhunt.config import Config
from stlhunt.main import app
from stlhunt.models import ModelDetail, SourceName
from stlhunt.sources.grabcad import (
    API_BASE,
    GrabCADSource,
    _parse_comments,
    _parse_file_entries,
    _safe_extract_zip,
    _slug_from_id,
)

runner = CliRunner()


def _make_source(cookie: str | None = "session-token") -> GrabCADSource:
    src = GrabCADSource.__new__(GrabCADSource)
    src.session_cookie = cookie
    src._detail_cache = {}
    src._files_cache = {}
    return src


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _json_bytes(data: object) -> bytes:
    return json.dumps(data).encode()


def _search_model(i: int) -> dict:
    return {
        "name": f"Gear {i}",
        "cached_slug": f"gear-{i}",
        "preview_image": f"https://grabcad.com/screenshots/{i}.jpg",
        "likes_count": i,
        "downloads_count": i * 10,
        "softwares": [{"name": "STEP / IGES"}],
        "author": {"name": f"Maker {i}", "cached_slug": f"maker-{i}"},
    }


BASE_DETAIL = {
    "name": "Spur Gear Assembly",
    "cached_slug": "spur-gear-assembly-1",
    "preview_image": "https://grabcad.com/screenshots/card.jpg",
    "likes_count": 38,
    "downloads_count": 223,
    "comments_count": 2,
    "contentfiles_count": 2,
    "raw_description": "A spur gear assembly.",
    "archive_url": "https://grabcad.com/community/api/v1/models/spur-gear-assembly-1/files/download?cadid=zipsecure",
    "updated_at": "2026-12-16T19:45:20Z",
    "created_at": "2025-12-03T14:25:09Z",
    "author": {"name": "Vlad Mesa", "cached_slug": "vlad.mesa-1"},
    "softwares": [{"name": "STEP / IGES"}, {"name": "SOLIDWORKS 2024"}],
}

EXTENDED_DETAIL = {
    **BASE_DETAIL,
    "tags": [{"name": "gear"}, {"name": "mechanical"}],
    "categories": [{"name": "Power transmission"}],
    "comments": [
        {
            "id": 1,
            "parent_id": None,
            "created_at": "2026-12-11T00:58:13Z",
            "author": {"name": "jack hammer", "cached_slug": "jack.hammer-11"},
            "comment": [{"type": "text", "text": "<p>Nice model</p>"}],
            "replies": [
                {
                    "id": 2,
                    "parent_id": 1,
                    "created_at": "2026-12-11T01:00:00Z",
                    "author": {"name": "Vlad Mesa", "cached_slug": "vlad.mesa-1"},
                    "comment": [{"type": "text", "text": "<p>Thanks!</p>"}],
                    "replies": [],
                }
            ],
        }
    ],
    "likes": [{"name": "Maker"}],
    "member_models": [
        {
            "name": "Bevel Gear",
            "cached_slug": "bevel-gear-2",
            "preview_image": "https://grabcad.com/bevel.jpg",
        }
    ],
    "similar_models": [
        {"name": "Bevel Gear", "cached_slug": "bevel-gear-2"},
        {"name": "Spur Gear", "cached_slug": "spur-gear-3"},
    ],
    "can_like": True,
    "has_liked": False,
    "can_update": False,
    "can_report": True,
    "published": True,
    "is_tainted": False,
    "is_hidden": False,
}

FILES_RESPONSE = {
    "folder_path": [{"id": 1, "name": "Gear"}],
    "cached_slug": "spur-gear-assembly-1",
    "folders": [],
    "files": [
        {
            "id": 1,
            "name": "gear.step",
            "extension": "step",
            "system": "STEP / IGES",
            "download_url": f"{API_BASE}/models/spur-gear-assembly-1/files/download?cadid=stepsecure",
            "created_at": "2026-12-10T13:55:25Z",
            "is_viewable": True,
            "rendering_urls": {"original": "https://grabcad.com/thumb.png"},
        },
        {
            "id": 2,
            "name": "render.jpg",
            "extension": "jpg",
            "system": "Rendering",
            "download_url": f"{API_BASE}/models/spur-gear-assembly-1/files/download?cadid=imgsecure",
            "rendering_urls": {},
        },
    ],
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def test_slug_from_id_variants() -> None:
    assert _slug_from_id("spur-gear-1") == "spur-gear-1"
    assert _slug_from_id("grabcad:spur-gear-1") == "spur-gear-1"
    assert _slug_from_id("https://grabcad.com/library/spur-gear-1") == "spur-gear-1"
    assert _slug_from_id("https://grabcad.com/library/spur-gear-1?x=1") == "spur-gear-1"


def test_parse_comments_and_files() -> None:
    comments = _parse_comments(EXTENDED_DETAIL["comments"])
    assert comments[0]["author"] == "jack hammer"
    assert comments[0]["text"] == "Nice model"
    assert comments[0]["replies"][0]["author"] == "Vlad Mesa"
    assert comments[0]["replies"][0]["text"] == "Thanks!"
    files = _parse_file_entries(FILES_RESPONSE)
    assert [f["name"] for f in files] == ["gear.step", "render.jpg"]
    assert files[0]["extension"] == "step"
    assert files[0]["renderings"]["original"] == "https://grabcad.com/thumb.png"


# ---------------------------------------------------------------------------
# search pagination
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_paginates_beyond_page_size(httpx_mock) -> None:
    page1 = {
        "per_page": 100,
        "total_entries": 126,
        "models": [_search_model(i) for i in range(100)],
    }
    page2 = {
        "per_page": 100,
        "total_entries": 126,
        "models": [_search_model(i) for i in range(100, 126)],
    }
    httpx_mock.add_response(
        url=re.compile(rf"{re.escape(API_BASE)}/models\?q=gear&page=1&per_page=100&sort=popular"),
        content=_json_bytes(page1),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=re.compile(rf"{re.escape(API_BASE)}/models\?q=gear&page=2&per_page=100&sort=popular"),
        content=_json_bytes(page2),
        headers={"Content-Type": "application/json"},
    )
    results = await _make_source().search("gear", limit=126)
    assert len(results) == 126
    assert results[100].id == "gear-100"
    assert results[125].id == "gear-125"


# ---------------------------------------------------------------------------
# get extended details
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_extended_details_and_files(httpx_mock) -> None:
    slug = "spur-gear-assembly-1"
    httpx_mock.add_response(
        url=f"{API_BASE}/models/{slug}",
        content=_json_bytes(BASE_DETAIL),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=f"{API_BASE}/models/{slug}?extended=true",
        content=_json_bytes(EXTENDED_DETAIL),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=f"{API_BASE}/models/{slug}/files",
        content=_json_bytes(FILES_RESPONSE),
        headers={"Content-Type": "application/json"},
    )
    detail = await _make_source().get(slug)
    assert detail.id == slug
    assert detail.softwares == ["STEP / IGES", "SOLIDWORKS 2024"]
    assert detail.categories == ["Power transmission"]
    assert "gear" in detail.tags and "Power transmission" in detail.tags
    assert len(detail.comments) == 1
    assert detail.comments[0]["text"] == "Nice model"
    assert [r["id"] for r in detail.related_models] == ["bevel-gear-2", "spur-gear-3"]
    assert detail.metadata["archive_url"].endswith("cadid=zipsecure")
    assert [f["name"] for f in detail.metadata["files"]] == ["gear.step", "render.jpg"]
    assert len(detail.files) == 1
    assert detail.files[0].name == "archive.zip"


# ---------------------------------------------------------------------------
# download_files
# ---------------------------------------------------------------------------


def _detail_for_download(src: GrabCADSource, archive_url: str | None) -> ModelDetail:
    data = dict(BASE_DETAIL)
    data["archive_url"] = archive_url
    src._detail_cache["spur-gear-assembly-1"] = data
    return ModelDetail(
        id="spur-gear-assembly-1",
        source=SourceName.GRABCAD,
        title="Spur Gear Assembly",
        url="https://grabcad.com/library/spur-gear-assembly-1",
    )


@pytest.mark.asyncio
async def test_download_archive_resolves_wrapper_and_extracts(httpx_mock, tmp_path: Path) -> None:
    archive_wrapper = f"{API_BASE}/models/spur-gear-assembly-1/files/download?cadid=zipsecure"
    signed = "https://grabcad.com/cads/files/zipsecure/original.zip"
    httpx_mock.add_response(
        url=archive_wrapper,
        content=_json_bytes({"url": signed}),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=signed,
        content=_zip_bytes(
            {
                "gear.step": b"ISO-10303-21;",
                "render.jpg": b"jpgdata",
                "docs/readme.txt": b"readme",
            }
        ),
        headers={"Content-Type": "application/zip"},
    )
    src = _make_source()
    detail = _detail_for_download(src, archive_wrapper)
    paths = await src.download_files(detail, tmp_path / "out", include_images=False)
    names = sorted(p.relative_to(tmp_path / "out").as_posix() for p in paths)
    assert names == ["docs/readme.txt", "gear.step"]
    assert (tmp_path / "out" / "gear.step").read_bytes() == b"ISO-10303-21;"


@pytest.mark.asyncio
async def test_download_archive_images_only(httpx_mock, tmp_path: Path) -> None:
    archive_wrapper = f"{API_BASE}/models/spur-gear-assembly-1/files/download?cadid=zipsecure"
    signed = "https://grabcad.com/cads/files/zipsecure/original.zip"
    httpx_mock.add_response(
        url=archive_wrapper,
        content=_json_bytes({"url": signed}),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=signed,
        content=_zip_bytes({"gear.step": b"cad", "render.jpg": b"img"}),
    )
    src = _make_source()
    detail = _detail_for_download(src, archive_wrapper)
    paths = await src.download_files(detail, tmp_path, include_files=False)
    assert [p.name for p in paths] == ["render.jpg"]


@pytest.mark.asyncio
async def test_download_individual_files_when_no_archive(httpx_mock, tmp_path: Path) -> None:
    step_dl = f"{API_BASE}/models/spur-gear-assembly-1/files/download?cadid=stepsecure"
    httpx_mock.add_response(
        url=step_dl,
        content=_json_bytes({"url": "https://grabcad.com/cads/files/stepsecure/original.step"}),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://grabcad.com/cads/files/stepsecure/original.step",
        content=b"STEPDATA",
    )
    src = _make_source()
    src._files_cache["spur-gear-assembly-1"] = _parse_file_entries(FILES_RESPONSE)
    detail = _detail_for_download(src, None)
    src._detail_cache["spur-gear-assembly-1"]["archive_url"] = None
    paths = await src.download_files(detail, tmp_path, include_images=False)
    assert [p.name for p in paths] == ["gear.step"]
    assert paths[0].read_bytes() == b"STEPDATA"


@pytest.mark.asyncio
async def test_download_without_cookie_errors(tmp_path: Path) -> None:
    src = _make_source(None)
    detail = ModelDetail(
        id="x",
        source=SourceName.GRABCAD,
        title="x",
        url="https://grabcad.com/library/x",
    )
    with pytest.raises(RuntimeError, match=r"grabcad_login\.py"):
        await src.download_files(detail, tmp_path)


def test_extract_rejects_traversal(tmp_path: Path) -> None:
    bad = tmp_path / "bad.zip"
    bad.write_bytes(_zip_bytes({"../evil.step": b"x"}))
    with pytest.raises(ValueError, match="Unsafe path"):
        _safe_extract_zip(bad, tmp_path / "out")


# ---------------------------------------------------------------------------
# auth import-state / download CLI wiring
# ---------------------------------------------------------------------------


def test_auth_import_state_grabcad(cli, tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "_grabcad_session", "value": "abc123", "domain": ".grabcad.com"},
                    {"name": "XSRF-TOKEN", "value": "xsrf", "domain": ".grabcad.com"},
                ]
            }
        )
    )
    result = cli("auth", "import-state", "grabcad", str(state))
    assert result.exit_code == 0, result.output
    cfg = Config.load()
    assert cfg.grabcad_session_cookie == "abc123"


def test_auth_import_state_grabcad_missing_cookie(cli, tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps({"cookies": [{"name": "XSRF-TOKEN", "value": "x", "domain": ".grabcad.com"}]})
    )
    result = cli("auth", "import-state", "grabcad", str(state))
    assert result.exit_code == 1
    assert "_grabcad_session" in result.output


def test_download_cli_uses_grabcad_download_files(tmp_path: Path) -> None:
    detail = ModelDetail(
        id="spur-gear-assembly-1",
        source=SourceName.GRABCAD,
        title="Spur Gear Assembly",
        url="https://grabcad.com/library/spur-gear-assembly-1",
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)
    mock_source.download_files = AsyncMock(return_value=[tmp_path / "gear.step"])
    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            [
                "download",
                "grabcad:spur-gear-assembly-1",
                "--dest",
                str(tmp_path),
                "--no-images",
            ],
        )
    assert result.exit_code == 0, result.output
    mock_source.download_files.assert_awaited_once()
    args, kwargs = mock_source.download_files.call_args
    assert args[0] == detail
    assert kwargs["include_files"] is True
    assert kwargs["include_images"] is False


@pytest.mark.asyncio
async def test_fetch_files_recurses_into_folders(httpx_mock) -> None:
    slug = "nested-model-1"
    root = {
        "folders": [{"id": 77, "name": "CAD"}],
        "files": [{"id": 1, "name": "top.jpg", "extension": "jpg", "download_url": "u1"}],
    }
    folder = {
        "folders": [],
        "files": [
            {
                "id": 2,
                "name": "part.step",
                "extension": "step",
                "download_url": "u2",
            }
        ],
    }
    httpx_mock.add_response(
        url=f"{API_BASE}/models/{slug}/files",
        content=_json_bytes(root),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url=re.compile(rf"{re.escape(API_BASE)}/models/{slug}/files\?folder_id=77"),
        content=_json_bytes(folder),
        headers={"Content-Type": "application/json"},
    )
    files = await _make_source()._fetch_files(slug, {"User-Agent": "test"})
    assert [f["path"] for f in files] == ["top.jpg", "CAD/part.step"]
    assert files[1]["extension"] == "step"


@pytest.mark.asyncio
async def test_grabcad_http_headers_include_cookie_and_browser_fields(httpx_mock) -> None:
    httpx_mock.add_response(
        url=re.compile(rf"{re.escape(API_BASE)}/models\?.*"),
        content=_json_bytes({"models": [], "total_entries": 0}),
    )
    await _make_source("mycookie").search("gear")
    req = httpx_mock.get_requests()[0]
    assert req.headers["cookie"] == "_grabcad_session=mycookie"
    assert "Chrome" in req.headers["user-agent"]
    assert req.headers["accept-language"]
