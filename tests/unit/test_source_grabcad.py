"""Unit tests for stlhunt.sources.grabcad."""

from __future__ import annotations

import json

import httpx
import pytest

from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.grabcad import (
    API_BASE,
    GrabCADSource,
    _extract_tags,
    _model_url,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


def _make_source(session_cookie: str | None = None) -> GrabCADSource:
    """Return a GrabCADSource with an optionally-set session cookie."""
    source = GrabCADSource.__new__(GrabCADSource)
    source.session_cookie = session_cookie
    return source


# ---------------------------------------------------------------------------
# Fixture data
# ---------------------------------------------------------------------------

SEARCH_RESPONSE = {
    "per_page": 24,
    "total_entries": 182,
    "models": [
        {
            "name": "Spur Gear Assembly",
            "cached_slug": "spur-gear-assembly-1",
            "preview_image": "https://grabcad.com/screenshots/pics/abc/card.jpg",
            "likes_count": 38,
            "downloads_count": 223,
            "created_at": "2025-12-03T14:25:09Z",
            "softwares": [{"name": "STEP / IGES"}, {"name": "SOLIDWORKS 2024"}],
            "author": {"name": "Vlad Mesa", "cached_slug": "vlad.mesa-1"},
        },
        {
            "name": "Simple Bracket",
            "cached_slug": "simple-bracket-2",
            "preview_image": None,
            "likes_count": 0,
            "downloads_count": 10,
            "created_at": "2025-10-01T00:00:00Z",
            "softwares": [],
            "author": {"name": "jane", "cached_slug": "jane-1"},
        },
    ],
}

DETAIL_RESPONSE = {
    "name": "Spur Gear Assembly",
    "cached_slug": "spur-gear-assembly-1",
    "preview_image": "https://grabcad.com/screenshots/pics/abc/card.jpg",
    "likes_count": 38,
    "downloads_count": 223,
    "raw_description": "A spur gear assembly for mechanical engineering study.",
    "archive_url": None,
    "contentfiles_count": 3,
    "softwares": [{"name": "STEP / IGES"}, {"name": "SOLIDWORKS 2024"}],
    "author": {"name": "Vlad Mesa", "cached_slug": "vlad.mesa-1"},
}

DETAIL_WITH_ARCHIVE = {
    **DETAIL_RESPONSE,
    "archive_url": "https://grabcad.com/library/spur-gear-assembly-1/archive",
}


# ---------------------------------------------------------------------------
# Helper functions
# ---------------------------------------------------------------------------


class TestModelUrl:
    def test_slug_produces_correct_url(self) -> None:
        assert _model_url("spur-gear-assembly-1") == (
            "https://grabcad.com/library/spur-gear-assembly-1"
        )


class TestExtractTags:
    def test_extracts_software_names(self) -> None:
        softwares = [{"name": "STEP / IGES"}, {"name": "SOLIDWORKS 2024"}]
        assert _extract_tags(softwares) == ["STEP / IGES", "SOLIDWORKS 2024"]

    def test_returns_empty_on_none(self) -> None:
        assert _extract_tags(None) == []

    def test_returns_empty_on_empty_list(self) -> None:
        assert _extract_tags([]) == []

    def test_skips_entries_without_name(self) -> None:
        softwares = [{"name": "STEP / IGES"}, {"other": "irrelevant"}]
        assert _extract_tags(softwares) == ["STEP / IGES"]


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true() -> None:
    """GrabCADSource is always available — no auth required for search."""
    source = _make_source()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock) -> None:
    """search() parses a well-formed response into SearchResult objects."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("gear", limit=10)

    assert len(results) == 2

    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "spur-gear-assembly-1"
    assert first.source == SourceName.GRABCAD
    assert first.title == "Spur Gear Assembly"
    assert first.url == "https://grabcad.com/library/spur-gear-assembly-1"
    assert first.thumbnail_url == "https://grabcad.com/screenshots/pics/abc/card.jpg"
    assert first.creator == "Vlad Mesa"
    assert first.likes == 38
    assert first.downloads == 223

    second = results[1]
    assert second.id == "simple-bracket-2"
    assert second.thumbnail_url is None
    assert second.creator == "jane"
    assert second.likes == 0


@pytest.mark.asyncio
async def test_search_field_mapping_complete(httpx_mock) -> None:
    """search() maps all expected fields correctly."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("gear")
    first = results[0]

    assert first.source == SourceName.GRABCAD
    assert first.source_id() == "grabcad:spur-gear-assembly-1"


@pytest.mark.asyncio
async def test_search_softwares_mapped_to_tags(httpx_mock) -> None:
    """search() maps softwares[].name array into tags."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("gear")
    first = results[0]

    assert "STEP / IGES" in first.tags
    assert "SOLIDWORKS 2024" in first.tags


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock) -> None:
    """search() returns at most *limit* results from the first page."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("gear", limit=1)
    assert len(results) == 1
    assert results[0].id == "spur-gear-assembly-1"


