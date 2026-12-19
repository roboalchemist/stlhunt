"""Unit tests for stlhunt.sources.youmagine."""

from __future__ import annotations

import uuid

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources import SOURCES
from stlhunt.sources.youmagine import (
    BASE_URL,
    DESIGN_URL,
    SEARCH_URL,
    YouMagineSource,
    _detect_format,
    _normalize_model_id,
    _parse_size_bytes,
)

# ---------------------------------------------------------------------------
# HTML fixture helpers
# ---------------------------------------------------------------------------

SLUG_ONE = "05962ad4-f646-4285-860d-a9b031af5ce5"
SLUG_TWO = "5373fb6c-d7e1-4535-b1dc-bb5f84676e41"


def _card(
    numeric: str,
    slug: str,
    title: str = "Test Model",
    creator: str = "maker",
    thumb: str = "https://youmagine.com/rails/active_storage/thumb.jpg",
    price: str | None = "$14.50",
    original_price: str | None = None,
    views: str = "123",
    comments: str = "4",
) -> str:
    price_html = ""
    if price:
        price_html = (
            f'<span class="text-2xl font-bold text-blue-500">{price}</span>'
            if original_price is None
            else (
                f'<span class="font-bold text-blue-900 text-2xl">{price}</span>'
                f'<span class="font-bold text-gray-500 line-through text-sm">{original_price}</span>'
            )
        )
    return (
        f'<turbo-frame id="design_{numeric}">'
        f'<div class="y-card relative" onclick="window.location=\'/designs/{slug}#top\'">'
        f'<div class="y-card-image-container">'
        f'<a class="y-card-image-link" href="/designs/{slug}#top">'
        f'<img class="w-full h-full object-cover" alt="{title}" src="{thumb}" />'
        f"</a>"
        f'<div class="y-card-creator-overlay"><div class="y-card-creator-info">'
        f'<img class="object-cover ring-1 ring-white rounded-full" src="/avatar.jpg" />'
        f'<p class="y-card-creator-text"> By '
        f'<a class="y-card-creator-name" href="/{creator}">{creator}</a></p>'
        f"</div></div></div>"
        f'<div class="y-card-content">'
        f'<a class="y-card-title-link" href="/designs/{slug}#top">'
        f'<h2 class="y-card-title"> {title} </h2></a>'
        f'<div class="y-card-price-section"><div class="y-card-price-wrapper">{price_html}</div>'
        f'<turbo-frame id="design_card_cart_widget_{numeric}"><a href="/users/sign_in">'
        f"cart</a></turbo-frame></div></div>"
        f'<div class="y-card-stats-overlay"><div class="y-card-stats">'
        f'<span class="y-card-stat-item"><span>{views}</span></span>'
        f'<span class="y-card-stat-item"><span>{comments}</span></span>'
        f"</div></div></div></turbo-frame>"
    )


def _search_html(cards: list[str]) -> str:
    return (
        "<!doctype html><html><head><title>YouMagine</title></head><body>"
        '<section class="search-results">' + "".join(cards) + "</section>"
        '<nav class="pagy nav"><a href="/search?query=robot&page=2">Next</a></nav>'
        "</body></html>"
    )


DEFAULT_SEARCH_HTML = _search_html(
    [
        _card(
            "45071",
            SLUG_ONE,
            title=(
                "MyRCCar Arduino Surface Radio for RC Car / Bike / Boat. "
                "&quot;BigBoy&quot; Multi Channel Radio Control System"
            ),
            creator="dlb5",
            price="$14.50",
        ),
        _card(
            "53306",
            SLUG_TWO,
            title="ESP32 4WD Robot Complete Kit - ESP-NOW Firmware &amp; 3D Chassis",
            creator="MOHAMAD Kannan816",
            thumb="/rails/active_storage/esp32.jpg",
            price="$8.00",
            original_price="$15.00",
            views="1,234",
        ),
    ]
)

