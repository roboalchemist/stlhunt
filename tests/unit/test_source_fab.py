"""Unit tests for the Fab.com source adapter."""

from __future__ import annotations

import re

import httpx
import pytest

from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.fab import (
    LISTING_URL,
    FabSource,
    _best_thumbnail,
    _normalize_model_id,
    _strip_html,
)

UID = "46b16a3b-6713-4553-bda1-913ee665c102"
UID2 = "e761d13f-a840-47a4-a807-314ff6fb2f9a"
DETAIL_URL = LISTING_URL.format(uid=UID)
SEARCH_PATTERN = re.compile(r"^https://www\.fab\.com/i/listings/search(?:\?.*)?$")


def _search_response() -> dict:
    return {
        "aggregations": None,
        "cursors": {"next": "bz0yNA==", "previous": None},
        "next": "https://www.fab.com/i/listings/search?cursor=bz0yNA%3D%3D&q=robot",
        "previous": None,
        "results": [
            {
                "uid": UID,
                "title": "Robot 4",
                "thumbnails": [
                    {
                        "images": [
                            {
                                "url": "https://media.fab.com/robot-small.jpg",
                                "width": 320,
                                "height": 180,
                            },
                            {
                                "url": "https://media.fab.com/robot-large.jpg",
                                "width": 1280,
                                "height": 720,
                            },
                        ],
                        "mediaUrl": "https://media.fab.com/robot-media.jpg",
                    }
                ],
                "user": {"sellerName": "cglib team"},
                "ratings": {"averageRating": 5.0, "total": 2},
                "tags": [
                    {"name": "Robot", "slug": "robot"},
                    {"name": "Mech", "slug": "mech"},
                ],
                "licenses": [{"name": "Personal"}, {"name": "Professional"}],
                "publishedAt": "2026-07-20T14:48:22.277206Z",
                "isFree": False,
                "listingType": "3d-model",
            },
            {
                "uid": UID2,
                "title": "Vase",
                "thumbnails": [],
                "user": {"sellerName": None},
                "ratings": {"averageRating": 0.0, "total": 0},
                "tags": [],
                "licenses": [],
                "isFree": True,
            },
        ],
    }


def _detail_response() -> dict:
    return {
        "uid": UID,
        "title": "Robot 4",
        "description": "<p>Low poly <b>robot</b> model.</p><p>Ready to use.</p>",
        "thumbnails": [
            {
                "images": [
                    {
                        "url": "https://media.fab.com/thumb-small.jpg",
                        "width": 320,
                        "height": 180,
                    },
                    {
                        "url": "https://media.fab.com/thumb-large.jpg",
                        "width": 1280,
                        "height": 720,
                    },
                ],
                "mediaUrl": "https://media.fab.com/thumb-media.jpg",
            }
        ],
        "medias": [
            {
                "images": [
                    {
                        "url": "https://media.fab.com/gallery1-small.jpg",
                        "width": 640,
                        "height": 360,
                    },
                    {
                        "url": "https://media.fab.com/gallery1-large.jpg",
                        "width": 1280,
                        "height": 720,
                    },
                ]
            },
            {
                "images": [
                    {
                        "url": "https://media.fab.com/gallery2.jpg",
                        "width": 960,
                        "height": 540,
                    }
                ]
            },
        ],
        "user": {"sellerName": "cglib team", "profileUrl": "https://www.fab.com/sellers/cglib"},
        "ratings": {"averageRating": 4.5, "total": 2},
        "averageRating": 4.5,
        "tags": [{"name": "Robot"}, {"name": "Mech"}, {"name": "Robot"}],
        "licenses": [{"name": "Personal"}, {"name": "Professional"}],
        "category": {"name": "Mechanical & Robots", "slug": "mechanical-robots"},
        "startingPrice": {"currencyCode": "USD", "price": 39.99},
        "isFree": False,
        "listingType": "3d-model",
        "productType": "3d-model",
        "publishedAt": "2026-07-20T14:48:22.277206Z",
        "assetFormats": [
            {
                "assetFormatType": {
                    "code": "stl",
                    "name": "STL",
                    "groupName": "3D Print Formats",
                    "extensions": ["stl"],
                }
            },
            {
                "assetFormatType": {
                    "code": "fbx",
                    "name": "FBX",
                    "groupName": "3D Exchange Formats",
                    "extensions": ["fbx"],
                }
            },
        ],
    }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def test_best_thumbnail_picks_largest_image() -> None:
    thumbs = _search_response()["results"][0]["thumbnails"]
    assert _best_thumbnail(thumbs) == "https://media.fab.com/robot-large.jpg"


