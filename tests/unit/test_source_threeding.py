"""Unit tests for stlhunt.sources.threeding."""

from __future__ import annotations

import pytest

from stlhunt.main import _parse_ref
from stlhunt.models import SourceName
from stlhunt.sources import SOURCES
from stlhunt.sources.threeding import (
    BASE_URL,
    MODEL_URL,
    SEARCH_URL,
    ThreedingSource,
    _detail_path_for,
    _normalize_model_id,
    _parse_price_number,
    _parse_size_bytes,
)

# ---------------------------------------------------------------------------
# HTML fixture helpers
# ---------------------------------------------------------------------------


def _card(
    model_id: str,
    slug: str = "test-model",
    title: str = "Test Model",
    creator: str = "maker",
    thumb: str = "https://cdn.threeding.com/pi/aaaa/bottom.webp",
    top: str = "https://cdn.threeding.com/pi/bbbb/top.webp",
    price: str = "$4.76",
) -> str:
    return (
        '<div class="col-xxl-3 col-xl-3 col-md-4 col-xs-6">'
        '<div class="item">'
        f'<a href="/3d-model/{model_id}-{slug}">'
        '<div class="preview">'
        f'<img class="bottom" alt="{title}" src="{thumb}"/>'
        f'<img class="top" alt="{title}" src="{top}"/>'
        "</div>"
        "</a>"
        f'<a class="title" href="/3d-model/{model_id}-{slug}">{title}</a>'
        f"{creator}"
        f'<p class="price"> {price} </p>'
        "</div>"
        "</div>"
    )


def _search_html(cards: list[str]) -> str:
    return (
        "<!doctype html><html><head><title>All 3D Models - Threeding</title></head><body>"
        '<section class="models-listing"><div class="container"><div class="columns">'
        + "".join(cards)
        + "</div></div></section>"
        '<section class="wrapper-pagination"><ul class="pagination">'
        '<li class="page-item"><a class="page-link" href="/category/all?keyword=dragon&amp;page=2">2</a></li>'
        "</ul></section>"
        "</body></html>"
    )


DEFAULT_SEARCH_HTML = _search_html(
    [
        _card(
            "29068",
            "sun-dragon-stl-file-3d-printable-fantasy-dragon-figurine",
            title="Sun Dragon &amp; Friends",
            creator="alexandra",
            price="$4.76",
        ),
        _card(
            "28929",
            "wood-dragon",
            title="Wood Dragon",
            creator="mprint",
            thumb="/pi/cccc/bottom.webp",
            price="Free",
        ),
    ]
)

