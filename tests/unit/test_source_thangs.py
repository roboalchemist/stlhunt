"""Unit tests for stlhunt.sources.thangs."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources.thangs import (
    DETAIL_URL,
    SEARCH_URL,
    ThangsSource,
    _detect_format,
    _result_to_search_result,
)

# Match any GET request to the Thangs search endpoint (ignores query params).
_SEARCH_URL_RE = re.compile(re.escape(SEARCH_URL))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


_ITEM_THANGS = {
    "modelId": "842873",
    "domain": "Thangs",
    "ownerUsername": "3dpprofessor",
    "name": "Robot Poker Modular Playing Card Robots",
    "thumbnailUrl": "https://storage.googleapis.com/thumb/842873.jpg",
    "modelPageUrl": "https://thangs.com/m/842873",
    "downloadUrl": "https://thangs.com/api/v2/models/842873/download-url",
    "fileTypes": ["STL"],
    "downloadCount": 10,
    "likesCount": 5,
    "visibility": "public",
    "tags": ["board game", "robot"],
}

_ITEM_EXTERNAL = {
    "modelId": "99999",
    "domain": "Thingiverse",
    "ownerUsername": "someone",
    "name": "External Model",
    "thumbnailUrl": "https://example.com/thumb.jpg",
    "modelPageUrl": "https://thingiverse.com/thing:99999",
    "downloadUrl": "",
    "fileTypes": ["STL"],
    "downloadCount": 0,
    "likesCount": 0,
    "visibility": "public",
    "tags": [],
}

SEARCH_RESPONSE = {
    "searchMetadata": {"totalResults": 2, "nResults": 2},
    "results": [_ITEM_THANGS, _ITEM_EXTERNAL],
}

EMPTY_SEARCH_RESPONSE = {
    "searchMetadata": {"totalResults": 0, "nResults": 0},
    "results": [],
}


_DETAIL_RESPONSE = {
    "id": "842873",
    "name": "Robot Poker Modular Playing Card Robots",
    "description": "A simple gear fidget toy.",
    "tags": ["board game", "robot"],
    "owner": {"id": 234635, "username": "3dpprofessor"},
    "updatingUser": "3dpprofessor",
    "license": "1eeaef17-3f87-45bb-9772-3c58e3564127/Keep Making 3D Design License v2.txt",
    "created": "2022-03-25T15:05:57.724Z",
    "likesCount": 5,
    "downloadCount": 10,
    "primary": "Robot Poker.stl",
    "image": "",
    "parts": [
        {
            "name": "Robot Poker.stl",
            "size": 3149684,
            "filename": "uuid/Robot Poker.stl",
            "isPrimary": True,
            "thumbnailUrl": "https://storage.googleapis.com/thangs-thumbnails/production/842873.png",
        }
    ],
    "attachments": [
        {
            "attachmentType": "image",
            "imageUrl": "https://storage.googleapis.com/thangs-public/uploads/attachment1.jpg",
        },
        {
            "attachmentType": "image",
            "imageUrl": "https://storage.googleapis.com/thangs-public/uploads/attachment2.jpg",
        },
    ],
    "v3Categories": [],
}


# ---------------------------------------------------------------------------
# _detect_format
# ---------------------------------------------------------------------------


class TestDetectFormat:
    def test_stl(self) -> None:
        assert _detect_format("model.stl") == FileFormat.STL

    def test_stl_uppercase(self) -> None:
        assert _detect_format("MODEL.STL") == FileFormat.STL

    def test_obj(self) -> None:
        assert _detect_format("model.obj") == FileFormat.OBJ

    def test_step(self) -> None:
        assert _detect_format("design.step") == FileFormat.STEP

    def test_stp(self) -> None:
        assert _detect_format("design.stp") == FileFormat.STEP

    def test_three_mf(self) -> None:
        assert _detect_format("model.3mf") == FileFormat.THREE_MF

    def test_ply(self) -> None:
        assert _detect_format("scan.ply") == FileFormat.PLY

    def test_unknown(self) -> None:
        assert _detect_format("model.gcode") == FileFormat.OTHER


# ---------------------------------------------------------------------------
# _result_to_search_result
# ---------------------------------------------------------------------------


class TestResultToSearchResult:
    def test_thangs_domain_parsed(self) -> None:
        result = _result_to_search_result(_ITEM_THANGS)
        assert result is not None
        assert result.id == "842873"
        assert result.source == SourceName.THANGS
        assert result.title == "Robot Poker Modular Playing Card Robots"
        assert result.url == "https://thangs.com/m/842873"
        assert result.thumbnail_url == "https://storage.googleapis.com/thumb/842873.jpg"
        assert result.creator == "3dpprofessor"
        assert result.likes == 5
        assert result.downloads == 10
        assert result.tags == ["board game", "robot"]

    def test_external_domain_returns_none(self) -> None:
        result = _result_to_search_result(_ITEM_EXTERNAL)
        assert result is None

    def test_missing_domain_returns_none(self) -> None:
        item = {**_ITEM_THANGS, "domain": "SomeOtherSite"}
        result = _result_to_search_result(item)
        assert result is None

    def test_missing_tags_defaults_to_empty(self) -> None:
        item = {**_ITEM_THANGS, "tags": None}
        result = _result_to_search_result(item)
        assert result is not None
        assert result.tags == []

    def test_missing_thumbnail_is_none(self) -> None:
        item = {**_ITEM_THANGS, "thumbnailUrl": None}
        result = _result_to_search_result(item)
        assert result is not None
        assert result.thumbnail_url is None

    def test_fallback_url_when_no_model_page_url(self) -> None:
        item = {**_ITEM_THANGS, "modelPageUrl": None}
        result = _result_to_search_result(item)
        assert result is not None
        assert result.url == "https://thangs.com/m/842873"


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available() -> None:
    """ThangsSource is always available (no auth required)."""
    source = ThangsSource()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock) -> None:
    """search() parses a well-formed response and returns SearchResult objects."""
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    results = await source.search("robot poker", limit=10)

    # Only Thangs-domain result is returned (external one is filtered)
    assert len(results) == 1

    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "842873"
    assert first.source == SourceName.THANGS
    assert first.title == "Robot Poker Modular Playing Card Robots"
    assert first.url == "https://thangs.com/m/842873"
    assert first.thumbnail_url == "https://storage.googleapis.com/thumb/842873.jpg"
    assert first.creator == "3dpprofessor"
    assert first.likes == 5
    assert first.downloads == 10
    assert first.tags == ["board game", "robot"]


@pytest.mark.asyncio
async def test_search_domain_filtering(httpx_mock) -> None:
    """search() only returns results with domain == 'Thangs'."""
    response = {
        "searchMetadata": {"totalResults": 3, "nResults": 3},
        "results": [
            _ITEM_THANGS,
            _ITEM_EXTERNAL,
            {**_ITEM_THANGS, "modelId": "111111", "domain": "Cults3D"},
        ],
    }
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    results = await source.search("test")

    assert len(results) == 1
    assert results[0].id == "842873"


@pytest.mark.asyncio
async def test_search_no_results_returns_empty(httpx_mock) -> None:
    """search() returns [] when the API returns no results."""
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(EMPTY_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    results = await source.search("xyznonexistentquery")
    assert results == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    """search() returns [] on HTTP 500 (retried 3 times by HTTPClient)."""
    for _ in range(3):
        httpx_mock.add_response(
            method="GET",
            url=_SEARCH_URL_RE,
            status_code=500,
            content=b"Internal Server Error",
        )

    source = ThangsSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock) -> None:
    """search() returns [] on a connection failure."""
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    source = ThangsSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_malformed_response_returns_empty(httpx_mock) -> None:
    """search() returns [] if the response is missing the 'results' key."""
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes({"unexpected": "shape"}),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_source_id_format(httpx_mock) -> None:
    """search() results expose the correct source_id() format."""
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    results = await source.search("robot")
    assert results[0].source_id() == "thangs:842873"


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------

_DETAIL_URL_FOR_MODEL = re.compile(re.escape(f"{DETAIL_URL}/842873") + r"$")


@pytest.mark.asyncio
async def test_get_fetches_by_id_endpoint_and_maps_detail(httpx_mock) -> None:
    """get() calls /api/models/v2/{id} (not text search) and maps live fields."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes(_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    detail = await source.get("842873")

    request = httpx_mock.get_requests()[0]
    assert request.url.path == "/api/models/v2/842873"
    assert str(request.url).startswith(SEARCH_URL) is False

    assert isinstance(detail, ModelDetail)
    assert detail.id == "842873"
    assert detail.source == SourceName.THANGS
    assert detail.title == "Robot Poker Modular Playing Card Robots"
    assert detail.description == "A simple gear fidget toy."
    assert detail.url == "https://thangs.com/m/842873"
    assert detail.creator == "3dpprofessor"
    assert detail.license == "Keep Making 3D Design License v2"
    assert detail.likes == 5
    assert detail.downloads == 10
    assert detail.tags == ["board game", "robot"]
    assert detail.created_at is not None
    assert detail.created_at.year == 2022
    assert detail.thumbnail_url == (
        "https://storage.googleapis.com/thangs-thumbnails/production/842873.png"
    )