def test_best_thumbnail_falls_back_to_media_url() -> None:
    thumbs = [{"images": [], "mediaUrl": "https://media.fab.com/media.jpg"}]
    assert _best_thumbnail(thumbs) == "https://media.fab.com/media.jpg"


def test_best_thumbnail_handles_empty_and_malformed() -> None:
    assert _best_thumbnail([]) is None
    assert _best_thumbnail(None) is None
    assert _best_thumbnail([{"images": [{"width": 10}]}]) is None


def test_strip_html() -> None:
    assert _strip_html("<p>Hello <b>world</b>.</p>") == "Hello world."
    assert _strip_html(None) is None
    assert _strip_html("") is None


def test_normalize_model_id_accepts_uid_ref_and_url() -> None:
    assert _normalize_model_id(UID) == UID
    assert _normalize_model_id(f"fab:{UID}") == UID
    assert _normalize_model_id(f"https://www.fab.com/listings/{UID}") == UID
    assert _normalize_model_id(f"https://www.fab.com/listings/{UID}?foo=bar") == UID


# ---------------------------------------------------------------------------
# Class metadata / availability
# ---------------------------------------------------------------------------


def test_source_metadata() -> None:
    source = FabSource()
    assert source.name == SourceName.FAB
    assert source.default_page_size == 24
    assert source.max_page_size == 24
    assert source.resolve_limit(None) == 24
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 24
    assert source.request_page_size(100) == 24
    assert source.request_page_size(10) == 10


@pytest.mark.asyncio
async def test_is_available_true() -> None:
    assert await FabSource().is_available() is True


# ---------------------------------------------------------------------------
# search()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_parses_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=SEARCH_PATTERN,
        method="GET",
        status_code=200,
        json=_search_response(),
    )

    results = await FabSource().search("robot")

    assert len(results) == 2
    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == UID
    assert first.source == SourceName.FAB
    assert first.title == "Robot 4"
    assert first.url == f"https://www.fab.com/listings/{UID}"
    assert first.thumbnail_url == "https://media.fab.com/robot-large.jpg"
    assert first.creator == "cglib team"
    assert first.license == "Personal, Professional"
    assert first.likes == 2
    assert first.downloads == 0
    assert first.tags == ["Robot", "Mech"]
    assert first.created_at is not None
    assert first.created_at.year == 2026
    assert first.source_id() == f"fab:{UID}"

    second = results[1]
    assert second.id == UID2
    assert second.thumbnail_url is None
    assert second.creator is None
    assert second.likes == 0
    assert second.tags == []

    request = httpx_mock.get_requests()[0]
    assert request.url.params["q"] == "robot"
    assert request.url.params["sort_by"] == "-relevance"


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json=_search_response())

    results = await FabSource().search("robot", limit=1)

    assert len(results) == 1
    assert results[0].id == UID


@pytest.mark.asyncio
async def test_search_zero_limit_skips_request(httpx_mock) -> None:
    results = await FabSource().search("robot", limit=0)
    assert results == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=SEARCH_PATTERN,
        method="GET",
        json={"results": [], "next": None, "cursors": {"next": None}},
    )

    results = await FabSource().search("nothing")

    assert results == []


@pytest.mark.asyncio
async def test_search_skips_malformed_listing(httpx_mock) -> None:
    response = _search_response()
    response["results"].insert(0, {"title": "Missing uid"})
    response["results"].append("not a dict")
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json=response)

    results = await FabSource().search("robot")

    assert [r.id for r in results] == [UID, UID2]


@pytest.mark.asyncio
async def test_search_unexpected_shape_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json={"results": "nope"})

    assert await FabSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_non_dict_response_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json=[])

    assert await FabSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", status_code=403, content=b"nope")

    assert await FabSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    assert await FabSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_follows_cursor_for_larger_limit(httpx_mock) -> None:
    next_url = "https://www.fab.com/i/listings/search?cursor=NEXT&q=robot&sort_by=-relevance"
    page1 = {
        "results": _search_response()["results"],
        "next": next_url,
        "cursors": {"next": "NEXT"},
    }
    page2 = {
        "results": [
            {
                "uid": "page2-uid",
                "title": "Page Two Robot",
                "thumbnails": [],
                "user": {"sellerName": "second"},
                "ratings": {"total": 1},
                "tags": [],
            }
        ],
        "next": None,
    }
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json=page1)
    httpx_mock.add_response(url=re.compile(r".*cursor=NEXT.*"), method="GET", json=page2)

    results = await FabSource().search("robot", limit=30)

    assert [r.id for r in results] == [UID, UID2, "page2-uid"]
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[1].url.params["cursor"] == "NEXT"