DETAIL_HTML = (
    """<!doctype html>
<html lang="en">
<head>
<title>Bear  3D Printing Model - Threeding</title>
<link rel="canonical" href="https://www.threeding.com/3d-model/24785-bear"/>
<meta property="og:title" content="Bear  3D Printing Model - Threeding" />
<meta property="og:image" content="https://cdn.threeding.com/pi/dVC2/og.webp" />
</head>
<body>
<section class="model-single">
  <ol class="breadcrumb">
    <li class="breadcrumb-item"><a href="https://www.threeding.com"><span itemprop="name">3D Models</span></a></li>
    <li class="breadcrumb-item"><a href="/category/other"><span itemprop="name">Other</span></a></li>
    <li class="breadcrumb-item active"><span itemprop="name">Bear</span></li>
  </ol>
  <div class="model-single-gallery-wrapper">
    <script>var __thr3dv = ["https:\\/\\/cdn.threeding.com\\/3dviewer\\/abc\\/model.3dvx"]</script>
    <div class="model-gallery">
      <div><div class="frame"><span class="helper">
        <img src="https://cdn.threeding.com/pi/dVC2/preview1.webp" alt="Bear - Model preview 1">
      </span></div></div>
      <div><div class="frame"><span class="helper">
        <img src="https://cdn.threeding.com/pi/dVC2/preview2.webp" alt="Bear - Model preview 2">
      </span></div></div>
    </div>
    <div class="model-gallery-navigation">
      <div><span><img src="https://cdn.threeding.com/pi/dVC2/thumb1.webp" alt="thumb"></span></div>
    </div>
  </div>
  <div class="col-xxl-4 col-xl-4">
    <h1 >Bear &amp; Cub</h1>
    <div id="seller-details">
      <div id="avatar-container"><div id="avatar-letter">o</div></div>
      <a href="/designer/openair">openair</a>
    </div>
    <div id="general-info"><div>ID: 24785</div></div>
    <div id="model-price">Free</div>
  </div>
  <div class="col-xxl-4 col-xl-4">
    <form id="add-to-cart-form">
      <label>License Type</label>
      <select class="form-control styled-select" name="license_id">
        <option value="1" data-price-before-tax="$70.00">Personal use license</option>
      </select>
    </form>
    <div class="model-single-details">
      <ul>
        <li><div id="texture">Texture: <b>No</b></div></li>
        <li><div id="multipart-model">Multipart model: <b>Yes</b></div></li>
        <li><div id="file-format">File format: <b>stl</b></div></li>
        <li><div id="file-size">File size: <b> 10.09 MB</b></div></li>
        <li><div id="upload-date">Upload date: <b>04/25/2025</b></div></li>
        <li><div id="last-update">Last update: <b>04/26/2025</b></div></li>
      </ul>
    </div>
  </div>
  <div class="col-xxl-6 col-xs-12">
    <div class="model-single-description">
      <div class="model-single-description-title">Description</div>
      <div >First line &amp; details<br />Second line</div>
    </div>
    <div class="model-single-tag">
      <div class="model-single-tag-title">Tags</div>
      <ul>
        <li><a href="/tag/bear">bear</a></li>
        <li><a href="/tag/bear-decor">bear decor</a></li>
        <li>bear 3d model</li>
      </ul>
    </div>
    <div class="report-this-design" data-model-id="24785">Report this design</div>
  </div>
</section>
<section class="model-seller-more"><div class="container">
  <h3>More models from <b>openair</b></h3>
</div></section>
<section class="models-listing">
  <div class="container"><div class="columns">
    """
    + _card("28904", "hut-forest", title="A hut in the forest", creator="openair", price="$0.00")
    + """
  </div></div>
</section>
</body></html>"""
)


# ---------------------------------------------------------------------------
# Availability / page size / registry / helpers
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true() -> None:
    assert await ThreedingSource().is_available() is True


def test_page_size_defaults_and_limits() -> None:
    source = ThreedingSource()
    assert source.default_page_size == 24
    assert source.max_page_size == 24
    assert source.resolve_limit(None) == 24
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 24
    assert source.request_page_size(5) == 5
    assert source.request_page_size(100) == 24


def test_registry_registers_threeding() -> None:
    assert SOURCES[SourceName.THREEDING] is ThreedingSource
    assert SourceName("threeding") is SourceName.THREEDING


def test_normalize_model_id_and_detail_path() -> None:
    assert _normalize_model_id("24785") == "24785"
    assert _normalize_model_id("threeding:24785") == "24785"
    assert _normalize_model_id("https://www.threeding.com/3d-model/24785-bear") == "24785-bear"
    assert (
        _normalize_model_id("https://www.threeding.com/3d-model/24785-bear?x=1#y") == "24785-bear"
    )
    assert _normalize_model_id("24785-bear") == "24785-bear"
    assert _detail_path_for("24785") == f"{MODEL_URL}/24785-model"
    assert _detail_path_for("31185-slug") == f"{MODEL_URL}/31185-slug"
    with pytest.raises(ValueError):
        _normalize_model_id("")
    with pytest.raises(ValueError):
        _normalize_model_id("threeding:")


