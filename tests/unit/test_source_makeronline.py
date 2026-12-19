"""Unit tests for stlhunt.sources.makeronline."""

from __future__ import annotations

import json
import re

import httpx
import pytest

from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.makeronline import (
    DETAIL_URL,
    SEARCH_URL,
    MakeronlineSource,
    _license_name,
    _model_url,
    _normalize_tags,
    _parse_datetime,
    _strip_html,
)

_DETAIL_URL_RE = re.compile(re.escape(DETAIL_URL))


# ---------------------------------------------------------------------------
# Helpers and fixtures
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


SEARCH_HIT = {
    "mold_id": 244335,
    "title": "robot",
    "mold_image": "https://cdn-acop.makeronline.com/asop/robot_thumbnail.jpg",
    "target_url": "https://www.makeronline.com/model/robot/244335.html",
    "like_num": 39,
    "download_num": 175,
    "license": 8,
    "user_name": "3DLiii",
    "created_time": "2025-11-04T15:07:59+08:00",
    "tags": ["robot", "toy"],
}

SEARCH_RESPONSE = {
    "code": 0,
    "message": "Successful operation",
    "data": {
        "sn": "123",
        "page": {"total": 1, "per_page": 20, "current_page": 1, "last_page": 1},
        "data": [SEARCH_HIT],
    },
}

DETAIL_RESPONSE = {
    "code": 0,
    "message": "Successful operation",
    "data": {
        "id": 244335,
        "title": "robot",
        "desc": "<p>This is decoration for your house.</p><p>Nice &amp; simple.</p>",
        "tags": ["robot", "decor", "robot"],
        "categories": [
            {"id": 37, "name": "Household", "level": 1},
            {"id": 38, "name": "Home Decor", "level": 2},
        ],
        "images": [
            {
                "url": "https://cdn-acop.makeronline.com/asop/robot.jpg",
                "thumbnail_url": "https://acop-prod.s3.amazonaws.com/robot.jpg",
                "is_main": 1,
            },
            {
                "url": "https://cdn-acop.makeronline.com/asop/robot2.jpg",
                "thumbnail_url": "https://acop-prod.s3.amazonaws.com/robot2.jpg",
                "is_main": 0,
            },
        ],
        "user_name": "3DLiii",
        "license": 7,
        "like_num": 39,
        "download_num": 175,
        "view_num": 2328,
        "collect_num": 51,
        "created_time": "2025-11-04T15:07:59+08:00",
        "print_type": "0",
        "print_types": [1],
        "print_profiles": [{"id": 142949, "title": "robot"}],
        "files": [],
    },
}


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_model_url_prefers_target_url(self) -> None:
        assert (
            _model_url("244335", "robot", "https://www.makeronline.com/model/robot/244335.html")
            == "https://www.makeronline.com/model/robot/244335.html"
        )

    def test_model_url_builds_from_title_slug(self) -> None:
        assert (
            _model_url("244335", "Vase - Modern Vase")
            == "https://www.makeronline.com/model/Vase-Modern-Vase/244335.html"
        )

    def test_model_url_without_title(self) -> None:
        assert _model_url("244335") == "https://www.makeronline.com/model/244335.html"

    def test_license_name_maps_ids_and_strings(self) -> None:
        assert _license_name(1) == "CC BY"
        assert _license_name("8") == "Standard Digital File License"
        assert _license_name(6) == "CC BY-NC-ND"
        assert _license_name("custom") == "custom"
        assert _license_name(None) is None
        assert _license_name("") is None
        assert _license_name(999) is None

    def test_strip_html(self) -> None:
        assert _strip_html("<p>Hello <b>world</b></p><p>Second</p>") == "Hello world\nSecond"
        assert _strip_html("<p>A &amp; B</p>") == "A & B"
        assert _strip_html("") is None
        assert _strip_html(None) is None

    def test_normalize_tags(self) -> None:
        assert _normalize_tags(["a", "b", "a", ""]) == ["a", "b"]
        assert _normalize_tags([{"name": "x"}, {"title": "y"}, {}]) == ["x", "y"]
        assert _normalize_tags(None) == []
        assert _normalize_tags("nope") == []

    def test_parse_datetime(self) -> None:
        assert _parse_datetime("2025-11-04T15:07:59+08:00") is not None
        assert _parse_datetime("2025-12-04 16:46:40") is not None
        assert _parse_datetime("2025-12-04 16:46") is not None
        assert _parse_datetime("not-a-date") is None
        assert _parse_datetime(None) is None


