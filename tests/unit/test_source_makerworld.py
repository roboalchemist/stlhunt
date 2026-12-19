"""Unit tests for stlhunt.sources.makerworld."""

from __future__ import annotations

import json

import httpx
import pytest

from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.makerworld import (
    DESIGN_URL,
    MakerworldSource,
    _model_url,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


SEARCH_RESPONSE = {
    "hits": [
        {
            "id": 2777068,
            "title": "Articulated Dragon",
            "description": "A fully articulated dragon model",
            "cover": "https://makerworld.bblmw.com/cover/dragon.jpg",
            "license": "Standard Digital File License",
            "tags": ["dragon", "articulated"],
            "createTime": "2024-02-19T08:13:03Z",
            "downloadCount": 2217,
            "likeCount": 1633,
            "designCreator": {"uid": 2184112201, "name": "DDDP"},
        },
        {
            "id": 1234567,
            "title": "Simple Vase",
            "description": None,
            "cover": None,
            "downloadCount": 100,
            "likeCount": 50,
            "designCreator": {"uid": 9999, "name": "maker42"},
        },
    ]
}

DESIGN_RESPONSE = {
    "id": 2777068,
    "title": "Articulated Dragon",
    "coverUrl": "https://makerworld.bblmw.com/cover/dragon.jpg",
    "summary": "<p>A fully articulated dragon model</p>",
    "summaryTranslated": "",
    "tags": ["dragon", "articulated", "print in place"],
    "license": "Standard Digital File License",
    "createTime": "2024-02-19T08:13:03Z",
    "categories": [
        {"id": 301, "name": "Hobby & DIY"},
        {"id": 302, "name": "Toys"},
    ],
    "downloadCount": 2217,
    "likeCount": 1633,
    "designCreator": {"uid": 2184112201, "name": "DDDP"},
    "instances": [{"id": 123, "profileId": "abc", "isDefault": True}],
    "modelId": "UScefa610fff8083",
}


# ---------------------------------------------------------------------------
# _model_url helper
# ---------------------------------------------------------------------------


class TestModelUrl:
    def test_integer_id(self) -> None:
        assert _model_url(2777068) == "https://makerworld.com/en/models/2777068"

    def test_string_id(self) -> None:
        assert _model_url("2777068") == "https://makerworld.com/en/models/2777068"


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true() -> None:
    """MakerworldSource is always available (no auth required)."""
    source = MakerworldSource()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock) -> None:
    """search() parses all API hits without dropping non-title-matching hits."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    results = await source.search("dragon", limit=10)

    assert len(results) == 2

    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "2777068"
    assert first.source == SourceName.MAKERWORLD
    assert first.title == "Articulated Dragon"
    assert first.description == "A fully articulated dragon model"
    assert first.url == "https://makerworld.com/en/models/2777068"
    assert first.thumbnail_url == "https://makerworld.bblmw.com/cover/dragon.jpg"
    assert first.creator == "DDDP"
    assert first.license == "Standard Digital File License"
    assert first.tags == ["dragon", "articulated"]
    assert first.likes == 1633
    assert first.downloads == 2217
    assert first.created_at is not None
    assert first.created_at.year == 2024

    # Second hit is retained even though its title doesn't contain "dragon".
    assert results[1].id == "1234567"
    assert results[1].title == "Simple Vase"


@pytest.mark.asyncio
async def test_search_does_not_filter_hits_by_title(httpx_mock) -> None:
    """Hits returned by the API keyword search are never dropped by title."""
    hits = [{"id": i, "title": f"Wall shelf organizer {i}", "cover": None} for i in range(6)]
    # Append a hit whose title happens to contain the query.
    hits.append({"id": 99, "title": "Mount bracket", "cover": None})
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes({"hits": hits}),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    results = await source.search("mount", limit=5)
    assert len(results) == 5
    assert [r.id for r in results] == ["0", "1", "2", "3", "4"]

    # Omitting an explicit limit requests/returns the natural page size.
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes({"hits": hits}),
        headers={"Content-Type": "application/json"},
    )
    all_results = await source.search("mount")
    assert len(all_results) == 7


@pytest.mark.asyncio
async def test_search_returns_empty_on_no_hits(httpx_mock) -> None:
    """search() returns empty list when API returns no hits."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes({"hits": []}),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    results = await source.search("nonexistent_xyz_abc")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_http_error(httpx_mock) -> None:
    """search() returns [] on HTTP 403 (Cloudflare block) — graceful degradation.

    403 is not in the retry list (only 429 and 5xx are retried), so only
    one mock response is needed.
    """
    httpx_mock.add_response(
        method="GET",
        status_code=403,
        content=b"Forbidden",
    )

    source = MakerworldSource()
    results = await source.search("dragon")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_500(httpx_mock) -> None:
    """search() returns [] on server error (retries exhausted)."""
    for _ in range(3):
        httpx_mock.add_response(
            method="GET",
            status_code=500,
            content=b"Internal Server Error",
        )

    source = MakerworldSource()
    results = await source.search("dragon")
    assert results == []


@pytest.mark.asyncio
async def test_search_returns_empty_on_network_error(httpx_mock) -> None:
    """search() returns [] on connection failure."""
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    source = MakerworldSource()
    results = await source.search("dragon")
    assert results == []


