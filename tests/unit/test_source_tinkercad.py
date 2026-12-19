"""Unit tests for stlhunt.sources.tinkercad (mocked HTTP only)."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import pytest

from stlhunt.main import _parse_ref
from stlhunt.models import SourceName
from stlhunt.sources import SOURCES, get_source
from stlhunt.sources.tinkercad import (
    BASE_URL,
    DEFAULT_PAGE_SIZE,
    DETAIL_URL,
    MAX_PAGE_SIZE,
    SEARCH_URL,
    USER_URL,
    TinkercadSource,
    _design_title,
    _fallback_thumbnail,
    _license_name,
    _normalize_model_id,
    _parse_datetime,
    _parse_tags,
    _thumbnail_data,
    _thumbnail_urls,
    _to_int,
)


def _design(
    design_id: str = "hHtnNBSEnc4",
    *,
    title: str = "Concealed Wall Hook",
    asm_description: str = "Printable flat wall hook.",
    screen_name: str | None = "ZDP189",
    tags: str = "hook,hardware,wall mount",
    likes: int = 89,
    copies: int = 1058,
    license_id: str = "0",
    thumbnail: object = None,
    include_thumbnail: bool = True,
    user_id: str = "gZrHtBpg1Rb",
) -> dict:
    if thumbnail is None:
        thumbnail = {
            "detailThumb": {"url": f"https://csg.tinkercad.com/things/{design_id}/t725.png?rev=1"},
            "filmstrip": {"url": f"https://csg.tinkercad.com/things/{design_id}/t300-15.png?rev=1"},
            "galleryThumb": {"url": ""},
        }
    record: dict = {
        "id": design_id,
        "user_id": user_id,
        "description": title,
        "asm_description": asm_description,
        "asm_tags": tags,
        "number_likes": likes,
        "copy_count": copies,
        "license_id": license_id,
        "btime": "1694511578126883000",
        "mtime": "1694515184799000000",
        "asm_type": "tinkercad",
        "number_comments": 3,
        "staff_fav": 1,
        "is_commercial": 1,
        "permission": "1",
        "default_image_id": "3ZYMy5RgtyF",
        "maxrev": "-1",
        "active": "-1",
    }
    if thumbnail is not None or include_thumbnail:
        record["thumbnail_json"] = thumbnail
    if screen_name is not None:
        record["screen_name"] = screen_name
    return record


def _search_payload(designs: list[dict], total: int | None = None) -> dict:
    return {
        "totalCount": len(designs) if total is None else total,
        "limit": 60,
        "offset": 0,
        "type": "tinkercad",
        "designs": designs,
    }


# ---------------------------------------------------------------------------
# Registry / page size / helpers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true() -> None:
    assert await TinkercadSource().is_available() is True


def test_registry_and_page_size() -> None:
    source = TinkercadSource()
    assert source.name == SourceName.TINKERCAD
    assert SourceName.TINKERCAD.value == "tinkercad"
    assert SOURCES[SourceName.TINKERCAD] is TinkercadSource
    assert isinstance(get_source(SourceName.TINKERCAD), TinkercadSource)
    assert DEFAULT_PAGE_SIZE == 60
    assert MAX_PAGE_SIZE == 60
    assert source.default_page_size == 60
    assert source.max_page_size == 60


def test_resolve_limit_and_request_page_size() -> None:
    source = TinkercadSource()
    assert source.resolve_limit(None) == 60
    assert source.resolve_limit(10) == 10
    assert source.resolve_limit(0) == 0
    assert source.request_page_size(None) == 60
    assert source.request_page_size(10) == 10
    assert source.request_page_size(100) == 60


def test_parse_ref_tinkercad_urls_and_ids() -> None:
    assert _parse_ref("tinkercad:hHtnNBSEnc4") == (SourceName.TINKERCAD, "hHtnNBSEnc4")
    assert _parse_ref("https://www.tinkercad.com/things/hHtnNBSEnc4-concealed-wall-hook") == (
        SourceName.TINKERCAD,
        "hHtnNBSEnc4",
    )
    assert _parse_ref("https://www.tinkercad.com/things/hHtnNBSEnc4/edit") == (
        SourceName.TINKERCAD,
        "hHtnNBSEnc4",
    )


def test_normalize_model_id() -> None:
    assert _normalize_model_id("hHtnNBSEnc4") == "hHtnNBSEnc4"
    assert _normalize_model_id("tinkercad:hHtnNBSEnc4") == "hHtnNBSEnc4"
    assert (
        _normalize_model_id("https://www.tinkercad.com/things/hHtnNBSEnc4-concealed-wall-hook")
        == "hHtnNBSEnc4"
    )
    with pytest.raises(ValueError):
        _normalize_model_id("  ")
    with pytest.raises(ValueError):
        _normalize_model_id("tinkercad:---")


def test_helpers_parse_tags_license_and_timestamp() -> None:
    assert _parse_tags("hook, hardware, wall mount, hook") == ["hook", "hardware", "wall mount"]
    assert _parse_tags(["a,b", "c", " a "]) == ["a", "b", "c"]
    assert _parse_tags("") == []
    assert _parse_tags(None) == []

    assert _license_name("0") == "CC BY-SA 3.0"
    assert _license_name(1002) == "Public Domain"
    assert _license_name("9999") is None
    assert _license_name(None) is None

    parsed = _parse_datetime("1694511578126883000")
    assert parsed == datetime(2023, 9, 12, 9, 39, 38, 126883, tzinfo=UTC)
    assert _parse_datetime("1694511578126883") is not None  # microseconds
    assert _parse_datetime("1694511578126") is not None  # milliseconds
    assert _parse_datetime("1694511578") is not None  # seconds
    assert _parse_datetime("-1") is None
    assert _parse_datetime("not-a-number") is None
    assert _parse_datetime(None) is None
    assert _parse_datetime("999999999999999999999999999999") is None


def test_helpers_to_int_thumbnail_and_title_fallbacks() -> None:
    assert _to_int("42") == 42
    assert _to_int("bad", default=7) == 7
    assert _to_int(None, default=3) == 3

    assert _thumbnail_data({"thumbnail_json": "not json"}) == {}
    assert _thumbnail_data({"thumbnail_json": "[1, 2]"}) == {}
    assert _thumbnail_data({"thumbnail_json": "{}"}) == {}

    design = {"id": "abc", "mtime": "-1", "active": "", "migrated_version": "0"}
    fallback = _fallback_thumbnail("abc", design, "t725.png")
    assert fallback is not None
    assert "rev=0" in fallback
    assert "v=0" in fallback

    urls = _thumbnail_urls(
        {
            "id": "abc",
            "thumbnail_json": {"detailThumb": {"url": ""}, "filmstrip": {"url": ""}},
        }
    )
    assert len(urls) == 2

    assert _design_title({"description": "", "title": "Fallback Title", "id": "abc"}) == (
        "Fallback Title"
    )
    assert _design_title({"id": "abc"}) == "abc"
    assert _design_title({"id": "abc"}, fallback="Model") == "Model"


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_maps_fields_and_uses_natural_page_size(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        json=_search_payload([_design()]),
    )

    results = await TinkercadSource().search("cat")

    assert len(results) == 1
    first = results[0]
    assert first.id == "hHtnNBSEnc4"
    assert first.source == SourceName.TINKERCAD
    assert first.title == "Concealed Wall Hook"
    assert first.description == "Printable flat wall hook."
    assert first.url == f"{BASE_URL}/things/hHtnNBSEnc4"
    assert first.thumbnail_url == "https://csg.tinkercad.com/things/hHtnNBSEnc4/t725.png?rev=1"
    assert first.creator == "ZDP189"
    assert first.license == "CC BY-SA 3.0"
    assert first.likes == 89
    assert first.downloads == 1058
    assert first.tags == ["hook", "hardware", "wall mount"]
    assert first.created_at == datetime(2023, 9, 12, 9, 39, 38, 126883, tzinfo=UTC)
    assert first.source_id() == "tinkercad:hHtnNBSEnc4"
    requests = httpx_mock.get_requests()
    assert len(requests) == 1
    assert requests[0].url.params["type"] == "tinkercad"


@pytest.mark.asyncio
async def test_search_empty_query_or_zero_limit_makes_no_request(httpx_mock) -> None:
    assert await TinkercadSource().search("   ") == []
    assert await TinkercadSource().search("cat", limit=0) == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_parses_string_thumbnail_json_and_skips_malformed(httpx_mock) -> None:
    good = _design(
        "goodId12345",
        title="String Thumb",
        thumbnail=json.dumps(
            {
                "detailThumb": {"url": "https://csg.tinkercad.com/things/good/t725.png"},
                "filmstrip": {"url": ""},
            }
        ),
    )
    bad = {"description": "No id"}
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=thumb",
        method="GET",
        json=_search_payload([bad, good]),
    )

    results = await TinkercadSource().search("thumb")

    assert len(results) == 1
    assert results[0].id == "goodId12345"
    assert results[0].thumbnail_url == "https://csg.tinkercad.com/things/good/t725.png"


@pytest.mark.asyncio
async def test_search_falls_back_to_csg_thumbnail(httpx_mock) -> None:
    design = _design("fallback1", include_thumbnail=False)
    design.pop("thumbnail_json", None)
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=hook",
        method="GET",
        json=_search_payload([design]),
    )

    results = await TinkercadSource().search("hook")

    assert len(results) == 1
    assert results[0].thumbnail_url is not None
    assert "csg.tinkercad.com/things/fallback1/t725.png" in results[0].thumbnail_url


@pytest.mark.asyncio
async def test_search_limit_slices_and_uses_requested_limit(httpx_mock) -> None:
    designs = [_design(f"id{i}") for i in range(5)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=2&type=tinkercad&q=cat",
        method="GET",
        json=_search_payload(designs, total=5),
    )

    results = await TinkercadSource().search("cat", limit=2)

    assert [r.id for r in results] == ["id0", "id1"]
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_paginates_when_limit_exceeds_page_size(httpx_mock) -> None:
    first_page = [_design(f"p1_{i}") for i in range(60)]
    second_page = [_design(f"p2_{i}") for i in range(10)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        json=_search_payload(first_page, total=70),
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=60&limit=60&type=tinkercad&q=cat",
        method="GET",
        json=_search_payload(second_page, total=70),
    )

    results = await TinkercadSource().search("cat", limit=70)

    assert len(results) == 70
    assert results[0].id == "p1_0"
    assert results[59].id == "p1_59"
    assert results[60].id == "p2_0"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[0].url.params["offset"] == "0"
    assert requests[1].url.params["offset"] == "60"


@pytest.mark.asyncio
async def test_search_stops_on_short_page(httpx_mock) -> None:
    page = [_design(f"id{i}") for i in range(3)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=rare",
        method="GET",
        json=_search_payload(page, total=100),
    )

    results = await TinkercadSource().search("rare")

    assert len(results) == 3
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=nothing",
        method="GET",
        json=_search_payload([]),
    )

    assert await TinkercadSource().search("nothing") == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        status_code=404,
        json={"message": "not found"},
    )

    assert await TinkercadSource().search("cat") == []


@pytest.mark.asyncio
async def test_search_invalid_json_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        text="not json",
    )

    assert await TinkercadSource().search("cat") == []


@pytest.mark.asyncio
async def test_search_non_dict_json_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        json=["not", "a", "dict"],
    )

    assert await TinkercadSource().search("cat") == []


@pytest.mark.asyncio
async def test_search_stops_when_total_reached(httpx_mock) -> None:
    page = [_design(f"id{i}") for i in range(60)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        json=_search_payload(page, total=60),
    )

    results = await TinkercadSource().search("cat", limit=100)

    assert len(results) == 60
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_unexpected_shape_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?offset=0&limit=60&type=tinkercad&q=cat",
        method="GET",
        json={"unexpected": True},
    )

    assert await TinkercadSource().search("cat") == []


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_parses_detail_and_author(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/hHtnNBSEnc4",
        method="GET",
        json=_design(thumbnail=json.dumps(_design()["thumbnail_json"])),
    )
    httpx_mock.add_response(
        url=f"{USER_URL}/gZrHtBpg1Rb",
        method="GET",
        json={"id": "gZrHtBpg1Rb", "screen_name": "ZDP189"},
    )

    detail = await TinkercadSource().get("hHtnNBSEnc4")

    assert detail.id == "hHtnNBSEnc4"
    assert detail.source == SourceName.TINKERCAD
    assert detail.title == "Concealed Wall Hook"
    assert detail.description == "Printable flat wall hook."
    assert detail.url == f"{BASE_URL}/things/hHtnNBSEnc4"
    assert detail.thumbnail_url == ("https://csg.tinkercad.com/things/hHtnNBSEnc4/t725.png?rev=1")
    assert detail.creator == "ZDP189"
    assert detail.license == "CC BY-SA 3.0"
    assert detail.likes == 89
    assert detail.downloads == 1058
    assert detail.tags == ["hook", "hardware", "wall mount"]
    assert detail.created_at == datetime(2023, 9, 12, 9, 39, 38, 126883, tzinfo=UTC)
    assert detail.files == []
    assert len(detail.images) == 2
    assert detail.metadata["user_id"] == "gZrHtBpg1Rb"
    assert detail.metadata["number_comments"] == 3
    assert detail.metadata["staff_fav"] is True
    assert "STL export" in detail.metadata["files_note"]


@pytest.mark.asyncio
async def test_get_accepts_url_and_tolerates_author_failure(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/hHtnNBSEnc4",
        method="GET",
        json=_design(screen_name=None),
    )
    httpx_mock.add_response(
        url=f"{USER_URL}/gZrHtBpg1Rb",
        method="GET",
        status_code=404,
        json={"message": "missing"},
    )

    detail = await TinkercadSource().get(
        "https://www.tinkercad.com/things/hHtnNBSEnc4-concealed-wall-hook"
    )

    assert detail.id == "hHtnNBSEnc4"
    assert detail.creator is None


@pytest.mark.asyncio
async def test_get_http_error_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/missing1234",
        method="GET",
        status_code=404,
        json={"message": "Not Found"},
    )

    with pytest.raises(ValueError, match="Tinkercad get"):
        await TinkercadSource().get("missing1234")


@pytest.mark.asyncio
async def test_get_invalid_json_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/badjson1234",
        method="GET",
        text="not json",
    )

    with pytest.raises(ValueError, match="Tinkercad get"):
        await TinkercadSource().get("badjson1234")


@pytest.mark.asyncio
async def test_get_unexpected_shape_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DETAIL_URL}/badshape123",
        method="GET",
        json=["not", "a", "dict"],
    )

    with pytest.raises(ValueError, match="unexpected response shape"):
        await TinkercadSource().get("badshape123")
