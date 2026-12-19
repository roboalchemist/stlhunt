"""Unit tests for stlhunt.sources.turbosquid (mocked HTTP only)."""

from __future__ import annotations

import json
import logging

import httpx
import pytest

from stlhunt.main import _parse_ref
from stlhunt.models import SourceName
from stlhunt.sources import OPEN_LIBRARY_SOURCES, SOURCES, get_source
from stlhunt.sources.turbosquid import (
    DEFAULT_PAGE_SIZE,
    MAX_PAGE_SIZE,
    SEARCH_URL,
    TurboSquidSource,
    looks_like_challenge,
    parse_turbosquid_detail,
    parse_turbosquid_search,
)

# ---------------------------------------------------------------------------
# HTML fixtures
# ---------------------------------------------------------------------------


def _card(
    item_id: str = "1382197",
    *,
    slug: str = "3d-character-meshes-rigged-base-1382197",
    title: str = "Base Meshes Character Starter Kit Rig",
    thumbnail: str | None = "https://p.turbosquid.com/ts-thumb/oS/thumb.jpg",
    formats: list[str] | None = None,
    extra_formats: int = 0,
    price_cents: int = 2700,
    badges: list[tuple[str, str]] | None = None,
    url: str | None = None,
    include_item_id: bool = True,
    include_title: bool = True,
    include_url: bool = True,
) -> str:
    formats = formats if formats is not None else ["Blender"]
    badges = badges if badges is not None else [("rigged", "Rigged")]
    href = url if url is not None else f"/3d-models/{slug}"
    id_attr = f' data-ts-id="{item_id}"' if include_item_id else ""
    title_attr = f' data-click-event-name-value="{title}"' if include_title else ""
    img_html = f'<picture><img alt="{title}" src="{thumbnail}"></picture>' if thumbnail else ""
    link_html = (
        f'<a href="{href}"{title_attr} data-click-event-sku-value="{item_id}">{img_html}</a>'
        if include_url
        else img_html
    )
    fmt_spans = "".join(
        f'<span class="text-brand-neutral-1000">{fmt}&nbsp;</span>' for fmt in formats
    )
    if extra_formats:
        fmt_spans += f'<span class="text-brand-neutral-600">[+{extra_formats}]</span>'
    badge_html = "".join(
        f'<span data-search-result-target="{key}">{label}</span>' for key, label in badges
    )
    price_html = (
        f'<div data-controller="pricing" data-pricing-price-value="{price_cents}">'
        f'<span data-pricing-target="productPrice">${price_cents // 100}</span></div>'
    )
    return (
        f'<div class="z-10 mt-2 flex flex-col justify-center" aria-label="{item_id}-{title}" '
        f'data-monitor="srp-result-item">'
        f'<div class="product_search_result" data-monitor="srp-result-card"{id_attr}>'
        f"{link_html}"
        f"{price_html}"
        f'<div class="footer">{title}</div>'
        f'<div class="formats font-inter">{fmt_spans}</div>'
        f'<div class="badges">{badge_html}</div>'
        f"</div></div>"
    )


def _page(cards: list[str], *, total_pages: int = 1) -> str:
    return (
        "<!DOCTYPE html><html><head><title>3D Models | TurboSquid</title></head><body>"
        f'<div data-monitor="srp-root" data-search-results-total-pages-value="{total_pages}">'
        f'<div class="search-grid">{"".join(cards)}</div>'
        "</div></body></html>"
    )


CHALLENGE_HTML = (
    '<html lang="en"><head><title>turbosquid.com</title>'
    '<style>#cmsg{animation: A 1.5s;}</style></head><body style="margin:0">'
    '<p id="cmsg">Please enable JS and disable any ad blocker</p>'
    "<script data-cfasync=\"false\">var dd={'rt':'i','cid':'abc'};</script>"
    "</body></html>"
)