def test_parse_size_and_price_helpers() -> None:
    assert _parse_size_bytes("10.09 MB") == int(10.09 * 1024**2)
    assert _parse_size_bytes("512 KB") == 512 * 1024
    assert _parse_size_bytes("not a size") is None
    assert _parse_size_bytes(None) is None
    assert _parse_price_number("Free") == 0.0
    assert _parse_price_number("$1,234.50") == 1234.5
    assert _parse_price_number("$70.00") == 70.0
    assert _parse_price_number("") is None
    assert _parse_price_number("N/A") is None


def test_parse_ref_threeding_url_and_id() -> None:
    assert _parse_ref("https://www.threeding.com/3d-model/24785-bear") == (
        SourceName.THREEDING,
        "24785",
    )
    assert _parse_ref("threeding:24785") == (SourceName.THREEDING, "24785")


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_maps_fields(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=dragon&page=1",
        method="GET",
        status_code=200,
        text=DEFAULT_SEARCH_HTML,
        headers={"Content-Type": "text/html"},
    )

    results = await ThreedingSource().search("dragon")

    assert len(results) == 2
    first, second = results
    assert first.id == "29068"
    assert first.source == SourceName.THREEDING
    assert first.title == "Sun Dragon & Friends"
    assert (
        first.url == f"{MODEL_URL}/29068-sun-dragon-stl-file-3d-printable-fantasy-dragon-figurine"
    )
    assert first.thumbnail_url == "https://cdn.threeding.com/pi/aaaa/bottom.webp"
    assert first.creator == "alexandra"
    assert first.likes == 0
    assert first.downloads == 0
    assert first.tags == []
    assert first.source_id() == "threeding:29068"

    assert second.id == "28929"
    assert second.title == "Wood Dragon"
    assert second.url == f"{MODEL_URL}/28929-wood-dragon"
    assert second.thumbnail_url == f"{BASE_URL}/pi/cccc/bottom.webp"
    assert second.creator == "mprint"


@pytest.mark.asyncio
async def test_search_thumbnail_fallback_and_img_alt_title(httpx_mock) -> None:
    card = (
        '<div class="item">'
        '<a href="/3d-model/42-fallback">'
        '<div class="preview"><img class="top" alt="Alt &amp; Title" src="/only.webp"/></div>'
        "</a>"
        '<p class="price">Free</p>'
        "</div>"
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=alt&page=1",
        text=_search_html([card]),
    )

    results = await ThreedingSource().search("alt")

    assert len(results) == 1
    assert results[0].id == "42"
    assert results[0].title == "Alt & Title"
    assert results[0].thumbnail_url == f"{BASE_URL}/only.webp"
    assert results[0].creator is None


@pytest.mark.asyncio
async def test_search_limit_slices_to_requested_count(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=dragon&page=1",
        text=DEFAULT_SEARCH_HTML,
    )

    results = await ThreedingSource().search("dragon", limit=1)

    assert len(results) == 1
    assert results[0].id == "29068"
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_zero_or_negative_limit_or_empty_query_no_request(httpx_mock) -> None:
    source = ThreedingSource()
    assert await source.search("dragon", limit=0) == []
    assert await source.search("dragon", limit=-3) == []
    assert await source.search("   ", limit=5) == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_paginates_when_limit_exceeds_page_size(httpx_mock) -> None:
    page1_cards = [_card(str(1000 + i), f"model-{i}", title=f"Model {i}") for i in range(24)]
    page2_cards = [_card(str(2000 + i), f"model-{i}", title=f"Model {24 + i}") for i in range(5)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=rc&page=1",
        text=_search_html(page1_cards),
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=rc&page=2",
        text=_search_html(page2_cards),
    )

    results = await ThreedingSource().search("rc", limit=29)

    assert len(results) == 29
    assert results[0].title == "Model 0"
    assert results[23].title == "Model 23"
    assert results[24].title == "Model 24"
    assert results[28].title == "Model 28"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[0].url.params["page"] == "1"
    assert requests[1].url.params["page"] == "2"
    assert requests[0].url.params["keyword"] == "rc"