@pytest.mark.asyncio
async def test_search_source_id_format(httpx_mock) -> None:
    """search() results expose the correct source_id() format."""
    httpx_mock.add_response(
        method="GET",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    results = await source.search("dragon")
    assert results[0].source_id() == "makerworld:2777068"


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock) -> None:
    """get() maps api.bambulab.com response to ModelDetail."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")

    assert isinstance(detail, ModelDetail)
    assert detail.id == "2777068"
    assert detail.source == SourceName.MAKERWORLD
    assert detail.title == "Articulated Dragon"
    assert detail.url == "https://makerworld.com/en/models/2777068"
    assert detail.thumbnail_url == "https://makerworld.bblmw.com/cover/dragon.jpg"
    assert detail.creator == "DDDP"
    assert detail.license == "Standard Digital File License"
    assert detail.likes == 1633
    assert detail.downloads == 2217


@pytest.mark.asyncio
async def test_get_files_empty(httpx_mock) -> None:
    """get() always returns empty files list — Bambu Lab account required."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")

    assert detail.files == []


@pytest.mark.asyncio
async def test_get_description_includes_download_note(httpx_mock) -> None:
    """get() appends download-requires-account note to description."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")

    assert detail.description is not None
    assert "Bambu Lab" in detail.description
    assert "A fully articulated dragon model" in detail.description


@pytest.mark.asyncio
async def test_get_maps_live_detail_fields(httpx_mock) -> None:
    """get() maps live coverUrl/summary/tags/license/createTime/categories."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    detail = await MakerworldSource().get("2777068")

    assert detail.thumbnail_url == "https://makerworld.bblmw.com/cover/dragon.jpg"
    assert detail.images == ["https://makerworld.bblmw.com/cover/dragon.jpg"]
    assert detail.description is not None
    assert "<p>A fully articulated dragon model</p>" in detail.description
    assert detail.tags == ["dragon", "articulated", "print in place"]
    assert detail.license == "Standard Digital File License"
    assert detail.created_at is not None
    assert detail.created_at.year == 2024
    assert detail.created_at.month == 2
    assert detail.categories == ["Hobby & DIY", "Toys"]


@pytest.mark.asyncio
async def test_get_images_populated_from_cover(httpx_mock) -> None:
    """get() populates images list from coverUrl field."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")

    assert len(detail.images) == 1
    assert detail.images[0] == "https://makerworld.bblmw.com/cover/dragon.jpg"


@pytest.mark.asyncio
async def test_get_raises_on_404(httpx_mock) -> None:
    """get() raises ValueError when the design is not found (404)."""
    url = DESIGN_URL.format(design_id="9999999")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=404,
        content=b"Not Found",
    )

    source = MakerworldSource()
    with pytest.raises(ValueError, match="not found"):
        await source.get("9999999")


@pytest.mark.asyncio
async def test_get_raises_on_http_error(httpx_mock) -> None:
    """get() raises ValueError on non-404 HTTP errors."""
    url = DESIGN_URL.format(design_id="2777068")
    for _ in range(3):
        httpx_mock.add_response(
            url=url,
            method="GET",
            status_code=500,
            content=b"Internal Server Error",
        )

    source = MakerworldSource()
    with pytest.raises(ValueError, match="Makerworld get"):
        await source.get("2777068")


@pytest.mark.asyncio
async def test_get_no_description(httpx_mock) -> None:
    """get() still includes the download note when summary/description are absent."""
    no_desc_response = {
        **DESIGN_RESPONSE,
        "summary": None,
        "summaryTranslated": None,
        "description": None,
    }
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(no_desc_response),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")

    assert detail.description is not None
    assert "Bambu Lab" in detail.description


@pytest.mark.asyncio
async def test_get_source_name(httpx_mock) -> None:
    """get() always returns source=SourceName.MAKERWORLD."""
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(DESIGN_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MakerworldSource()
    detail = await source.get("2777068")
    assert detail.source == SourceName.MAKERWORLD


@pytest.mark.asyncio
async def test_get_legacy_cover_and_description_fields(httpx_mock) -> None:
    """get() still accepts legacy cover/description keys for older payloads."""
    legacy = {
        "id": 2777068,
        "title": "Legacy",
        "description": "Legacy description",
        "cover": "https://example.com/legacy.jpg",
    }
    url = DESIGN_URL.format(design_id="2777068")
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes(legacy),
        headers={"Content-Type": "application/json"},
    )

    detail = await MakerworldSource().get("2777068")

    assert detail.thumbnail_url == "https://example.com/legacy.jpg"
    assert detail.description is not None
    assert "Legacy description" in detail.description


# ---------------------------------------------------------------------------
# Auth: cookie header sent when makerworld_session_cookie configured
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_sends_cookie_when_set(httpx_mock, monkeypatch) -> None:
    """Search includes the configured session Cookie header."""
    monkeypatch.setattr(
        "stlhunt.config._config_instance",
        type(
            "C",
            (),
            {
                "makerworld_session_cookie": "mw_session=abc123",
                "get_proxy_url": lambda self, for_source=None: None,
            },
        )(),
    )
    httpx_mock.add_response(json={"hits": []})
    await MakerworldSource().search("benchy", limit=5)
    request = httpx_mock.get_requests()[0]
    assert "mw_session=abc123" in request.headers.get("cookie", "")


@pytest.mark.asyncio
async def test_search_no_cookie_when_unset(httpx_mock, monkeypatch) -> None:
    """Search sends no Cookie header without makerworld_session_cookie."""
    monkeypatch.setattr(
        "stlhunt.config._config_instance",
        type(
            "C",
            (),
            {
                "makerworld_session_cookie": None,
                "get_proxy_url": lambda self, for_source=None: None,
            },
        )(),
    )
    httpx_mock.add_response(json={"hits": []})
    await MakerworldSource().search("benchy", limit=5)
    request = httpx_mock.get_requests()[0]
    assert "mw_session" not in request.headers.get("cookie", "")