def _detail_html(
    *,
    product: dict | None = None,
    extra_ld: list[dict] | None = None,
    og_image: str = "https://p.turbosquid.com/og.jpg",
) -> str:
    if product is None:
        product = {
            "@context": "https://schema.org",
            "@type": "Product",
            "@id": "https://www.turbosquid.com/3d-models/3d-character-meshes-rigged-base-1382197",
            "name": "3D Base Meshes Character Starter Kit  Rig",
            "sku": "1382197",
            "productID": "1382197",
            "brand": {"@type": "Brand", "name": "Menglow"},
            "category": [
                "collection",
                "characters > people > woman > cartoon woman",
            ],
            "keywords": "rigging, basemesh, rig, rigging, low-poly",
            "offers": {
                "@type": "Offer",
                "name": "Royalty Free Extended Uses",
                "price": "27.0",
                "priceCurrency": "USD",
                "url": "https://www.turbosquid.com/3d-models/3d-character-meshes-rigged-base-1382197",
            },
            "description": "<p>Includes&nbsp;23 character meshes &amp; rigs.</p>",
            "releaseDate": "2019-02-27",
            "image": [
                "https://p.turbosquid.com/ts-thumb/a.jpg",
                "https://p.turbosquid.com/ts-thumb/b.jpg",
                "/relative/c.jpg",
            ],
            "subjectOf": {
                "@type": "3DModel",
                "encoding": {
                    "@type": "MediaObject",
                    "encodingFormat": ["application/x-blender", "application/x-blender"],
                },
                "creator": {"@type": "Person", "name": "Menglow"},
                "additionalProperty": [
                    {"@type": "PropertyValue", "name": "Polygon Count", "value": "5000"},
                    {"@type": "PropertyValue", "name": "Vertex Count", "value": "2500"},
                    {"@type": "PropertyValue", "name": "Rigged", "value": True},
                    {"@type": "PropertyValue", "name": "Animated", "value": False},
                    {"@type": "PropertyValue", "name": "PBR", "value": False},
                ],
            },
            "isSimilarTo": [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "item": {
                        "@type": "Product",
                        "productID": "1597570",
                        "name": "3D model JOY Realistic Female",
                        "url": "https://www.turbosquid.com/3d-models/3d-model-joy-1597570",
                        "image": "https://p.turbosquid.com/joy.jpg",
                        "offers": {"@type": "Offer", "price": "49.0"},
                    },
                },
                {"@type": "ListItem", "position": 2, "item": None},
            ],
        }
    scripts = [product, *(extra_ld or [])]
    ld_html = "".join(
        f'<script type="application/ld+json">{json.dumps(script)}</script>' for script in scripts
    )
    return (
        "<!DOCTYPE html><html><head>"
        "<title>3D Character Meshes Rigged Base - TurboSquid 1382197</title>"
        f'<meta property="og:title" content="OG Title">'
        '<meta property="og:description" content="OG description">'
        f'<meta property="og:image" content="{og_image}">'
        f"</head><body>{ld_html}</body></html>"
    )


# ---------------------------------------------------------------------------
# Metadata / registry / page size
# ---------------------------------------------------------------------------


def test_registry_and_page_size() -> None:
    source = TurboSquidSource()
    assert source.name == SourceName.TURBOSQUID
    assert SourceName.TURBOSQUID.value == "turbosquid"
    assert SOURCES[SourceName.TURBOSQUID] is TurboSquidSource
    assert isinstance(get_source(SourceName.TURBOSQUID), TurboSquidSource)
    assert SourceName.TURBOSQUID not in OPEN_LIBRARY_SOURCES
    assert DEFAULT_PAGE_SIZE == 50
    assert MAX_PAGE_SIZE == 200
    assert source.default_page_size == 50
    assert source.max_page_size == 200