@pytest.mark.asyncio
async def test_search_returns_empty_on_no_models(httpx_mock) -> None:
    """search() returns [] when API returns an empty models list."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes({"per_page": 24, "total_entries": 0, "models": []}),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("xyznonexistent")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_503(httpx_mock) -> None:
    """search() returns [] on 503 Service Unavailable (retries exhausted)."""
    for _ in range(3):
        httpx_mock.add_response(
            method="GET",
            status_code=503,
            content=b"Service Unavailable",
        )

    source = _make_source()
    results = await source.search("gear")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_http_error(httpx_mock) -> None:
    """search() returns [] on HTTP 403 (non-retried error)."""
    httpx_mock.add_response(
        method="GET",
        status_code=403,
        content=b"Forbidden",
    )

    source = _make_source()
    results = await source.search("gear")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_network_error(httpx_mock) -> None:
    """search() returns [] on connection failure."""
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    source = _make_source()
    results = await source.search("gear")
    assert results == []


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_maps_detail_response(httpx_mock) -> None:
    """get() maps a detail response to a ModelDetail with correct fields."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    detail = await source.get("spur-gear-assembly-1")

    assert isinstance(detail, ModelDetail)
    assert detail.id == "spur-gear-assembly-1"
    assert detail.source == SourceName.GRABCAD
    assert detail.title == "Spur Gear Assembly"
    assert detail.url == "https://grabcad.com/library/spur-gear-assembly-1"
    assert detail.thumbnail_url == "https://grabcad.com/screenshots/pics/abc/card.jpg"
    assert detail.creator == "Vlad Mesa"
    assert detail.likes == 38
    assert detail.downloads == 223
    assert detail.description == "A spur gear assembly for mechanical engineering study."


@pytest.mark.asyncio
async def test_get_without_session_cookie_files_empty(httpx_mock) -> None:
    """get() returns files=[] when no session cookie is set (archive_url is null)."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),  # archive_url is None
        headers={"Content-Type": "application/json"},
    )

    source = _make_source(session_cookie=None)
    detail = await source.get("spur-gear-assembly-1")

    assert detail.files == []


@pytest.mark.asyncio
async def test_get_with_archive_url_files_has_one_entry(httpx_mock) -> None:
    """get() adds a single SourceFile when archive_url is present."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_WITH_ARCHIVE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source(session_cookie="my_session_token")
    detail = await source.get("spur-gear-assembly-1")

    assert len(detail.files) == 1
    sf = detail.files[0]
    assert isinstance(sf, SourceFile)
    assert sf.name == "archive.zip"
    assert sf.url == "https://grabcad.com/library/spur-gear-assembly-1/archive"
    assert sf.format == FileFormat.OTHER


@pytest.mark.asyncio
async def test_get_softwares_mapped_to_tags(httpx_mock) -> None:
    """get() maps softwares[].name into tags on detail response."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    detail = await source.get("spur-gear-assembly-1")

    assert "STEP / IGES" in detail.tags
    assert "SOLIDWORKS 2024" in detail.tags


@pytest.mark.asyncio
async def test_get_images_populated_from_preview(httpx_mock) -> None:
    """get() includes preview_image in images list."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    detail = await source.get("spur-gear-assembly-1")

    assert len(detail.images) == 1
    assert detail.images[0] == "https://grabcad.com/screenshots/pics/abc/card.jpg"


@pytest.mark.asyncio
async def test_get_raises_on_404(httpx_mock) -> None:
    """get() raises ValueError when the model is not found."""
    url = f"{API_BASE}/models/does-not-exist"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=404,
        content=b"Not Found",
    )

    source = _make_source()
    with pytest.raises(ValueError, match="not found"):
        await source.get("does-not-exist")


@pytest.mark.asyncio
async def test_get_raises_on_500(httpx_mock) -> None:
    """get() raises ValueError on 5xx server errors (retries exhausted)."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    for _ in range(3):
        httpx_mock.add_response(
            url=url,
            method="GET",
            status_code=500,
            content=b"Internal Server Error",
        )

    source = _make_source()
    with pytest.raises(ValueError, match="GrabCAD get"):
        await source.get("spur-gear-assembly-1")


@pytest.mark.asyncio
async def test_get_source_name(httpx_mock) -> None:
    """get() always returns source=SourceName.GRABCAD."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    detail = await source.get("spur-gear-assembly-1")
    assert detail.source == SourceName.GRABCAD


@pytest.mark.asyncio
async def test_get_source_id_format(httpx_mock) -> None:
    """ModelDetail.source_id() returns 'grabcad:<slug>'."""
    url = f"{API_BASE}/models/spur-gear-assembly-1"
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    detail = await source.get("spur-gear-assembly-1")
    assert detail.source_id() == "grabcad:spur-gear-assembly-1"