@pytest.mark.asyncio
async def test_get_images_from_primary_thumbnail_and_attachments(httpx_mock) -> None:
    """get() populates images with the primary part thumbnail plus attachments."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes(_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    detail = await source.get("842873")

    assert detail.images == [
        "https://storage.googleapis.com/thangs-thumbnails/production/842873.png",
        "https://storage.googleapis.com/thangs-public/uploads/attachment1.jpg",
        "https://storage.googleapis.com/thangs-public/uploads/attachment2.jpg",
    ]


@pytest.mark.asyncio
async def test_get_files_require_login_note(httpx_mock) -> None:
    """get() includes a SourceFile noting that download requires Thangs login."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes(_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    detail = await source.get("842873")

    assert len(detail.files) == 1
    f = detail.files[0]
    assert "requires Thangs login" in f.name
    assert f.name.startswith("model-842873.stl")
    assert f.url == "https://thangs.com/api/v2/models/842873/download-url"
    assert f.format == FileFormat.STL
    assert f.size_bytes == 3149684


@pytest.mark.asyncio
async def test_get_multi_part_uses_primary_part(httpx_mock) -> None:
    """Primary part determines default file extension and thumbnail."""
    response = {
        **_DETAIL_RESPONSE,
        "parts": [
            {
                "name": "secondary.stl",
                "size": 10,
                "isPrimary": False,
                "thumbnailUrl": "https://example.com/secondary.png",
            },
            {
                "name": "Assembly.3mf",
                "size": 20,
                "isPrimary": True,
                "thumbnailUrl": "https://example.com/primary.png",
            },
        ],
        "attachments": [],
    }
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    detail = await ThangsSource().get("842873")

    assert detail.thumbnail_url == "https://example.com/primary.png"
    assert detail.files[0].name.startswith("model-842873.3mf")
    assert detail.files[0].format == FileFormat.THREE_MF
    assert detail.files[0].size_bytes == 20