def test_resolve_limit_and_request_page_size() -> None:
    source = TurboSquidSource()
    assert source.resolve_limit(None) == 50
    assert source.resolve_limit(10) == 10
    assert source.request_page_size(None) == 50
    assert source.request_page_size(100) == 100
    assert source.request_page_size(250) == 200


def test_parse_ref_turbosquid() -> None:
    url = "https://www.turbosquid.com/3d-models/3d-model-joy-1597570"
    assert _parse_ref(url) == (SourceName.TURBOSQUID, url)
    assert _parse_ref(f"turbosquid:{url}") == (SourceName.TURBOSQUID, url)
    assert _parse_ref("turbosquid:1382197") == (SourceName.TURBOSQUID, "1382197")


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true() -> None:
    assert await TurboSquidSource().is_available() is True


# ---------------------------------------------------------------------------
# parse_turbosquid_search
# ---------------------------------------------------------------------------


def test_parse_search_cards_fields_dedupe_and_limit() -> None:
    html = _page(
        [
            _card(),
            _card(
                "1743426",
                slug="rainforest-collection-3d-1743426",
                title="Rainforest Collection",
                thumbnail="//p.turbosquid.com/rainforest.jpg",
                formats=["3ds Max"],
                extra_formats=5,
                price_cents=0,
                badges=[],
            ),
            _card(
                "1382197",
                slug="duplicate-variant-1382197",
                title="Duplicate Variant",
            ),
            _card(
                "1597570",
                slug="different-id-same-url-1597570",
                title="Same URL",
                url="/3d-models/3d-character-meshes-rigged-base-1382197",
            ),
            _card("555", title="", include_title=False),
            _card("666", include_url=False),
            _card(
                "777", title="Fallback Title", include_item_id=False, url="/3d-models/fallback-777"
            ),
        ]
    )
    results = parse_turbosquid_search(html)
    assert [r.id for r in results] == ["1382197", "1743426", "777"]
    assert all(r.source == SourceName.TURBOSQUID for r in results)

    first = results[0]
    assert first.title == "Base Meshes Character Starter Kit Rig"
    assert first.url == (
        "https://www.turbosquid.com/3d-models/3d-character-meshes-rigged-base-1382197"
    )
    assert first.thumbnail_url == "https://p.turbosquid.com/ts-thumb/oS/thumb.jpg"
    assert first.creator is None
    assert first.tags == ["Blender", "Rigged"]
    assert first.license is None
    assert first.likes == 0
    assert first.downloads == 0

    second = results[1]
    assert second.title == "Rainforest Collection"
    assert second.thumbnail_url == "https://p.turbosquid.com/rainforest.jpg"
    assert second.license == "Free"
    assert second.tags == ["3ds Max"]

    third = results[2]
    assert third.title == "Fallback Title"
    assert third.url == "https://www.turbosquid.com/3d-models/fallback-777"

    limited = parse_turbosquid_search(html, limit=1)
    assert [r.id for r in limited] == ["1382197"]


def test_parse_search_empty_and_challenge() -> None:
    assert parse_turbosquid_search("") == []
    assert parse_turbosquid_search(CHALLENGE_HTML) == []
    assert looks_like_challenge(CHALLENGE_HTML) is True
    assert looks_like_challenge(_page([])) is False


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_parses_and_caps_results(httpx_mock) -> None:
    html = _page(
        [
            _card("111", slug="one-111", title="One"),
            _card("222", slug="two-222", title="Two"),
            _card("333", slug="three-333", title="Three"),
        ]
    )
    httpx_mock.add_response(method="GET", status_code=200, text=html)

    results = await TurboSquidSource().search("  office chair ", limit=2)

    assert [r.id for r in results] == ["111", "222"]
    requests = httpx_mock.get_requests()
    assert len(requests) == 1
    url = requests[0].url
    assert f"{url.scheme}://{url.host}{url.path}" == SEARCH_URL
    assert url.params["keyword"] == "office chair"
    assert url.params["media_typeid"] == "2"
    assert url.params["size"] == "2"
    assert "page_num" not in url.params