@pytest.mark.asyncio
async def test_search_stops_on_short_page(httpx_mock) -> None:
    short_page = _search_html(
        [_card(str(1000 + i), f"model-{i}", title=f"Model {i}") for i in range(3)]
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=rare&page=1",
        text=short_page,
    )

    results = await ThreedingSource().search("rare", limit=50)

    assert len(results) == 3
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=nothing&page=1",
        text=_search_html([]),
    )

    results = await ThreedingSource().search("nothing")

    assert results == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=dragon&page=1",
        method="GET",
        status_code=404,
        text="not found",
    )

    results = await ThreedingSource().search("dragon")

    assert results == []


@pytest.mark.asyncio
async def test_search_skips_malformed_and_duplicate_cards(httpx_mock) -> None:
    html = _search_html(
        [
            '<div class="item"><div class="preview"></div></div>',
            _card("2", "valid", title="Valid"),
            _card("2", "valid", title="Duplicate"),
        ]
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=mixed&page=1",
        text=html,
    )

    results = await ThreedingSource().search("mixed")

    assert len(results) == 1
    assert results[0].id == "2"
    assert results[0].title == "Valid"


@pytest.mark.asyncio
async def test_search_partial_results_when_later_page_fails(httpx_mock) -> None:
    page1_cards = [_card(str(1000 + i), f"model-{i}", title=f"Model {i}") for i in range(24)]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=partial&page=1",
        text=_search_html(page1_cards),
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?keyword=partial&page=2",
        status_code=404,
        text="missing",
    )

    results = await ThreedingSource().search("partial", limit=48)

    assert len(results) == 24
    assert len(httpx_mock.get_requests()) == 2


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_numeric_id_requests_redirect_slug_and_parses_detail(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{MODEL_URL}/24785-model",
        method="GET",
        status_code=200,
        text=DETAIL_HTML,
        headers={"Content-Type": "text/html"},
    )

    detail = await ThreedingSource().get("24785")

    assert detail.id == "24785"
    assert detail.source == SourceName.THREEDING
    # First h1 on the fixture is "Bear & Cub"; the parser takes the first h1.
    assert detail.title == "Bear & Cub"  # only h1 in fixture
    assert detail.url == f"{MODEL_URL}/24785-bear"
    assert detail.creator == "openair"
    assert detail.likes == 0
    assert detail.downloads == 0
    assert detail.tags == ["bear", "bear decor", "bear 3d model"]
    assert detail.categories == ["Other"]
    assert detail.thumbnail_url == "https://cdn.threeding.com/pi/dVC2/og.webp"
    assert detail.images == [
        "https://cdn.threeding.com/pi/dVC2/preview1.webp",
        "https://cdn.threeding.com/pi/dVC2/preview2.webp",
        "https://cdn.threeding.com/pi/dVC2/og.webp",
    ]
    assert detail.license == "Personal use license"
    assert detail.created_at is not None
    assert detail.created_at.year == 2025
    assert detail.created_at.month == 4
    assert detail.created_at.day == 25
    assert detail.description is not None
    assert "First line & details\nSecond line" in detail.description
    assert "must be purchased" not in detail.description
    assert "signing in to a Threeding account" in detail.description
    assert detail.files == []
    assert detail.related_models == [
        {
            "id": "28904",
            "title": "A hut in the forest",
            "url": f"{MODEL_URL}/28904-hut-forest",
            "thumbnail_url": "https://cdn.threeding.com/pi/aaaa/bottom.webp",
            "creator": "openair",
        }
    ]
    assert detail.metadata["numeric_id"] == "24785"
    assert detail.metadata["price"] == "Free"
    assert detail.metadata["price_numeric"] == 0.0
    assert detail.metadata["price_currency"] == "USD"
    assert detail.metadata["license_type"] == "Personal use license"
    assert detail.metadata["file_format"] == "stl"
    assert detail.metadata["file_size"] == "10.09 MB"
    assert detail.metadata["file_size_bytes"] == int(10.09 * 1024**2)
    assert detail.metadata["texture"] is False
    assert detail.metadata["multipart"] is True
    assert detail.metadata["upload_date"] == "04/25/2025"
    assert detail.metadata["last_update"] == "04/26/2025"
    assert (
        detail.metadata["viewer_model_url"] == "https://cdn.threeding.com/3dviewer/abc/model.3dvx"
    )
    assert detail.metadata["files_require_login"] is True