DESIGN_HTML = """<!doctype html><html><head>
<meta property="og:title" content="MyRCCar BigBoy | YouMagine">
<meta property="og:description" content="Meta fallback description">
<meta property="og:image" content="https://youmagine.com/rails/active_storage/hero.jpg">
</head><body>
<div class="y-product-page-header">
  <h1 class="y-product-page-title">MyRCCar BigBoy &amp; Radio</h1>
  <span class="text-xs font-semibold text-gray-400 uppercase tracking-wide">RC Cars</span>
  <a href="/categories/cars?subcategories%5B%5D=Monster+Truck">Monster Truck</a>
  <a href="/categories/cars?subcategories%5B%5D=Trail+Truck">Trail Truck</a>
</div>
<!-- Main Content Grid -->
<div class="y-product-grid">
  <div class="y-content-column">
    <div class="y-gallery-container">
      <img data-yslider-url="/rails/active_storage/img1.jpg" src="x" />
      <img data-yslider-url="https://youmagine.com/rails/active_storage/img2.jpg" src="x" />
      <img data-yslider-url="/rails/active_storage/img1.jpg" src="x" />
    </div>
    <div class="y-product-page-meta">
      <span> By <a class="y-creator-name-inline" href="/dlb5">dlb5</a></span>
    </div>
    <div id="overview" data-tabs-target="content">
      <h2>About this design</h2>
      <div class="ym-design-desc"><div class="trix-content"><div>
        First line<br>Second line &amp; details
      </div></div></div>
    </div>
    <!-- Tags -->
    <div class="border-t"><h3>Tags</h3></div>
    <!-- Technical info -->
    <div>Technical information</div>
    <!-- Comments Tab -->
    <div id="comments" data-tabs-target="content"></div>
    <div id="files" data-tabs-target="content">
      <h3>Files and Archives (1)</h3>
      <table class="y-table"><tbody><tr>
        <td><span>MyRCCar_Kit.zip</span></td><td> 1.28 MB </td><td>Purchase files</td>
      </tr></tbody></table>
      <h3>Files And Folders preview (2)</h3>
      <table>
        <tr class="directory-row"><td><i class="fa fa-archive mr-2 text-blue-500"></i>
          MyRCCar_Kit.zip </td></tr>
        <tr class="directory-row"><td><i class="fa fa-file-o mr-2 text-gray-500"></i>
          Radio.stl </td></tr>
      </table>
    </div>
    <!-- Builds Tab -->
  </div>
  <div class="y-sidebar-sticky">
    <div class="y-purchase-card">
      <span class="font-bold text-blue-900 text-2xl">$8.00</span>
      <span class="font-bold text-gray-500 line-through text-sm">$15.00</span>
      <div class="y-purchase-section">
        <a href="/information/premium_content_license">
          <img src="/assets/ccbysa-e2d34d077ebfe.svg" />
        </a>
      </div>
      <div class="y-purchase-stats">
        <div class="y-purchase-stat-item"><div class="ym-widget-counter">
          <svg></svg><span class="ml-2">180,109</span></div></div>
        <div class="y-purchase-stat-item">
          <turbo-frame id="likes_frame_45071"><div class="ym-widget-counter">
            <a href="/users/sign_in"><i class="fa fa-heart"></i>
            <span class="ml-2 text-gray-400">42</span></a>
          </div></turbo-frame>
        </div>
      </div>
    </div>
  </div>
</div>
<a href="/designs?tag=rc+car">rc car</a>
<a href="/designs?tag=4WD+Robot">4WD Robot</a>
<a href="/designs?tag=rc+car">rc car</a>
<footer><a href="/categories/boats">Boats</a></footer>
</body></html>"""


# ---------------------------------------------------------------------------
# Availability / page size / registry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true() -> None:
    assert await YouMagineSource().is_available() is True


def test_page_size_defaults_and_limits() -> None:
    source = YouMagineSource()
    assert source.default_page_size == 20
    assert source.max_page_size == 20
    assert source.resolve_limit(None) == 20
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 20
    assert source.request_page_size(5) == 5
    assert source.request_page_size(100) == 20