@pytest.mark.asyncio
async def test_search_natural_page_size_uses_50(httpx_mock) -> None:
    html = _page([_card("111", slug="one-111", title="One")])
    httpx_mock.add_response(method="GET", status_code=200, text=html)

    results = await TurboSquidSource().search("benchy")
    assert [r.id for r in results] == ["111"]
    request = httpx_mock.get_requests()[0]
    assert request.url.params["size"] == "50"
    assert "page_num" not in request.url.params


@pytest.mark.asyncio
async def test_search_zero_limit_and_blank_query_make_no_request(httpx_mock) -> None:
    source = TurboSquidSource()
    assert await source.search("benchy", limit=0) == []
    assert await source.search("   ") == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_paginates_when_limit_exceeds_max_page_size(httpx_mock) -> None:
    page_one_cards = [
        _card(str(1000 + i), slug=f"model-{i}-{1000 + i}", title=f"Model {i}", badges=[])
        for i in range(200)
    ]
    page_two_cards = [
        _card(str(2000 + i), slug=f"model-{i}-{2000 + i}", title=f"More {i}", badges=[])
        for i in range(50)
    ]
    httpx_mock.add_response(method="GET", status_code=200, text=_page(page_one_cards))
    httpx_mock.add_response(method="GET", status_code=200, text=_page(page_two_cards))

    results = await TurboSquidSource().search("chair", limit=250)

    assert len(results) == 250
    assert results[0].id == "1000"
    assert results[-1].id == "2049"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[0].url.params["size"] == "200"
    assert "page_num" not in requests[0].url.params
    assert requests[1].url.params["size"] == "200"
    assert requests[1].url.params["page_num"] == "2"


@pytest.mark.asyncio
async def test_search_stops_on_short_page_when_limit_cannot_be_reached(httpx_mock) -> None:
    html = _page([_card("111", slug="one-111", title="One")])
    httpx_mock.add_response(method="GET", status_code=200, text=html)

    results = await TurboSquidSource().search("chair", limit=100)
    assert [r.id for r in results] == ["111"]
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_returns_accumulated_results_when_next_page_fails(httpx_mock, caplog) -> None:
    page_one_cards = [
        _card(str(1000 + i), slug=f"model-{i}-{1000 + i}", title=f"Model {i}", badges=[])
        for i in range(200)
    ]
    httpx_mock.add_response(method="GET", status_code=200, text=_page(page_one_cards))
    httpx_mock.add_response(method="GET", status_code=404, text="not found")

    with caplog.at_level(logging.WARNING):
        results = await TurboSquidSource().search("chair", limit=250)

    assert len(results) == 200
    assert "HTTP 404" in caplog.text


@pytest.mark.asyncio
async def test_search_http_403_returns_empty(httpx_mock, caplog) -> None:
    httpx_mock.add_response(method="GET", status_code=403, text="Forbidden")

    with caplog.at_level(logging.WARNING):
        results = await TurboSquidSource().search("benchy")

    assert results == []
    assert "blocked" in caplog.text.lower()
    assert "DataDome" in caplog.text


@pytest.mark.asyncio
async def test_search_http_404_returns_empty(httpx_mock, caplog) -> None:
    httpx_mock.add_response(method="GET", status_code=404, text="Not found")

    with caplog.at_level(logging.WARNING):
        results = await TurboSquidSource().search("benchy")

    assert results == []
    assert "HTTP 404" in caplog.text


@pytest.mark.asyncio
async def test_search_challenge_html_returns_empty(httpx_mock, caplog) -> None:
    httpx_mock.add_response(method="GET", status_code=200, text=CHALLENGE_HTML)

    with caplog.at_level(logging.WARNING):
        results = await TurboSquidSource().search("benchy")

    assert results == []
    assert "DataDome bot challenge" in caplog.text


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock, caplog) -> None:
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    with caplog.at_level(logging.WARNING):
        results = await TurboSquidSource().search("benchy")

    assert results == []
    assert "TurboSquid search failed" in caplog.text


