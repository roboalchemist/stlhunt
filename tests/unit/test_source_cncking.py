"""Unit tests for stlhunt.sources.cncking."""

from __future__ import annotations

import json

import httpx
import pytest

from stlhunt.main import _parse_ref
from stlhunt.models import ModelDetail, SourceName
from stlhunt.sources import SOURCES
from stlhunt.sources.cncking import (
    API_URL,
    BASE_URL,
    CNCKingSource,
    _format_price,
    _item_to_detail,
    _names,
    _normalize_model_id,
    _strip_html,
)

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


PRODUCT_ONE = {
    "id": 18690,
    "name": "Box One Arrow Shape (0109) &amp; More",
    "slug": "box-one-arrow-shape-0109-2",
    "type": "simple",
    "permalink": f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/",
    "short_description": "<p>Custom CNC-cut arrow shape.</p>",
    "description": "<p>Tell us what you&#8217;d like &amp; we&#8217;ll quote it.</p>",
    "images": [
        {
            "id": 1,
            "src": "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/109.jpg",
            "thumbnail": "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/109-300.jpg",
        },
        {
            "id": 2,
            "src": "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/110.jpg",
            "thumbnail": "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/110-300.jpg",
        },
    ],
    "prices": {
        "price": "12000",
        "regular_price": "15000",
        "sale_price": "12000",
        "currency_code": "CAD",
        "currency_minor_unit": 2,
    },
    "price_html": "<strong>$120.00</strong>",
    "on_sale": True,
    "is_purchasable": True,
    "is_in_stock": True,
    "average_rating": "4.5",
    "review_count": 3,
    "sku": "CK-0109",
    "categories": [
        {"id": 119, "name": "Arrows", "slug": "arrows"},
        {"id": 95, "name": "Shapes Library", "slug": "shapes-library"},
    ],
    "tags": [{"id": 5, "name": "arrow", "slug": "arrow"}],
}

PRODUCT_TWO = {
    "id": 18684,
    "name": "Box Two Arrow Shape (0110)",
    "slug": "box-two-arrow-shape-0110",
    "type": "simple",
    "permalink": f"{BASE_URL}/buy-online/box-two-arrow-shape-0110/",
    "short_description": "",
    "description": "<p>Second shape.</p>",
    "images": [],
    "prices": {
        "price": "0",
        "regular_price": "0",
        "sale_price": "0",
        "currency_code": "CAD",
        "currency_minor_unit": 2,
    },
    "price_html": "<strong>Contact 4 Quote</strong>",
    "on_sale": False,
    "is_purchasable": True,
    "is_in_stock": True,
    "average_rating": "0",
    "review_count": 0,
    "categories": [],
    "tags": [],
}


def _search_url(
    query: str, per_page: int = 9, page: int = 1, orderby: str = "title", order: str = "asc"
) -> str:
    return (
        f"{API_URL}?search={query}&per_page={per_page}&page={page}&orderby={orderby}&order={order}"
    )


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def test_strip_html_decodes_entities_and_preserves_breaks() -> None:
    assert _strip_html("<p>One &amp; two</p><p>Three &#8217;four&#8217;</p>") == (
        "One & two\nThree \u2019four\u2019"
    )
    assert _strip_html("") is None
    assert _strip_html(None) is None


def test_format_price_uses_minor_units() -> None:
    assert _format_price({"price": "12000", "currency_code": "CAD", "currency_minor_unit": 2}) == (
        "120.00 CAD"
    )
    assert _format_price({"price": "500", "currency_code": "CAD", "currency_minor_unit": 0}) == (
        "500 CAD"
    )
    assert _format_price({}) is None
    assert _format_price({"price": "bad", "currency_code": "CAD"}) == "bad CAD"


def test_names_normalizes_dicts_and_strings() -> None:
    assert _names([{"name": "Arrows"}, "Shapes Library", {"name": "Arrows"}, None]) == [
        "Arrows",
        "Shapes Library",
    ]
    assert _names("not-a-list") == []


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("18690", "18690"),
        ("cncking:18690", "18690"),
        ("box-one-arrow-shape-0109-2", "box-one-arrow-shape-0109-2"),
        (
            f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/",
            "box-one-arrow-shape-0109-2",
        ),
        (f"{BASE_URL}/?p=18690", "18690"),
        (f"{BASE_URL}/product/old-slug/", "old-slug"),
    ],
)
def test_normalize_model_id(raw: str, expected: str) -> None:
    assert _normalize_model_id(raw) == expected