def test_registry_registers_youmagine() -> None:
    assert SOURCES[SourceName.YOUMAGINE] is YouMagineSource
    assert SourceName("youmagine") is SourceName.YOUMAGINE


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_maps_fields(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=robot&page=1",
        method="GET",
        status_code=200,
        text=DEFAULT_SEARCH_HTML,
        headers={"Content-Type": "text/html"},
    )

    results = await YouMagineSource().search("robot")

    assert len(results) == 2
    first, second = results
    assert first.id == SLUG_ONE
    assert first.source == SourceName.YOUMAGINE
    assert first.title == (
        'MyRCCar Arduino Surface Radio for RC Car / Bike / Boat. "BigBoy" '
        "Multi Channel Radio Control System"
    )
    assert first.url == f"{DESIGN_URL}/{SLUG_ONE}"
    assert first.thumbnail_url == "https://youmagine.com/rails/active_storage/thumb.jpg"
    assert first.creator == "dlb5"
    assert first.likes == 0
    assert first.tags == []
    assert first.source_id() == f"youmagine:{SLUG_ONE}"

    assert second.id == SLUG_TWO
    assert second.title == "ESP32 4WD Robot Complete Kit - ESP-NOW Firmware & 3D Chassis"
    assert second.creator == "MOHAMAD Kannan816"
    assert second.thumbnail_url == "https://youmagine.com/rails/active_storage/esp32.jpg"


@pytest.mark.asyncio
async def test_search_thumbnail_fallback_ignores_avatar(httpx_mock) -> None:
    card = (
        '<turbo-frame id="design_4">'
        '<a href="/designs/'
        f'{SLUG_ONE}#top">'
        '<img class="rounded-full" src="/avatar.jpg" />'
        '<img class="thumb" src="/real-thumb.jpg" />'
        "</a>"
        '<h2 class="y-card-title">Fallback Thumb</h2>'
        "</turbo-frame>"
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=thumb&page=1",
        text=_search_html([card]),
    )

    results = await YouMagineSource().search("thumb")

    assert len(results) == 1
    assert results[0].thumbnail_url == f"{BASE_URL}/real-thumb.jpg"


@pytest.mark.asyncio
async def test_search_limit_slices_to_requested_count(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=robot&page=1",
        text=DEFAULT_SEARCH_HTML,
    )

    results = await YouMagineSource().search("robot", limit=1)

    assert len(results) == 1
    assert results[0].id == SLUG_ONE
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_limit_zero_makes_no_request(httpx_mock) -> None:
    results = await YouMagineSource().search("robot", limit=0)
    assert results == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_paginates_when_limit_exceeds_page_size(httpx_mock) -> None:
    page1_cards = [
        _card(str(1000 + i), str(uuid.UUID(int=i + 1)), title=f"Model {i}") for i in range(20)
    ]
    page2_cards = [
        _card(str(2000 + i), str(uuid.UUID(int=101 + i)), title=f"Model {20 + i}") for i in range(5)
    ]
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=rc&page=1",
        text=_search_html(page1_cards),
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=rc&page=2",
        text=_search_html(page2_cards),
    )

    results = await YouMagineSource().search("rc", limit=25)

    assert len(results) == 25
    assert results[0].title == "Model 0"
    assert results[19].title == "Model 19"
    assert results[20].title == "Model 20"
    assert results[24].title == "Model 24"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert requests[0].url.params["page"] == "1"
    assert requests[1].url.params["page"] == "2"


@pytest.mark.asyncio
async def test_search_stops_on_short_page(httpx_mock) -> None:
    short_page = _search_html(
        [_card(str(1000 + i), str(uuid.UUID(int=i + 1)), title=f"Model {i}") for i in range(3)]
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=rare&page=1",
        text=short_page,
    )

    results = await YouMagineSource().search("rare", limit=50)

    assert len(results) == 3
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=nothing&page=1",
        text=_search_html([]),
    )

    results = await YouMagineSource().search("nothing")

    assert results == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=robot&page=1",
        method="GET",
        status_code=404,
        text="not found",
    )

    results = await YouMagineSource().search("robot")

    assert results == []


@pytest.mark.asyncio
async def test_search_skips_malformed_cards(httpx_mock) -> None:
    html = _search_html(
        [
            '<turbo-frame id="design_1"><div class="y-card"></div></turbo-frame>',
            _card("2", SLUG_TWO, title="Valid"),
        ]
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=mixed&page=1",
        text=html,
    )

    results = await YouMagineSource().search("mixed")

    assert len(results) == 1
    assert results[0].id == SLUG_TWO
    assert results[0].title == "Valid"