@pytest.mark.asyncio
async def test_get_accepts_url_and_slug_without_redirect(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{MODEL_URL}/24785-bear",
        method="GET",
        status_code=200,
        text=DETAIL_HTML,
    )
    httpx_mock.add_response(
        url=f"{MODEL_URL}/31185-futuristic-car",
        method="GET",
        status_code=200,
        text=DETAIL_HTML,
    )

    from_url = await ThreedingSource().get("https://www.threeding.com/3d-model/24785-bear")
    from_slug = await ThreedingSource().get("31185-futuristic-car")

    assert from_url.id == "24785"
    assert from_url.url == f"{MODEL_URL}/24785-bear"
    assert from_slug.id == "24785"
    assert from_slug.url == f"{MODEL_URL}/24785-bear"
    requests = httpx_mock.get_requests()
    assert [str(req.url) for req in requests] == [
        f"{MODEL_URL}/24785-bear",
        f"{MODEL_URL}/31185-futuristic-car",
    ]


@pytest.mark.asyncio
async def test_get_minimal_page_uses_defaults(httpx_mock) -> None:
    html = (
        "<html><head>"
        '<meta property="og:title" content="Minimal Model | Threeding">'
        "</head><body>"
        "<h1>Minimal Model</h1>"
        '<div id="model-price">$70.00</div>'
        "</body></html>"
    )
    httpx_mock.add_response(url=f"{MODEL_URL}/99999-model", text=html)

    detail = await ThreedingSource().get("99999")

    assert detail.id == "99999"
    assert detail.title == "Minimal Model"
    assert detail.creator is None
    assert detail.license is None
    assert detail.likes == 0
    assert detail.tags == []
    assert detail.categories == []
    assert detail.images == []
    assert detail.thumbnail_url is None
    assert detail.created_at is None
    assert detail.description == (
        "(files require signing in to a Threeding account to download from threeding.com)"
    )
    assert detail.url == f"{MODEL_URL}/99999-model"
    assert detail.metadata["price"] == "$70.00"
    assert detail.metadata["price_numeric"] == 70.0
    assert detail.metadata["file_size_bytes"] is None
    assert detail.metadata["texture"] is False
    assert detail.metadata["multipart"] is False
    assert detail.metadata["viewer_model_url"] is None


@pytest.mark.asyncio
async def test_get_og_title_fallback_and_description_fallback(httpx_mock) -> None:
    html = (
        "<html><head>"
        '<meta property="og:title" content="Fallback &amp; Model - Threeding">'
        '<meta name="description" content="Meta fallback description">'
        "</head><body><div>no h1 here</div></body></html>"
    )
    httpx_mock.add_response(url=f"{MODEL_URL}/777-slug", text=html)

    detail = await ThreedingSource().get("777-slug")

    assert detail.title == "Fallback & Model"
    assert detail.description is not None
    assert detail.description.startswith("Meta fallback description")


@pytest.mark.asyncio
async def test_get_page_without_title_raises(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{MODEL_URL}/12345-model",
        text="<html><body><div>no title</div></body></html>",
    )

    with pytest.raises(ValueError, match="could not be parsed"):
        await ThreedingSource().get("12345")


@pytest.mark.asyncio
async def test_get_http_error_raises(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{MODEL_URL}/404-model",
        status_code=404,
        text="not found",
    )

    with pytest.raises(ValueError, match="HTTP 404"):
        await ThreedingSource().get("404")


@pytest.mark.asyncio
async def test_get_invalid_id_raises(httpx_mock) -> None:
    with pytest.raises(ValueError, match="Invalid Threeding model id"):
        await ThreedingSource().get("  ")
    assert httpx_mock.get_requests() == []