def test_normalize_model_id_rejects_empty() -> None:
    with pytest.raises(ValueError):
        _normalize_model_id("  ")


def test_result_to_detail_requires_name() -> None:
    with pytest.raises(ValueError):
        _item_to_detail({"id": 1}, "1")


# ---------------------------------------------------------------------------
# Availability / page size / registry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true() -> None:
    assert await CNCKingSource().is_available() is True


def test_page_size_defaults_and_limits() -> None:
    source = CNCKingSource()
    assert source.default_page_size == 9
    assert source.max_page_size == 100
    assert source.resolve_limit(None) == 9
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 9
    assert source.request_page_size(5) == 5
    assert source.request_page_size(150) == 100


def test_registry_registers_cncking() -> None:
    assert SOURCES[SourceName.CNCKING] is CNCKingSource
    assert SourceName("cncking") is SourceName.CNCKING


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_maps_fields(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_search_url("box"),
        method="GET",
        json=[PRODUCT_ONE, PRODUCT_TWO],
    )

    results = await CNCKingSource().search("box")

    assert len(results) == 2
    first, second = results
    assert isinstance(first.source_id(), str)
    assert first.id == "18690"
    assert first.source == SourceName.CNCKING
    assert first.title == "Box One Arrow Shape (0109) & More"
    assert first.description == "Custom CNC-cut arrow shape."
    assert first.url == f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/"
    assert first.thumbnail_url == (
        "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/109-300.jpg"
    )
    assert first.creator is None
    assert first.tags == ["arrow"]
    assert first.source_id() == "cncking:18690"

    assert second.id == "18684"
    assert second.description == "Second shape."
    assert second.thumbnail_url is None
    assert second.tags == []


@pytest.mark.asyncio
async def test_search_uses_natural_page_size_when_limit_omitted(httpx_mock) -> None:
    httpx_mock.add_response(url=_search_url("robot"), method="GET", json=[])

    results = await CNCKingSource().search("robot")

    assert results == []
    params = httpx_mock.get_requests()[0].url.params
    assert params["per_page"] == "9"
    assert params["page"] == "1"
    assert params["search"] == "robot"


@pytest.mark.asyncio
async def test_search_limit_zero_makes_no_request(httpx_mock) -> None:
    assert await CNCKingSource().search("robot", limit=0) == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_explicit_limit_sets_page_size_and_slices(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_search_url("box", per_page=1),
        method="GET",
        json=[PRODUCT_ONE, PRODUCT_TWO],
    )

    results = await CNCKingSource().search("box", limit=1)

    assert len(results) == 1
    assert httpx_mock.get_requests()[0].url.params["per_page"] == "1"


@pytest.mark.asyncio
async def test_search_paginates_and_caps_page_size_at_100(httpx_mock) -> None:
    page_one = [
        {
            **PRODUCT_TWO,
            "id": i,
            "name": f"Model {i}",
            "permalink": f"{BASE_URL}/buy-online/model-{i}/",
        }
        for i in range(1, 101)
    ]
    page_two = [
        {
            **PRODUCT_TWO,
            "id": i,
            "name": f"Model {i}",
            "permalink": f"{BASE_URL}/buy-online/model-{i}/",
        }
        for i in range(101, 131)
    ]
    httpx_mock.add_response(
        url=_search_url("model", per_page=100, page=1),
        method="GET",
        json=page_one,
    )
    httpx_mock.add_response(
        url=_search_url("model", per_page=100, page=2),
        method="GET",
        json=page_two,
    )

    results = await CNCKingSource().search("model", limit=120)

    assert len(results) == 120
    assert results[-1].id == "120"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[0].url.params["per_page"] == "100"
    assert requests[1].url.params["page"] == "2"


@pytest.mark.asyncio
async def test_search_stops_when_page_short(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_search_url("model", per_page=100, page=1),
        method="GET",
        json=[PRODUCT_ONE],
    )

    results = await CNCKingSource().search("model", limit=150)

    assert len(results) == 1
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_skips_malformed_hits(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_search_url("mixed"),
        method="GET",
        json=[
            {"id": 1},
            {"name": "Missing id"},
            "not-a-dict",
            PRODUCT_TWO,
        ],
    )

    results = await CNCKingSource().search("mixed")

    assert [r.id for r in results] == ["18684"]


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(url=_search_url("unlikely"), method="GET", json=[])
    assert await CNCKingSource().search("unlikely") == []