@pytest.mark.asyncio
async def test_search_second_page_error_keeps_first_page(httpx_mock) -> None:
    next_url = "https://www.fab.com/i/listings/search?cursor=NEXT&q=robot"
    page1 = {"results": _search_response()["results"], "next": next_url}
    httpx_mock.add_response(url=SEARCH_PATTERN, method="GET", json=page1)
    httpx_mock.add_response(
        url=re.compile(r".*cursor=NEXT.*"), method="GET", status_code=403, content=b"nope"
    )

    results = await FabSource().search("robot", limit=30)

    assert [r.id for r in results] == [UID, UID2]


# ---------------------------------------------------------------------------
# get()
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock) -> None:
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())

    detail = await FabSource().get(UID)

    assert isinstance(detail, ModelDetail)
    assert detail.id == UID
    assert detail.source == SourceName.FAB
    assert detail.title == "Robot 4"
    assert detail.url == f"https://www.fab.com/listings/{UID}"
    assert detail.thumbnail_url == "https://media.fab.com/thumb-large.jpg"
    assert detail.creator == "cglib team"
    assert detail.license == "Personal, Professional"
    assert detail.likes == 2
    assert detail.downloads == 0
    assert detail.tags == ["Robot", "Mech"]
    assert detail.categories == ["Mechanical & Robots"]
    assert detail.images == [
        "https://media.fab.com/gallery1-large.jpg",
        "https://media.fab.com/gallery2.jpg",
    ]
    assert detail.description is not None
    assert detail.description.startswith("Low poly robot model. Ready to use.")
    assert "Fab account" in detail.description
    assert detail.files == []
    assert detail.created_at is not None
    assert detail.metadata["listing_type"] == "3d-model"
    assert detail.metadata["product_type"] == "3d-model"
    assert detail.metadata["is_free"] is False
    assert detail.metadata["price"] == 39.99
    assert detail.metadata["average_rating"] == 4.5
    assert detail.metadata["review_count"] == 2
    assert detail.metadata["download_requires_account"] is True
    assert detail.metadata["asset_formats"] == [
        {"code": "stl", "name": "STL", "group": "3D Print Formats", "extensions": ["stl"]},
        {"code": "fbx", "name": "FBX", "group": "3D Exchange Formats", "extensions": ["fbx"]},
    ]
    assert detail.metadata["licenses"] == ["Personal", "Professional"]


@pytest.mark.asyncio
async def test_get_accepts_fab_ref(httpx_mock) -> None:
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())

    detail = await FabSource().get(f"fab:{UID}")

    assert detail.id == UID


@pytest.mark.asyncio
async def test_get_accepts_url(httpx_mock) -> None:
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=_detail_response())

    detail = await FabSource().get(f"https://www.fab.com/listings/{UID}")

    assert detail.id == UID


@pytest.mark.asyncio
async def test_get_free_listing_defaults(httpx_mock) -> None:
    response = {
        "uid": UID2,
        "title": "Free Vase",
        "startingPrice": {"price": 0.0},
        "licenses": [],
        "ratings": {},
        "thumbnails": [],
        "medias": [],
        "tags": [],
    }
    httpx_mock.add_response(url=LISTING_URL.format(uid=UID2), method="GET", json=response)

    detail = await FabSource().get(UID2)

    assert detail.thumbnail_url is None
    assert detail.images == []
    assert detail.description is not None and "Fab account" in detail.description
    assert detail.license is None
    assert detail.metadata["is_free"] is True
    assert detail.metadata["price"] == 0.0
    assert detail.metadata["average_rating"] is None


@pytest.mark.asyncio
async def test_get_not_found_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=DETAIL_URL, method="GET", status_code=404, json={"detail": "Not found."}
    )

    with pytest.raises(ValueError, match="not found"):
        await FabSource().get(UID)


@pytest.mark.asyncio
async def test_get_network_error_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("boom"))

    with pytest.raises(ValueError, match="failed"):
        await FabSource().get(UID)


@pytest.mark.asyncio
async def test_get_malformed_response_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(url=DETAIL_URL, method="GET", json=[])

    with pytest.raises(ValueError, match="unexpected response shape"):
        await FabSource().get(UID)


@pytest.mark.asyncio
async def test_get_empty_id_raises_value_error() -> None:
    with pytest.raises(ValueError, match="empty model id"):
        await FabSource().get("fab:")


# ---------------------------------------------------------------------------
# CLI integration bits
# ---------------------------------------------------------------------------


def test_parse_ref_fab_url() -> None:
    from stlhunt.main import _parse_ref

    source, mid = _parse_ref(f"https://www.fab.com/listings/{UID}")
    assert source == SourceName.FAB
    assert mid == UID