# ---------------------------------------------------------------------------
# Availability and page sizes
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true() -> None:
    source = MakeronlineSource()
    assert await source.is_available() is True


def test_page_sizes() -> None:
    source = MakeronlineSource()
    assert source.default_page_size == 20
    assert source.max_page_size == 50
    assert source.resolve_limit(None) == 20
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 20
    assert source.request_page_size(100) == 50


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_parses_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=SEARCH_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    results = await MakeronlineSource().search("robot", limit=10)

    assert len(results) == 1
    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "244335"
    assert first.source == SourceName.MAKERONLINE
    assert first.title == "robot"
    assert first.url == "https://www.makeronline.com/model/robot/244335.html"
    assert first.thumbnail_url == "https://cdn-acop.makeronline.com/asop/robot_thumbnail.jpg"
    assert first.creator == "3DLiii"
    assert first.likes == 39
    assert first.downloads == 175
    assert first.tags == ["robot", "toy"]
    assert first.license == "Standard Digital File License"
    assert first.created_at is not None
    assert first.created_at.year == 2025


@pytest.mark.asyncio
async def test_search_uses_natural_page_size_when_limit_omitted(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_URL, method="POST", json=SEARCH_RESPONSE)
    await MakeronlineSource().search("robot")
    request = httpx_mock.get_requests()[0]
    payload = json.loads(request.content)
    assert payload == {"keyword": "robot", "page": 1, "page_size": 20, "print_type": 0}
    assert request.headers["accept"].startswith("application/json")


@pytest.mark.asyncio
async def test_search_caps_request_page_size_at_server_max(httpx_mock) -> None:
    hits = [
        {
            "mold_id": i,
            "title": f"Model {i}",
            "mold_image": None,
            "target_url": f"https://www.makeronline.com/model/model-{i}/{i}.html",
            "like_num": 0,
            "download_num": 0,
            "license": 1,
            "user_name": None,
            "created_time": None,
        }
        for i in range(1, 60)
    ]
    response = {"code": 0, "data": {"data": hits}}
    httpx_mock.add_response(url=SEARCH_URL, method="POST", json=response)

    results = await MakeronlineSource().search("model", limit=100)

    assert len(results) == 50
    payload = json.loads(httpx_mock.get_requests()[0].content)
    assert payload["page_size"] == 50


@pytest.mark.asyncio
async def test_search_respects_smaller_limit_and_fallback_fields(httpx_mock) -> None:
    hits = [
        {
            "mold_id": 1,
            "title": "First",
            "mold_image": None,
            "like_num": None,
            "download_num": None,
            "license": None,
            "user_display_name": "fallback-creator",
            "created_time": None,
        },
        {
            "mold_id": 2,
            "title": "Second",
            "mold_image": "https://example.com/2.jpg",
            "show_user_name": "@second",
        },
    ]
    httpx_mock.add_response(url=SEARCH_URL, method="POST", json={"code": 0, "data": {"data": hits}})

    results = await MakeronlineSource().search("thing", limit=1)

    assert len(results) == 1
    assert results[0].id == "1"
    assert results[0].url == "https://www.makeronline.com/model/First/1.html"
    assert results[0].creator == "fallback-creator"
    assert results[0].thumbnail_url is None
    assert results[0].likes == 0
    assert results[0].downloads == 0
    assert results[0].license is None
    assert results[0].tags == []
    payload = json.loads(httpx_mock.get_requests()[0].content)
    assert payload["page_size"] == 1


@pytest.mark.asyncio
async def test_search_limit_zero_makes_no_request(httpx_mock) -> None:
    results = await MakeronlineSource().search("robot", limit=0)
    assert results == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_skips_malformed_hits(httpx_mock) -> None:
    hits = [
        {"title": "missing id"},
        "not-a-dict",
        {"mold_id": 7, "title": "Okay", "mold_image": "https://example.com/7.jpg"},
    ]
    httpx_mock.add_response(url=SEARCH_URL, method="POST", json={"code": 0, "data": {"data": hits}})

    results = await MakeronlineSource().search("okay")

    assert [r.id for r in results] == ["7"]


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=SEARCH_URL,
        method="POST",
        json={"code": 0, "data": {"page": {"total": 0}, "data": []}},
    )
    assert await MakeronlineSource().search("unlikely") == []