@pytest.mark.asyncio
async def test_get_not_found_raises(httpx_mock) -> None:
    """get() raises ValueError when the detail endpoint returns 404."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=404,
        content=b"Not Found",
    )

    source = ThangsSource()
    with pytest.raises(ValueError, match="not found"):
        await source.get("842873")


@pytest.mark.asyncio
async def test_get_missing_id_raises_not_found(httpx_mock) -> None:
    """A 200 response without an id is treated as not found."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes({"unexpected": "shape"}),
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    with pytest.raises(ValueError, match="not found"):
        await source.get("842873")


@pytest.mark.asyncio
async def test_get_non_dict_response_raises(httpx_mock) -> None:
    """A non-object JSON payload raises a ValueError about response shape."""
    httpx_mock.add_response(
        method="GET",
        url=_DETAIL_URL_FOR_MODEL,
        status_code=200,
        content=_json_bytes([]),  # type: ignore[arg-type]
        headers={"Content-Type": "application/json"},
    )

    source = ThangsSource()
    with pytest.raises(ValueError, match="unexpected response shape"):
        await source.get("842873")


@pytest.mark.asyncio
async def test_get_http_error_raises(httpx_mock) -> None:
    """get() raises ValueError on HTTP error (HTTPClient retries 5xx 3 times)."""
    for _ in range(3):
        httpx_mock.add_response(
            method="GET",
            url=_DETAIL_URL_FOR_MODEL,
            status_code=503,
            content=b"Service Unavailable",
        )

    source = ThangsSource()
    with pytest.raises(ValueError, match="Thangs get"):
        await source.get("842873")


@pytest.mark.asyncio
async def test_get_network_error_raises(httpx_mock) -> None:
    """get() converts connection failures to ValueError."""
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    source = ThangsSource()
    with pytest.raises(ValueError, match="Thangs get"):
        await source.get("842873")