@pytest.mark.asyncio
async def test_search_falls_back_to_onclick_slug_and_img_alt(httpx_mock) -> None:
    card = (
        '<turbo-frame id="design_3">'
        '<div class="y-card" onclick="window.location=\'/designs/'
        f"{SLUG_ONE}#top'\">"
        f'<img class="w-full h-full object-cover" alt="Alt &amp; Title" src="/thumb.jpg" />'
        "</div></turbo-frame>"
    )
    httpx_mock.add_response(
        url=f"{SEARCH_URL}?query=alt&page=1",
        text=_search_html([card]),
    )

    results = await YouMagineSource().search("alt")

    assert len(results) == 1
    assert results[0].id == SLUG_ONE
    assert results[0].title == "Alt & Title"
    assert results[0].thumbnail_url == f"{BASE_URL}/thumb.jpg"
    assert results[0].creator is None


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_parses_detail_page(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DESIGN_URL}/{SLUG_ONE}",
        method="GET",
        status_code=200,
        text=DESIGN_HTML,
        headers={"Content-Type": "text/html"},
    )

    detail = await YouMagineSource().get(SLUG_ONE)

    assert detail.id == SLUG_ONE
    assert detail.source == SourceName.YOUMAGINE
    assert detail.title == "MyRCCar BigBoy & Radio"
    assert detail.url == f"{DESIGN_URL}/{SLUG_ONE}"
    assert detail.creator == "dlb5"
    assert detail.likes == 42
    assert detail.tags == ["rc car", "4WD Robot"]
    assert detail.categories == ["RC Cars", "Monster Truck", "Trail Truck"]
    assert detail.license == "CC BY-SA"
    assert detail.thumbnail_url == "https://youmagine.com/rails/active_storage/hero.jpg"
    assert detail.images == [
        "https://youmagine.com/rails/active_storage/img1.jpg",
        "https://youmagine.com/rails/active_storage/img2.jpg",
    ]
    assert detail.description is not None
    assert "First line\nSecond line & details" in detail.description
    assert "Technical information" not in detail.description
    assert "must be purchased/downloaded from youmagine.com" in detail.description
    assert detail.files == []
    assert detail.metadata == {
        "numeric_id": "45071",
        "price": "$8.00",
        "original_price": "$15.00",
        "views": 180109,
        "design_files": [
            {
                "name": "MyRCCar_Kit.zip",
                "size": "1.28 MB",
                "size_bytes": 1342177,
                "format": "other",
            }
        ],
        "preview_files": ["MyRCCar_Kit.zip", "Radio.stl"],
    }


@pytest.mark.asyncio
async def test_get_minimal_page_uses_defaults(httpx_mock) -> None:
    html = (
        "<html><head>"
        '<meta property="og:title" content="Minimal Model | YouMagine">'
        "</head><body>"
        '<h1 class="y-product-page-title">Minimal Model</h1>'
        "</body></html>"
    )
    httpx_mock.add_response(url=f"{DESIGN_URL}/{SLUG_TWO}", text=html)

    detail = await YouMagineSource().get(SLUG_TWO)

    assert detail.title == "Minimal Model"
    assert detail.creator is None
    assert detail.likes == 0
    assert detail.tags == []
    assert detail.categories == []
    assert detail.images == []
    assert detail.license is None
    assert detail.description == "(files must be purchased/downloaded from youmagine.com)"
    assert detail.metadata["price"] is None
    assert detail.metadata["views"] == 0
    assert detail.metadata["design_files"] == []
    assert detail.metadata["preview_files"] == []


@pytest.mark.asyncio
async def test_get_flattens_html_entities_in_og_title_fallback(httpx_mock) -> None:
    html = (
        "<html><head>"
        '<meta property="og:title" content="Benchy &amp; Friends | YouMagine">'
        '<meta property="og:image" content="https://youmagine.com/og.jpg">'
        "</head><body></body></html>"
    )
    httpx_mock.add_response(url=f"{DESIGN_URL}/{SLUG_TWO}", text=html)

    detail = await YouMagineSource().get(SLUG_TWO)

    assert detail.title == "Benchy & Friends"
    assert detail.images == ["https://youmagine.com/og.jpg"]
    assert detail.thumbnail_url == "https://youmagine.com/og.jpg"