# ---------------------------------------------------------------------------
# parse_turbosquid_detail / get
# ---------------------------------------------------------------------------


def test_parse_detail_json_ld() -> None:
    detail = parse_turbosquid_detail(
        _detail_html(),
        model_id="1382197",
        requested_url="https://www.turbosquid.com/3d-models/fallback-1382197",
    )
    assert detail.id == "1382197"
    assert detail.source == SourceName.TURBOSQUID
    assert detail.title == "3D Base Meshes Character Starter Kit Rig"
    assert detail.description == "Includes 23 character meshes & rigs."
    assert detail.url == (
        "https://www.turbosquid.com/3d-models/3d-character-meshes-rigged-base-1382197"
    )
    assert detail.thumbnail_url == "https://p.turbosquid.com/ts-thumb/a.jpg"
    assert detail.creator == "Menglow"
    assert detail.license == "Royalty Free Extended Uses"
    assert detail.created_at is not None
    assert detail.created_at.year == 2019
    assert detail.tags == ["rigging", "basemesh", "rig", "low-poly"]
    assert detail.categories == ["collection", "characters > people > woman > cartoon woman"]
    assert detail.softwares == ["Blender"]
    assert detail.images == [
        "https://p.turbosquid.com/ts-thumb/a.jpg",
        "https://p.turbosquid.com/ts-thumb/b.jpg",
        "https://www.turbosquid.com/relative/c.jpg",
    ]
    assert detail.files == []
    assert detail.comments == []
    assert detail.metadata["product_id"] == "1382197"
    assert detail.metadata["price"] == 27.0
    assert detail.metadata["currency"] == "USD"
    assert detail.metadata["polygons"] == "5000"
    assert detail.metadata["vertices"] == "2500"
    assert detail.metadata["rigged"] is True
    assert detail.metadata["animated"] is False
    assert detail.metadata["download_requires_account"] is True
    assert detail.related_models == [
        {
            "id": "1597570",
            "title": "3D model JOY Realistic Female",
            "url": "https://www.turbosquid.com/3d-models/3d-model-joy-1597570",
            "thumbnail_url": "https://p.turbosquid.com/joy.jpg",
            "price": 49.0,
        }
    ]


def test_parse_detail_free_and_fallbacks() -> None:
    product = {
        "@type": "Product",
        "productID": "42",
        "name": "Free Thing",
        "keywords": ["tag1", "tag2"],
        "offers": {"@type": "Offer", "price": 0, "priceCurrency": "USD"},
        "image": "https://p.turbosquid.com/free.jpg",
    }
    detail = parse_turbosquid_detail(
        _detail_html(product=product, extra_ld=[{"@type": "BreadcrumbList"}]),
        model_id="42",
        requested_url="https://www.turbosquid.com/3d-models/free-thing-42",
    )
    assert detail.id == "42"
    assert detail.title == "Free Thing"
    assert detail.license == "Free"
    assert detail.tags == ["tag1", "tag2"]
    assert detail.thumbnail_url == "https://p.turbosquid.com/free.jpg"
    assert detail.metadata["price"] == 0.0


