"""Unit tests for stlhunt.sources.pinshape."""

from __future__ import annotations

import json
import re

import pytest

from stlhunt.main import _parse_ref
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources import get_source
from stlhunt.sources.pinshape import (
    API_SEARCH_URL,
    BASE_URL,
    PinshapeSource,
    _absolute_url,
    _clean_text,
    _detect_format,
    _parse_int,
    _parse_search_html,
    _parse_size_bytes,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


_SEARCH_URL_RE = re.compile(re.escape(API_SEARCH_URL))


CARD_ONE = """
<div class="col-xl-3 col-lg-4 col-md-6 mb-4">
    <div class="card card-item h-100">
        <a href="/items/662-elephant" class="text-decoration-none">
            <div class="position-relative">
                <img srcset="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/small_elephant.jpg 300w,
                             //mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/container_elephant.jpg 600w"
                     src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/container_elephant.jpg"
                     class="card-img-top item-image"
                     alt="Elephant" onerror="handleImageError(this)">
                <span class="price-badge">Free</span>
            </div>
        </a>
        <div class="card-body d-flex flex-column">
            <a href="/items/662-elephant" class="text-decoration-none">
                <h5 class="card-title text-dark">
                    Elephant &amp; Friends
                </h5>
                <p class="card-text text-muted flex-grow-1">
                    We created this cute little articulated elephant.
                </p>
            </a>
            <div class="mt-auto">
                <div class="stats-text">
                    <span><i class="bi bi-heart"></i> <span class="likes-count">2,497</span></span>
                    <span><i class="bi bi-download"></i> 35686</span>
                </div>
                <small class="text-muted">
                    <a href="/users/1194-le-fabshop" class="text-decoration-none text-muted designer-link">
                        <img src="//assets.pinshape.com/avatar.png" class="designer-avatar" alt="le FabShop">
                        <span class="designer-name">by le FabShop</span>
                    </a>
                </small>
            </div>
        </div>
    </div>
</div>
"""

CARD_FEATURED = """
<div class="col-xl-3 col-lg-4 col-md-6 mb-4">
    <div class="card card-item h-100 item-card-featured" data-featured="true" data-placement-index="4" aria-label="Product">
        <a href="#" target="_blank" rel="noopener" class="item-link text-decoration-none" aria-label="Featured product">
            <div class="position-relative">
                <img src="/static/images/placeholder-item.svg" class="card-img-top item-image" alt="Featured product">
            </div>
        </a>
        <div class="card-body d-flex flex-column">
            <a href="#" class="item-link text-decoration-none">
                <h5 class="card-title text-dark item-title">Featured Product</h5>
                <p class="card-text text-muted flex-grow-1 item-description">&nbsp;</p>
            </a>
        </div>
    </div>
</div>
"""

CARD_TWO = """
<div class="col-xl-3 col-lg-4 col-md-6 mb-4">
    <div class="card card-item h-100">
        <a href="/items/12345-gear-box" class="text-decoration-none">
            <img src="https://cdn.example.com/gear.png" class="card-img-top item-image" alt="Gear Box">
        </a>
        <div class="card-body d-flex flex-column">
            <a href="/items/12345-gear-box" class="text-decoration-none">
                <h5 class="card-title text-dark">Gear Box</h5>
            </a>
        </div>
    </div>
</div>
"""

CARD_NO_SLUG = """
<div class="card card-item h-100">
    <a href="/items/777" class="text-decoration-none">
        <img src="//cdn.example.com/plain.jpg" class="card-img-top item-image" alt="Plain">
    </a>
    <a href="/items/777" class="text-decoration-none">
        <h5 class="card-title text-dark">Plain Model</h5>
    </a>
</div>
"""

CARD_NO_LINK = """
<div class="card card-item h-100">
    <h5 class="card-title text-dark">Broken</h5>
</div>
"""

SEARCH_RESPONSE = {
    "success": True,
    "html": CARD_ONE + CARD_FEATURED + CARD_TWO,
    "pagination": {
        "has_next": True,
        "has_prev": False,
        "next_num": 2,
        "page": 1,
        "pages": 52,
        "per_page": 12,
        "prev_num": None,
        "total": 613,
    },
}

ITEM_PAGE_HTML = """<!DOCTYPE html>
<html lang="en">
<head><title>Elephant - Pinshape</title></head>
<body>
<div class="main-item-container">
    <div class="card mb-4">
        <div class="position-relative">
            <img src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/large_elephant.jpg"
                 class="card-img-top item-detail-image item-image-zoomable"
                 alt="Elephant">
            <div class="position-absolute">
                <span class="badge bg-success fs-6 px-3 py-2">Free</span>
            </div>
        </div>
        <div class="thumbnail-carousel">
            <img src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/small_elephant.jpg"
                 class="img-thumbnail carousel-thumbnail item-thumbnail-clickable active"
                 data-image-id="2632"
                 data-large-src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/large_elephant.jpg"
                 alt="Elephant - Thumbnail 1">
            <img src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2633/small_elephant2.jpg"
                 class="img-thumbnail carousel-thumbnail item-thumbnail-clickable"
                 data-image-id="2633"
                 data-large-src="//mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2633/large_elephant2.jpg"
                 alt="Elephant - Thumbnail 2">
        </div>
    </div>
    <div class="card description-card">
        <div class="tab-content">
            <div class="tab-pane fade show active" id="description">
                <div class="description-content item-description-scrollable">
                    <p>We created this cute little articulated elephant.</p>
                    <p>It had a great success, so we decided to share it.</p>
                </div>
            </div>
            <div class="tab-pane fade" id="comments" data-item-id="662"></div>
            <div class="tab-pane fade" id="prints" data-item-id="662"></div>
        </div>
    </div>
    <h1 class="h3 fw-bold mb-0">Elephant</h1>
    <div class="d-flex gap-4 mb-3">
        <div class="d-flex align-items-center gap-1 text-muted">
            <i class="bi bi-heart"></i>
            <span class="likes-count">2497</span>
            <small>likes</small>
        </div>
        <div class="d-flex align-items-center gap-1 text-muted">
            <i class="bi bi-collection"></i>
            <span class="collections-count">4667</span>
        </div>
    </div>
    <div class="mb-3">
        <div class="tags-container" id="tags-container-662" data-item-id="662" data-total-tags="6">
            <div class="d-flex flex-wrap gap-2 tags-visible mb-2">
                <a href="/items?search=%5Btoy%5D" class="btn btn-sm btn-outline-primary tag-button" title="toy">
                    toy
                </a>
                <a href="/items?search=%5Belephant%5D" class="btn btn-sm btn-outline-primary tag-button" title="elephant">
                    elephant &amp; cute
                </a>
                <a href="/items?search=%5Btoy%5D" class="btn btn-sm btn-outline-primary tag-button" title="dup">
                    toy
                </a>
            </div>
        </div>
    </div>
    <div class="mb-3">
        <a href="/users/1194-le-fabshop" class="text-decoration-none text-muted d-flex align-items-center designer-link">
            <img src="//assets.pinshape.com/uploads/user/avatar/1194/LFS_icon.png"
                 class="rounded-circle me-2 designer-avatar" alt="le FabShop">
            <span class="designer-name">by le FabShop</span>
        </a>
    </div>
    <div class="card mb-4">
        <div class="card-body">
            <h6 class="mb-2">Creative Commons Attribution-NoDerivatives</h6>
            <p class="text-muted mb-0">You can download, share, and use commercially.</p>
            <small class="text-muted">Licensed under <a href="https://creativecommons.org/licenses/by-nd/4.0/">CC BY-ND</a></small>
        </div>
    </div>
    <div class="card file-info-card">
        <div class="card-header"><h6 class="mb-0">Files Included</h6></div>
        <div class="card-body">
            <p class="text-muted mb-3">2 downloadable files:</p>
            <div class="file-list item-file-list-scrollable">
                <div class="d-flex align-items-center justify-content-between mb-3 p-3 border rounded">
                    <div class="d-flex align-items-center flex-grow-1">
                        <div class="file-icon me-3 text-center">
                            <i class="bi bi-box text-primary fs-4 stl-file-icon d-block"
                               data-stl-url="https://mh-pinshape-private.s3.amazonaws.com/LFS_Elephant.STL"
                               data-file-id="2293"
                               data-file-name="LFS_Elephant.STL"
                               data-file-size="6.0 MB"
                               title="Click to view 3D model"></i>
                        </div>
                        <div class="flex-grow-1">
                            <div class="fw-medium">LFS_Elephant.STL</div>
                            <small class="text-muted">STL Model</small>
                        </div>
                    </div>
                    <div class="d-flex align-items-center">
                        <div class="text-end me-3">
                            <div class="fw-medium text-muted small file-size-display" data-file-id="2293">6.0 MB</div>
                        </div>
                        <a href="/items/662-elephant/download/file/2293" class="btn btn-success btn-sm download-file-btn"
                           title="Download LFS_Elephant.STL">
                            <i class="bi bi-download"></i>
                        </a>
                    </div>
                </div>
                <div class="d-flex align-items-center justify-content-between mb-3 p-3 border rounded">
                    <div class="d-flex align-items-center flex-grow-1">
                        <div class="file-icon me-3 text-center">
                            <i class="bi bi-file-earmark text-secondary fs-4"></i>
                        </div>
                        <div class="flex-grow-1">
                            <div class="fw-medium">Assembly_Manual.PDF</div>
                            <small class="text-muted">.PDF File</small>
                        </div>
                    </div>
                    <div class="d-flex align-items-center">
                        <div class="text-end me-3">
                            <div class="fw-medium text-muted small file-size-display" data-file-id="2294">165.8 KB</div>
                        </div>
                        <a href="/items/662-elephant/download/file/2294" class="btn btn-success btn-sm download-file-btn"
                           title="Download Assembly_Manual.PDF">
                            <i class="bi bi-download"></i>
                        </a>
                    </div>
                </div>
            </div>
            <div class="text-center mt-3">
                <small class="text-muted">Downloaded: 35,686 times</small>
            </div>
        </div>
    </div>
</div>
<!-- Related Items (Outside main container) -->
<div class="container">
    <h3 class="h4 fw-bold mb-4">More from le FabShop</h3>
    <div class="card card-item h-100">
        <img src="//assets.pinshape.com/related.jpg" class="card-img-top item-image" alt="Related">
        <h5 class="card-title text-dark">Zuzanna Lamp</h5>
        <span class="likes-count">516</span>
        <a href="/users/1194-le-fabshop" class="designer-link"><span class="designer-name">by le FabShop</span></a>
        <span class="btn btn-sm btn-outline-primary tag-button">related-tag</span>
    </div>
</div>
<script>
    const itemId = 662;
</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class TestHelpers:
    def test_clean_text_collapses_whitespace_and_unescapes(self) -> None:
        assert _clean_text("  A &amp; B\n  <b>C</b>  ") == "A & B C"

    def test_clean_text_multiline_preserves_lines(self) -> None:
        assert _clean_text("<p>One</p><p>Two &amp; three</p>", multiline=True) == (
            "One\nTwo & three"
        )

    def test_clean_text_none_and_empty(self) -> None:
        assert _clean_text(None) == ""
        assert _clean_text("") == ""

    def test_absolute_url(self) -> None:
        assert _absolute_url("//cdn.example.com/a.jpg") == "https://cdn.example.com/a.jpg"
        assert _absolute_url("/items/1-x") == f"{BASE_URL}/items/1-x"
        assert _absolute_url("https://cdn.example.com/a.jpg") == "https://cdn.example.com/a.jpg"
        assert _absolute_url(None) is None
        assert _absolute_url("   ") is None

    def test_parse_int(self) -> None:
        assert _parse_int("2,497") == 2497
        assert _parse_int("35686") == 35686
        assert _parse_int(None) == 0
        assert _parse_int("none") == 0

    def test_parse_size_bytes(self) -> None:
        assert _parse_size_bytes("6.0 MB") == int(6.0 * 1024**2)
        assert _parse_size_bytes("165.8 KB") == int(165.8 * 1024)
        assert _parse_size_bytes("1.2 GB") == int(1.2 * 1024**3)
        assert _parse_size_bytes("512 bytes") == 512
        assert _parse_size_bytes(None) is None
        assert _parse_size_bytes("unknown") is None
        assert _parse_size_bytes("10") is None

    def test_detect_format(self) -> None:
        assert _detect_format("model.stl") == FileFormat.STL
        assert _detect_format("MODEL.STL") == FileFormat.STL
        assert _detect_format("model.obj") == FileFormat.OBJ
        assert _detect_format("design.step") == FileFormat.STEP
        assert _detect_format("design.stp") == FileFormat.STEP
        assert _detect_format("model.3mf") == FileFormat.THREE_MF
        assert _detect_format("scan.ply") == FileFormat.PLY
        assert _detect_format("manual.pdf") == FileFormat.OTHER
        assert _detect_format("noext") == FileFormat.OTHER


class TestParseSearchHtml:
    def test_skips_featured_and_broken_cards(self) -> None:
        html_fragment = CARD_ONE + CARD_FEATURED + CARD_NO_LINK + CARD_TWO
        results = _parse_search_html(html_fragment, limit=10)
        assert [r.id for r in results] == ["662", "12345"]

    def test_respects_limit(self) -> None:
        results = _parse_search_html(CARD_ONE + CARD_TWO, limit=1)
        assert len(results) == 1
        assert results[0].id == "662"

    def test_card_without_slug_uses_id_url(self) -> None:
        results = _parse_search_html(CARD_NO_SLUG, limit=10)
        assert len(results) == 1
        assert results[0].id == "777"
        assert results[0].url == f"{BASE_URL}/items/777"
        assert results[0].thumbnail_url == "https://cdn.example.com/plain.jpg"
        assert results[0].description is None
        assert results[0].creator is None
        assert results[0].likes == 0
        assert results[0].downloads == 0
        assert results[0].tags == []


# ---------------------------------------------------------------------------
# Page size / registry
# ---------------------------------------------------------------------------


def test_page_size_defaults() -> None:
    source = PinshapeSource()
    assert source.name == SourceName.PINSHAPE
    assert source.default_page_size == 12
    assert source.max_page_size == 1000
    assert source.resolve_limit(None) == 12
    assert source.resolve_limit(5) == 5
    assert source.request_page_size(None) == 12
    assert source.request_page_size(2500) == 1000


def test_registered_source() -> None:
    source = get_source(SourceName.PINSHAPE)
    assert isinstance(source, PinshapeSource)


def test_cli_parse_ref() -> None:
    assert _parse_ref("pinshape:662") == (SourceName.PINSHAPE, "662")
    assert _parse_ref("https://www.pinshape.com/items/662-elephant") == (
        SourceName.PINSHAPE,
        "662",
    )
    assert _parse_ref("https://pinshape.com/items/12345-gear-box?foo=1") == (
        SourceName.PINSHAPE,
        "12345",
    )


@pytest.mark.asyncio
async def test_is_available() -> None:
    assert await PinshapeSource().is_available() is True


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    results = await PinshapeSource().search("robot", limit=10)

    assert len(results) == 2
    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "662"
    assert first.source == SourceName.PINSHAPE
    assert first.title == "Elephant & Friends"
    assert first.description == "We created this cute little articulated elephant."
    assert first.url == f"{BASE_URL}/items/662-elephant"
    assert first.thumbnail_url == (
        "https://mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/container_elephant.jpg"
    )
    assert first.creator == "le FabShop"
    assert first.likes == 2497
    assert first.downloads == 35686
    assert first.tags == []

    second = results[1]
    assert second.id == "12345"
    assert second.title == "Gear Box"
    assert second.url == f"{BASE_URL}/items/12345-gear-box"
    assert second.thumbnail_url == "https://cdn.example.com/gear.png"
    assert second.creator is None
    assert second.likes == 0
    assert second.downloads == 0

    request = httpx_mock.get_requests()[0]
    assert request.url.params["search"] == "robot"
    assert request.url.params["page"] == "1"
    assert request.url.params["per_page"] == "10"


@pytest.mark.asyncio
async def test_search_default_page_size(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes({"success": True, "html": ""}),
        headers={"Content-Type": "application/json"},
    )

    results = await PinshapeSource().search("gear")
    assert results == []
    request = httpx_mock.get_requests()[0]
    assert request.url.params["per_page"] == "12"


@pytest.mark.asyncio
async def test_search_caps_explicit_limit_at_max_page_size(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes({"success": True, "html": CARD_ONE}),
        headers={"Content-Type": "application/json"},
    )

    results = await PinshapeSource().search("gear", limit=5000)
    assert len(results) == 1
    assert httpx_mock.get_requests()[0].url.params["per_page"] == "1000"


@pytest.mark.asyncio
async def test_search_truncates_to_limit(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    results = await PinshapeSource().search("robot", limit=1)
    assert len(results) == 1
    assert results[0].id == "662"


@pytest.mark.asyncio
async def test_search_zero_limit_skips_request(httpx_mock) -> None:
    results = await PinshapeSource().search("robot", limit=0)
    assert results == []
    assert httpx_mock.get_requests() == []


@pytest.mark.asyncio
async def test_search_unsuccessful_response(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes({"success": False, "error": "nope"}),
        headers={"Content-Type": "application/json"},
    )
    assert await PinshapeSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_missing_html(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=_json_bytes({"success": True}),
        headers={"Content-Type": "application/json"},
    )
    assert await PinshapeSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_http_error_degrades(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=403,
        content=b"Forbidden",
    )
    assert await PinshapeSource().search("robot") == []


@pytest.mark.asyncio
async def test_search_invalid_json_degrades(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=_SEARCH_URL_RE,
        status_code=200,
        content=b"not json",
    )
    assert await PinshapeSource().search("robot") == []


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662",
        status_code=200,
        content=ITEM_PAGE_HTML.encode(),
        headers={"Content-Type": "text/html; charset=utf-8"},
    )

    detail = await PinshapeSource().get("662")
    assert isinstance(detail, ModelDetail)
    assert detail.id == "662"
    assert detail.source == SourceName.PINSHAPE
    assert detail.title == "Elephant"
    assert detail.description == (
        "We created this cute little articulated elephant.\n"
        "It had a great success, so we decided to share it."
    )
    assert detail.url == f"{BASE_URL}/items/662-elephant"
    assert detail.thumbnail_url == (
        "https://mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/large_elephant.jpg"
    )
    assert detail.creator == "le FabShop"
    assert detail.license == "Creative Commons Attribution-NoDerivatives"
    assert detail.likes == 2497
    assert detail.downloads == 35686
    # Only tags from the main item (not related items) are included, deduped.
    assert detail.tags == ["toy", "elephant & cute"]
    assert detail.images == [
        "https://mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2632/large_elephant.jpg",
        "https://mh-pinshape-public.s3.us-west-1.amazonaws.com/uploads/image/file/2633/large_elephant2.jpg",
    ]
    assert len(detail.files) == 2

    stl_file = detail.files[0]
    assert stl_file.name == "LFS_Elephant.STL"
    # Private S3 viewer URL is rewritten to Pinshape's public /stl/ endpoint.
    assert stl_file.url == f"{BASE_URL}/stl/LFS_Elephant.STL"
    assert stl_file.size_bytes == int(6.0 * 1024**2)
    assert stl_file.format == FileFormat.STL

    pdf_file = detail.files[1]
    assert pdf_file.name == "Assembly_Manual.PDF"
    assert pdf_file.url == f"{BASE_URL}/items/662-elephant/download/file/2294"
    assert pdf_file.size_bytes == int(165.8 * 1024)
    assert pdf_file.format == FileFormat.OTHER

    assert httpx_mock.get_requests()[0].url == f"{BASE_URL}/items/662"


@pytest.mark.asyncio
async def test_get_accepts_slug_id_and_public_stl_url(httpx_mock) -> None:
    page = ITEM_PAGE_HTML.replace(
        "https://mh-pinshape-private.s3.amazonaws.com/LFS_Elephant.STL",
        "https://pinshape.com/stl/PIE_izq.stl",
    )
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662-elephant",
        status_code=200,
        content=page.encode(),
    )

    detail = await PinshapeSource().get("662-elephant")
    assert detail.id == "662"
    assert detail.url == f"{BASE_URL}/items/662-elephant"
    assert detail.files[0].url == "https://pinshape.com/stl/PIE_izq.stl"


@pytest.mark.asyncio
async def test_get_rewrites_protocol_relative_and_encodes_filenames(httpx_mock) -> None:
    page = ITEM_PAGE_HTML.replace(
        '"https://mh-pinshape-private.s3.amazonaws.com/LFS_Elephant.STL"',
        '"//mh-pinshape-private.s3.amazonaws.com/My Model.STL"',
    ).replace('data-file-name="LFS_Elephant.STL"', 'data-file-name="My Model.STL"')
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662",
        status_code=200,
        content=page.encode(),
    )

    detail = await PinshapeSource().get("662")
    assert detail.files[0].url == f"{BASE_URL}/stl/My%20Model.STL"


@pytest.mark.asyncio
async def test_get_minimal_page_defaults(httpx_mock) -> None:
    minimal = """<html><body>
    <div class="main-item-container">
        <h1>Minimal</h1>
        <div class="description-content"></div>
        <div class="card file-info-card"></div>
    </div></body></html>"""
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/77",
        status_code=200,
        content=minimal.encode(),
    )

    detail = await PinshapeSource().get("77")
    assert detail.id == "77"
    assert detail.title == "Minimal"
    assert detail.description is None
    assert detail.creator is None
    assert detail.license is None
    assert detail.likes == 0
    assert detail.downloads == 0
    assert detail.tags == []
    assert detail.images == []
    assert detail.thumbnail_url is None
    assert detail.files == []
    assert detail.url == f"{BASE_URL}/items/77"


@pytest.mark.asyncio
async def test_get_license_fallback_from_anchor(httpx_mock) -> None:
    page = ITEM_PAGE_HTML.replace(
        '<h6 class="mb-2">Creative Commons Attribution-NoDerivatives</h6>',
        "<h6>Other</h6>",
    )
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662",
        status_code=200,
        content=page.encode(),
    )
    detail = await PinshapeSource().get("662")
    assert detail.license == "CC BY-ND"


@pytest.mark.asyncio
async def test_get_title_fallback_to_title_tag(httpx_mock) -> None:
    page = ITEM_PAGE_HTML.replace('<h1 class="h3 fw-bold mb-0">Elephant</h1>', "")
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662",
        status_code=200,
        content=page.encode(),
    )
    detail = await PinshapeSource().get("662")
    assert detail.title == "Elephant"


@pytest.mark.asyncio
async def test_get_http_error_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/999",
        status_code=404,
        content=b"not found",
    )
    with pytest.raises(ValueError, match="Pinshape get"):
        await PinshapeSource().get("999")


@pytest.mark.asyncio
async def test_get_redirected_index_page_raises_value_error(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/999999999-nope",
        status_code=200,
        content=b"<html><body><h1>Pinshape home</h1></body></html>",
    )
    with pytest.raises(ValueError, match="not found"):
        await PinshapeSource().get("999999999-nope")


@pytest.mark.asyncio
async def test_get_empty_ref_raises_value_error() -> None:
    with pytest.raises(ValueError, match="requires a model ID"):
        await PinshapeSource().get("   ")


@pytest.mark.asyncio
async def test_get_accepts_full_url(httpx_mock) -> None:
    httpx_mock.add_response(
        method="GET",
        url=f"{BASE_URL}/items/662-elephant",
        status_code=200,
        content=ITEM_PAGE_HTML.encode(),
    )
    detail = await PinshapeSource().get("https://www.pinshape.com/items/662-elephant")
    assert detail.id == "662"