@pytest.mark.asyncio
async def test_get_uses_first_gallery_image_as_thumbnail_fallback(httpx_mock) -> None:
    html = (
        "<html><body>"
        '<h1 class="y-product-page-title">Gallery Only</h1>'
        '<div class="y-gallery-main"><img data-yslider-url="/rails/active_storage/a.jpg" /></div>'
        "</body></html>"
    )
    httpx_mock.add_response(url=f"{DESIGN_URL}/{SLUG_TWO}", text=html)

    detail = await YouMagineSource().get(SLUG_TWO)

    assert detail.thumbnail_url == f"{BASE_URL}/rails/active_storage/a.jpg"
    assert detail.images == [f"{BASE_URL}/rails/active_storage/a.jpg"]


@pytest.mark.asyncio
async def test_get_http_404_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DESIGN_URL}/does-not-exist",
        method="GET",
        status_code=404,
        text="missing",
    )

    with pytest.raises(ValueError, match="YouMagine get"):
        await YouMagineSource().get("does-not-exist")


@pytest.mark.asyncio
async def test_get_unparseable_page_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DESIGN_URL}/{SLUG_TWO}",
        status_code=200,
        text="<html><body>nothing useful</body></html>",
    )

    with pytest.raises(ValueError, match="could not be parsed"):
        await YouMagineSource().get(SLUG_TWO)


@pytest.mark.asyncio
async def test_get_accepts_full_url_and_prefix(httpx_mock) -> None:
    httpx_mock.add_response(
        url=f"{DESIGN_URL}/{SLUG_ONE}",
        status_code=200,
        text=DESIGN_HTML,
    )

    detail = await YouMagineSource().get(f"https://youmagine.com/designs/{SLUG_ONE}#top")

    assert detail.id == SLUG_ONE


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (SLUG_ONE, SLUG_ONE),
        (f"youmagine:{SLUG_ONE}", SLUG_ONE),
        (f"https://youmagine.com/designs/{SLUG_ONE}#top", SLUG_ONE),
        (f"{DESIGN_URL}/{SLUG_ONE}?x=1", SLUG_ONE),
        (f"  {SLUG_ONE}  ", SLUG_ONE),
    ],
)
def test_normalize_model_id(raw: str, expected: str) -> None:
    assert _normalize_model_id(raw) == expected


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("model.stl", FileFormat.STL),
        ("model.obj", FileFormat.OBJ),
        ("model.step", FileFormat.STEP),
        ("model.stp", FileFormat.STEP),
        ("model.3mf", FileFormat.THREE_MF),
        ("model.ply", FileFormat.PLY),
        ("archive.zip", FileFormat.OTHER),
    ],
)
def test_detect_format(filename: str, expected: FileFormat) -> None:
    assert _detect_format(filename) == expected


@pytest.mark.parametrize(
    ("size_text", "expected"),
    [
        ("1.28 MB", 1342177),
        ("71.9 KB", 73625),
        ("512 B", 512),
        ("unknown", None),
    ],
)
def test_parse_size_bytes(size_text: str, expected: int | None) -> None:
    assert _parse_size_bytes(size_text) == expected


def test_normalize_model_id_rejects_empty() -> None:
    with pytest.raises(ValueError, match="Invalid YouMagine model id"):
        _normalize_model_id("   ")


# ---------------------------------------------------------------------------
# CLI ref parsing
# ---------------------------------------------------------------------------


def test_parse_ref_youmagine_url() -> None:
    from stlhunt.main import _parse_ref

    source, model_id = _parse_ref(f"https://youmagine.com/designs/{SLUG_ONE}#top")
    assert source is SourceName.YOUMAGINE
    assert model_id == SLUG_ONE

    source, model_id = _parse_ref(f"youmagine:{SLUG_TWO}")
    assert source is SourceName.YOUMAGINE
    assert model_id == SLUG_TWO