def test_parse_detail_meta_fallback_without_json_ld() -> None:
    html = (
        "<html><head><title>Fallback Page Title</title>"
        '<meta property="og:title" content="OG Title">'
        '<meta property="og:description" content="OG description">'
        '<meta property="og:image" content="https://p.turbosquid.com/og.jpg">'
        "</head><body>no json-ld</body></html>"
    )
    detail = parse_turbosquid_detail(
        html,
        model_id="77",
        requested_url="https://www.turbosquid.com/3d-models/fallback-77",
    )
    assert detail.title == "OG Title"
    assert detail.description == "OG description"
    assert detail.thumbnail_url == "https://p.turbosquid.com/og.jpg"
    assert detail.images == ["https://p.turbosquid.com/og.jpg"]

    title_only = parse_turbosquid_detail(
        "<html><head><title>Only Title</title></head></html>",
        model_id="78",
        requested_url="https://www.turbosquid.com/3d-models/only-78",
    )
    assert title_only.title == "Only Title"

    with pytest.raises(ValueError, match="no model metadata"):
        parse_turbosquid_detail(
            "<html><body>empty</body></html>",
            model_id="79",
            requested_url="https://www.turbosquid.com/3d-models/empty-79",
        )


@pytest.mark.asyncio
async def test_get_by_url(httpx_mock) -> None:
    url = "https://www.turbosquid.com/3d-models/3d-character-meshes-rigged-base-1382197"
    httpx_mock.add_response(method="GET", url=url, status_code=200, text=_detail_html())

    detail = await TurboSquidSource().get(url)

    assert detail.id == "1382197"
    assert detail.creator == "Menglow"
    requests = httpx_mock.get_requests()
    assert len(requests) == 1
    assert str(requests[0].url) == url


@pytest.mark.asyncio
async def test_get_by_numeric_id_uses_fullpreview_url(httpx_mock) -> None:
    url = "https://www.turbosquid.com/FullPreview/Index.cfm/ID/1382197"
    httpx_mock.add_response(method="GET", url=url, status_code=200, text=_detail_html())

    detail = await TurboSquidSource().get("1382197")

    assert detail.id == "1382197"
    assert str(httpx_mock.get_requests()[0].url) == url


@pytest.mark.asyncio
async def test_get_accepts_path_forms(httpx_mock) -> None:
    path_url = "https://www.turbosquid.com/3d-models/one-111"
    httpx_mock.add_response(method="GET", url=path_url, status_code=200, text=_detail_html())
    detail = await TurboSquidSource().get("/3d-models/one-111")
    assert detail.id == "1382197"
    assert str(httpx_mock.get_requests()[-1].url) == path_url

    rel_url = "https://www.turbosquid.com/3d-models/two-222"
    httpx_mock.add_response(method="GET", url=rel_url, status_code=200, text=_detail_html())
    detail = await TurboSquidSource().get("3d-models/two-222")
    assert detail.id == "1382197"
    assert str(httpx_mock.get_requests()[-1].url) == rel_url


@pytest.mark.asyncio
async def test_get_invalid_refs_raise_without_request(httpx_mock) -> None:
    source = TurboSquidSource()
    with pytest.raises(ValueError, match="empty"):
        await source.get("")
    with pytest.raises(ValueError, match=r"not a turbosquid\.com URL"):
        await source.get("https://example.com/3d-models/model-1")
    with pytest.raises(ValueError, match="not a numeric product ID or model URL"):
        await source.get("some-slug-without-id")
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_get_errors_and_challenge(httpx_mock) -> None:
    source = TurboSquidSource()

    httpx_mock.add_response(method="GET", status_code=200, text=CHALLENGE_HTML)
    with pytest.raises(ValueError, match="DataDome bot challenge"):
        await source.get("1382197")

    httpx_mock.add_response(method="GET", status_code=403, text="Forbidden")
    with pytest.raises(ValueError, match="blocked \\(HTTP 403"):
        await source.get("1382197")

    httpx_mock.add_response(method="GET", status_code=404, text="Not found")
    with pytest.raises(ValueError, match="HTTP 404"):
        await source.get("1382197")

    httpx_mock.add_exception(httpx.ConnectError("boom"))
    with pytest.raises(ValueError, match="failed"):
        await source.get("1382197")

    httpx_mock.add_response(method="GET", status_code=200, text="<html>empty</html>")
    with pytest.raises(ValueError, match="no model metadata"):
        await source.get("1382197")