@pytest.mark.asyncio
async def test_search_unexpected_shape_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=_search_url("robot"),
        method="GET",
        json={"code": "rest_invalid_param", "message": "bad"},
    )
    assert await CNCKingSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(url=_search_url("robot"), method="GET", status_code=403)
    assert await CNCKingSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_exception(httpx.ConnectError("boom"), url=_search_url("robot"))
    assert await CNCKingSource().search("robot") == []


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_by_numeric_id_parses_detail(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{API_URL}/18690",
        method="GET",
        content=json.dumps(PRODUCT_ONE).encode(),
        headers={"Content-Type": "application/json"},
    )

    detail = await CNCKingSource().get("18690")

    assert isinstance(detail, ModelDetail)
    assert detail.id == "18690"
    assert detail.source == SourceName.CNCKING
    assert detail.title == "Box One Arrow Shape (0109) & More"
    assert detail.url == f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/"
    assert detail.thumbnail_url == (
        "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/109-300.jpg"
    )
    assert detail.images == [
        "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/109.jpg",
        "https://i0.wp.com/cncking.com/wp-content/uploads/2016/10/110.jpg",
    ]
    assert detail.categories == ["Arrows", "Shapes Library"]
    assert detail.tags == ["arrow"]
    assert detail.files == []
    assert detail.description is not None
    assert "Tell us what you\u2019d like & we\u2019ll quote it." in detail.description
    assert "purchased or ordered from cncking.com" in detail.description
    assert detail.metadata["price"] == "120.00 CAD"
    assert detail.metadata["price_minor"] == "12000"
    assert detail.metadata["currency_code"] == "CAD"
    assert detail.metadata["price_html"] == "$120.00"
    assert detail.metadata["requires_purchase_for_downloads"] is True
    assert detail.metadata["review_count"] == 3


@pytest.mark.asyncio
async def test_get_by_slug_uses_slug_query(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{API_URL}?slug=box-two-arrow-shape-0110",
        method="GET",
        json=[PRODUCT_TWO],
    )

    detail = await CNCKingSource().get("box-two-arrow-shape-0110")

    assert detail.id == "18684"
    assert detail.title == "Box Two Arrow Shape (0110)"
    assert detail.metadata["price"] == "0.00 CAD"
    assert detail.metadata["price_html"] == "Contact 4 Quote"
    assert detail.description is not None
    assert detail.description.endswith("purchased or ordered from cncking.com)")


@pytest.mark.asyncio
async def test_get_accepts_product_url(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{API_URL}?slug=box-one-arrow-shape-0109-2",
        method="GET",
        json=[PRODUCT_ONE],
    )

    detail = await CNCKingSource().get(f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/")

    assert detail.id == "18690"


@pytest.mark.asyncio
async def test_get_missing_numeric_id_raises(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{API_URL}/99999999",
        method="GET",
        status_code=404,
        json={"code": "woocommerce_rest_product_invalid_id", "message": "Invalid product ID."},
    )

    with pytest.raises(ValueError, match="not found"):
        await CNCKingSource().get("99999999")


@pytest.mark.asyncio
async def test_get_missing_slug_raises(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{API_URL}?slug=missing",
        method="GET",
        json=[],
    )

    with pytest.raises(ValueError, match="not found"):
        await CNCKingSource().get("missing")


@pytest.mark.asyncio
async def test_get_http_error_raises(httpx_mock) -> None:
    httpx_mock.add_response(url=f"{API_URL}/123", method="GET", status_code=403)

    with pytest.raises(ValueError, match="failed"):
        await CNCKingSource().get("123")


@pytest.mark.asyncio
async def test_get_unexpected_shape_raises(httpx_mock) -> None:
    httpx_mock.add_response(url=f"{API_URL}/123", method="GET", json=["not", "a", "dict"])

    with pytest.raises(ValueError):
        await CNCKingSource().get("123")


# ---------------------------------------------------------------------------
# CLI ref parsing
# ---------------------------------------------------------------------------


def test_parse_ref_cncking_urls_and_ids() -> None:
    source, model_id = _parse_ref(f"{BASE_URL}/buy-online/box-one-arrow-shape-0109-2/")
    assert source is SourceName.CNCKING
    assert model_id == "box-one-arrow-shape-0109-2"

    source, model_id = _parse_ref(f"{BASE_URL}/?p=18690")
    assert source is SourceName.CNCKING
    assert model_id == "18690"

    source, model_id = _parse_ref("cncking:18690")
    assert source is SourceName.CNCKING
    assert model_id == "18690"