@pytest.mark.asyncio
async def test_search_api_error_code_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=SEARCH_URL,
        method="POST",
        json={"code": 11111, "message": "The print type must be an integer.", "data": {}},
    )
    assert await MakeronlineSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_unexpected_shape_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_URL, method="POST", json={"code": 0, "data": "nope"})
    assert await MakeronlineSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=SEARCH_URL, method="POST", status_code=403)
    assert await MakeronlineSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("boom"), url=SEARCH_URL)
    assert await MakeronlineSource().search("robot") == []


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_parses_model_detail(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_DETAIL_URL_RE,
        method="GET",
        status_code=200,
        content=_json_bytes(DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    detail = await MakeronlineSource().get("244335")

    assert isinstance(detail, ModelDetail)
    assert detail.id == "244335"
    assert detail.source == SourceName.MAKERONLINE
    assert detail.title == "robot"
    assert detail.url == "https://www.makeronline.com/model/robot/244335.html"
    assert detail.thumbnail_url == "https://cdn-acop.makeronline.com/asop/robot.jpg"
    assert detail.creator == "3DLiii"
    assert detail.likes == 39
    assert detail.downloads == 175
    assert detail.license == "CC0"
    assert detail.tags == ["robot", "decor"]
    assert detail.categories == ["Household", "Home Decor"]
    assert detail.images == [
        "https://cdn-acop.makeronline.com/asop/robot.jpg",
        "https://cdn-acop.makeronline.com/asop/robot2.jpg",
    ]
    assert detail.description is not None
    assert "This is decoration for your house." in detail.description
    assert "Nice & simple." in detail.description
    assert "Makeronline account" in detail.description
    assert detail.files == []
    assert detail.metadata["print_type"] == "0"
    assert detail.metadata["view_num"] == 2328
    assert detail.metadata["print_profiles"] == 1
    assert detail.metadata["requires_account_for_downloads"] is True
    assert httpx_mock.get_requests()[0].url.params["id"] == "244335"


@pytest.mark.asyncio
async def test_get_fallback_categories_and_images(httpx_mock) -> None:
    response = {
        "code": 0,
        "data": {
            "id": 9,
            "title": "Bracket",
            "desc": "",
            "tags": [],
            "category_nav": "Tools / Organizer",
            "images": ["https://example.com/a.jpg", {"thumbnail_url": "https://example.com/b.jpg"}],
            "license": 2,
            "like_num": None,
            "download_num": None,
            "user_display_name": "maker",
            "publish_time": "2025-12-04 16:46:40",
        },
    }
    httpx_mock.add_response(url=_DETAIL_URL_RE, method="GET", json=response)

    detail = await MakeronlineSource().get("9")

    assert detail.categories == ["Tools", "Organizer"]
    assert detail.images == ["https://example.com/a.jpg", "https://example.com/b.jpg"]
    assert detail.thumbnail_url == "https://example.com/a.jpg"
    assert detail.creator == "maker"
    assert detail.license == "CC BY-SA"
    assert detail.description is not None
    assert "Makeronline account" in detail.description
    assert detail.created_at is not None


@pytest.mark.asyncio
async def test_get_api_error_code_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_DETAIL_URL_RE,
        method="GET",
        json={"code": 1, "message": "The model does not exist or has been deleted.", "data": {}},
    )
    with pytest.raises(ValueError, match="unavailable"):
        await MakeronlineSource().get("999999")


@pytest.mark.asyncio
async def test_get_404_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(url=_DETAIL_URL_RE, method="GET", status_code=404)
    with pytest.raises(ValueError, match="not found"):
        await MakeronlineSource().get("404")


@pytest.mark.asyncio
async def test_get_http_error_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(url=_DETAIL_URL_RE, method="GET", status_code=403)
    with pytest.raises(ValueError, match="failed"):
        await MakeronlineSource().get("244335")


@pytest.mark.asyncio
async def test_get_unexpected_shape_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(url=_DETAIL_URL_RE, method="GET", json={"code": 0, "data": {}})
    with pytest.raises(ValueError, match="missing model data"):
        await MakeronlineSource().get("244335")


@pytest.mark.asyncio
async def test_get_non_dict_response_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(url=_DETAIL_URL_RE, method="GET", json=[])
    with pytest.raises(ValueError, match="unexpected response shape"):
        await MakeronlineSource().get("244335")


# ---------------------------------------------------------------------------
# URL parsing via CLI helper
# ---------------------------------------------------------------------------


def test_parse_ref_accepts_makeronline_url() -> None:
    from stlhunt.main import _parse_ref

    source, model_id = _parse_ref("https://www.makeronline.com/model/robot/244335.html")
    assert source == SourceName.MAKERONLINE
    assert model_id == "244335"

    source, model_id = _parse_ref("makeronline:12345")
    assert source == SourceName.MAKERONLINE
    assert model_id == "12345"
