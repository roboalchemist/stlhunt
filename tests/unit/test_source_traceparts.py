"""Unit tests for stlhunt.sources.traceparts."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import Path

import pytest

from stlhunt.models import SourceName
from stlhunt.sources.traceparts import (
    BASE_URL,
    DOWNLOAD_CAD_URL,
    REQUEST_CAD_URL,
    TracePartsSource,
    TracePartsVerificationError,
    _parse_cookie_header,
    _parse_product_page,
    _parse_search_results,
    _safe_extract_zip,
    _select_format,
    decode_model_id,
    encode_model_id,
)

SEARCH_HTML = """
<html><head><title>bearing - TraceParts</title></head><body>
<div id="search-results-items" class="mt-4">
    <div class="card mb-3 pb-3">
        <a class="row g-0" href="/en/product/jiashan-anchi-oilless-washer-jtw1030?CatalogPath=TRACEPARTS%3ATP01002001010007&amp;Product=50-02022015-087242&amp;PartNumber=JTW-10-30">
            <div class="search-result-img col-6 col-md-4 col-lg-3">
                <img src="https://cdn-product-content.traceparts.com/TraceParts/PartFamilies/ANCHI/015e328a/Pictures/50-02022015-087242L.gif" class="card-img img-fluid" alt="Oilless Thrust Washer">
            </div>
            <div class="search-result-label">
                <h5 class="card-title txt-ellipsis" title="Oilless Thrust Washer JTW-10-30">Oilless Thrust Washer JTW-10-30</h5>
                <p class="card-text txt-ellipsis" title="Oilless Thrust Washer">Oilless Thrust Washer</p>
                <div class="col ps-0"><span class="partnumber">JTW-10-30</span></div>
                <p class="sr-supplier-name txt-ellipsis" title="Jiashan Anchi Bearing Manufacturing Co.,Ltd. - Professional production of sliding bearings">Jiashan Anchi Bearing Manufacturing Co.,Ltd.</p>
            </div>
        </a>
    </div>
    <div class="card mb-3 pb-3">
        <a class="row g-0" href="/en/product/acme-spur-gear-20?CatalogPath=ACME%3ATP02&amp;Product=99-123&amp;PartNumber=GEAR-20">
            <img src="https://cdn-product-content.traceparts.com/gear.gif" class="card-img img-fluid">
            <h5 class="card-title txt-ellipsis" title="Spur Gear 20">Spur Gear 20</h5>
            <span class="partnumber">GEAR-20</span>
            <p class="sr-supplier-name txt-ellipsis" title="ACME Gears - Gears for everything">ACME Gears</p>
        </a>
    </div>
</div></body></html>
"""

PRODUCT_HTML = """
<html><head>
<title>Jiashan Anchi Bearing - Free CAD models - Oilless Thrust Washer - TraceParts</title>
<link rel="canonical" href="https://www.traceparts.com/en/product/jiashan-anchi-oilless-washer-jtw1030?CatalogPath=TRACEPARTS%3ATP01002001010007&amp;Product=50-02022015-087242&amp;PartNumber=JTW-10-30">
<meta name="description" content="Download Oilless Thrust Washer. Available as STEP, STL and more.">
</head><body>
<img src="https://cdn-product-content.traceparts.com/TraceParts/PartFamilies/ANCHI/015e328a/Pictures/50-02022015-087242L.gif">
<script>
window.PageParameters = {
    IsAuth: 1,
    token:"TOKEN_123",
    key:"abc123",
    urlCAD: "https://cdn3.traceparts.com/js/cad.min.js"
};
</script>
<div class="dropdown-item px-2 active" data-value="-1">Please select</div>
<div class="dropdown-item px-2 " data-value="33" data-easy-design-app="0">3D XML</div>
<div class="dropdown-item px-2 " data-value="21" data-easy-design-app="0">STL</div>
<div class="dropdown-item px-2 " data-value="19" data-easy-design-app="0">STEP AP214</div>
<div class="dropdown-item px-2 " data-value="4" data-easy-design-app="0">IGES</div>
<script>
window.CurrentBasePage = new Product({
    classificationCode: "ANCHI",
    catalogPath: "TRACEPARTS:TP01002001010007",
    categoryPath: "F_ANCHI/ANCHI.010",
    productSupplierName: "Jiashan Anchi Bearing Manufacturing Co.,Ltd.",
    initialPartNumber: "JTW-10-30",
    partNumberDescription: "Oilless Thrust Washer JTW-10-30",
    partFamilyId: "50-02022015-087242",
    partFamilyVersion: "1.2.4",
    productInEdition: "False",
    serviceType: 1,
    productSelectionPath: "1|1|1|1|1|1|1|",
    cadDetailLevel: 0,
    language: "en"
});
</script>
</body></html>
"""

SIGNED_URL = "https://downloads.traceparts.com/CAD/CACHE/ANCHI/sample.zip?X-Amz-Expires=3600"


def _zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def _source(cookie: str | None = "apollo_auth=dummy") -> TracePartsSource:
    src = TracePartsSource()
    src.session_cookie = cookie
    return src


# ---------------------------------------------------------------------------
# helpers / ids
# ---------------------------------------------------------------------------


def test_cookie_header_parse() -> None:
    assert _parse_cookie_header("a=1; b=two=2; c=") == {"a": "1", "b": "two=2", "c": ""}
    assert _parse_cookie_header(None) == {}


def test_encode_decode_model_id() -> None:
    rel = "/en/product/slug?CatalogPath=TRACEPARTS%3ATP01&Product=50-1&PartNumber=X"
    token = encode_model_id(rel)
    assert decode_model_id(token) == BASE_URL + rel
    assert decode_model_id(rel) == BASE_URL + rel
    assert decode_model_id("https://www.traceparts.com/en/product/x") == (
        "https://www.traceparts.com/en/product/x"
    )
    assert decode_model_id("some-slug") == f"{BASE_URL}/en/product/some-slug"


def test_select_format_defaults_and_aliases() -> None:
    formats = [(33, "3D XML"), (21, "STL"), (19, "STEP AP214"), (4, "IGES")]
    assert _select_format(formats, "stl") == (21, "STL")
    assert _select_format(formats, "step") == (19, "STEP AP214")
    assert _select_format(formats, "iges") == (4, "IGES")
    assert _select_format(formats, "19") == (19, "STEP AP214")
    assert _select_format(formats, "unknown") == (21, "STL")
    with pytest.raises(ValueError):
        _select_format([], "stl")


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


def test_parse_search_results_fields() -> None:
    results = _parse_search_results(SEARCH_HTML, 10)
    assert len(results) == 2
    first = results[0]
    assert first.source == SourceName.TRACEPARTS
    assert first.title == "Oilless Thrust Washer JTW-10-30"
    assert first.creator == "Jiashan Anchi Bearing Manufacturing Co.,Ltd."
    assert "sliding bearings" in (first.description or "")
    assert first.url.startswith("https://www.traceparts.com/en/product/")
    assert "thumbnail" not in first.url
    assert first.thumbnail_url and "50-02022015-087242L.gif" in first.thumbnail_url
    assert "JTW-10-30" in first.tags
    assert decode_model_id(first.id).startswith("https://www.traceparts.com/en/product/")


def test_parse_search_results_respects_limit() -> None:
    assert len(_parse_search_results(SEARCH_HTML, 1)) == 1


@pytest.mark.asyncio
async def test_search_fetches_search_page(httpx_mock) -> None:
    httpx_mock.add_response(
        url=re.compile(r"https://www\.traceparts\.com/en/search\?Keywords=bearing.*"),
        text=SEARCH_HTML,
        status_code=200,
    )
    src = _source()
    results = await src.search("bearing", limit=5)
    assert [r.id for r in results] == [r.id for r in _parse_search_results(SEARCH_HTML, 5)]
    assert "Keywords=bearing" in str(httpx_mock.get_requests()[0].url)


@pytest.mark.asyncio
async def test_search_raises_on_checkpoint(httpx_mock) -> None:
    httpx_mock.add_response(
        url=re.compile(r"https://www\.traceparts\.com/en/search.*"),
        text="<html><title>CheckPoint</title>Please correctly complete the captcha</html>",
        status_code=200,
    )
    src = _source()
    with pytest.raises(TracePartsVerificationError) as exc_info:
        await src.search("bearing")
    hint = str(exc_info.value)
    assert "traceparts_login.py" in hint
    assert "headlessly" in hint
    assert "cookies.json" in hint


@pytest.mark.asyncio
async def test_search_raises_on_aws_waf_challenge(httpx_mock) -> None:
    httpx_mock.add_response(
        url=re.compile(r"https://www\.traceparts\.com/en/search.*"),
        text="<html><script>window.awsWafCookie</script></html>",
        status_code=202,
    )
    src = _source()
    with pytest.raises(TracePartsVerificationError):
        await src.search("bearing")


@pytest.mark.asyncio
async def test_search_pagination_when_first_page_full(httpx_mock) -> None:
    card_tpl = (
        '<div class="card mb-3 pb-3">'
        '<a class="row g-0" href="/en/product/p{i}?CatalogPath=X&Product=Y&PartNumber=P{i}">'
        '<h5 class="card-title txt-ellipsis" title="Part {i}">Part {i}</h5>'
        '<span class="partnumber">P{i}</span>'
        '<p class="sr-supplier-name txt-ellipsis" title="ACME - Gears">ACME</p>'
        "</a></div>"
    )
    page1 = "".join(card_tpl.format(i=i) for i in range(40))
    page2 = card_tpl.format(i=40)
    httpx_mock.add_response(
        url=re.compile(r".*/en/search\?Keywords=gear$"), text=page1, status_code=200
    )
    httpx_mock.add_response(
        url=re.compile(r".*/en/search\?Keywords=gear&PageNumber=2$"),
        text=page2,
        status_code=200,
    )
    src = _source()
    results = await src.search("gear", limit=41)
    assert len(results) == 41


# ---------------------------------------------------------------------------
# get / product parsing
# ---------------------------------------------------------------------------


def test_parse_product_page_fields() -> None:
    meta = _parse_product_page(
        PRODUCT_HTML,
        "https://www.traceparts.com/en/product/jiashan-anchi-oilless-washer-jtw1030",
    )
    assert meta["slug"] == "jiashan-anchi-oilless-washer-jtw1030"
    assert meta["part_family_id"] == "50-02022015-087242"
    assert meta["part_family_version"] == "1.2.4"
    assert meta["selection_path"] == "1|1|1|1|1|1|1|"
    assert meta["classification_code"] == "ANCHI"
    assert meta["supplier"] == "Jiashan Anchi Bearing Manufacturing Co.,Ltd."
    assert meta["part_number"] == "JTW-10-30"
    assert meta["token"] == "TOKEN_123"
    assert meta["key"] == "abc123"
    assert meta["formats"] == [
        (33, "3D XML"),
        (21, "STL"),
        (19, "STEP AP214"),
        (4, "IGES"),
    ]
    assert meta["thumbnail"] and meta["thumbnail"].endswith("50-02022015-087242L.gif")


def test_parse_product_page_requires_product_config() -> None:
    with pytest.raises(ValueError):
        _parse_product_page("<html>not a product</html>", "https://x/en/product/nope")


@pytest.mark.asyncio
async def test_get_returns_model_detail_and_caches(httpx_mock) -> None:
    rel = (
        "/en/product/jiashan-anchi-oilless-washer-jtw1030?"
        "CatalogPath=TRACEPARTS%3ATP01002001010007&Product=50-02022015-087242&"
        "PartNumber=JTW-10-30"
    )
    httpx_mock.add_response(url=BASE_URL + rel, text=PRODUCT_HTML, status_code=200)
    src = _source()
    detail = await src.get(encode_model_id(rel))
    assert detail.source == SourceName.TRACEPARTS
    assert detail.id == "jiashan-anchi-oilless-washer-jtw1030"
    assert detail.title == "Oilless Thrust Washer JTW-10-30"
    assert detail.creator == "Jiashan Anchi Bearing Manufacturing Co.,Ltd."
    assert detail.thumbnail_url and "50-02022015-087242L.gif" in detail.thumbnail_url
    assert detail.images == [detail.thumbnail_url]
    assert "JTW-10-30" in detail.tags
    assert "proprietary" in (detail.license or "").lower()
    assert "jiashan-anchi-oilless-washer-jtw1030" in src._product_cache
    # second call uses cache and does not issue another HTTP request
    detail2 = await src.get(encode_model_id(rel))
    assert detail2.id == detail.id
    assert len(httpx_mock.get_requests()) == 1


@pytest.mark.asyncio
async def test_get_accepts_full_url(httpx_mock) -> None:
    url = (
        "https://www.traceparts.com/en/product/jiashan-anchi-oilless-washer-jtw1030?"
        "CatalogPath=TRACEPARTS%3ATP01002001010007&Product=50-02022015-087242&"
        "PartNumber=JTW-10-30"
    )
    httpx_mock.add_response(url=url, text=PRODUCT_HTML, status_code=200)
    detail = await _source().get(url)
    assert detail.source == SourceName.TRACEPARTS


# ---------------------------------------------------------------------------
# download_files (CAD request flow)
# ---------------------------------------------------------------------------


def _add_product(httpx_mock) -> str:
    rel = (
        "/en/product/jiashan-anchi-oilless-washer-jtw1030?"
        "CatalogPath=TRACEPARTS%3ATP01002001010007&Product=50-02022015-087242&"
        "PartNumber=JTW-10-30"
    )
    httpx_mock.add_response(url=BASE_URL + rel, text=PRODUCT_HTML, status_code=200)
    return encode_model_id(rel)


@pytest.mark.asyncio
async def test_download_files_requests_cad_and_extracts_zip(
    httpx_mock, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("STLHUNT_TRACEPARTS_POLL_SECONDS", "0")
    model_id = _add_product(httpx_mock)
    src = _source()
    detail = await src.get(model_id)

    cad_req_response = {
        "id": None,
        "productFamilyId": "50-02022015-087242",
        "productFamilyVersion": "1.2.4",
        "productPartNumberSelectionPath": "1|1|1|1|1|1|1|",
        "cadFormatId": 21,
        "cadFormatName": "STL",
        "state": 1,
        "action": 1,
        "url": SIGNED_URL,
    }
    httpx_mock.add_response(
        url=REQUEST_CAD_URL, method="POST", json=cad_req_response, status_code=200
    )
    httpx_mock.add_response(url=DOWNLOAD_CAD_URL, method="POST", text=SIGNED_URL, status_code=200)
    httpx_mock.add_response(
        url=SIGNED_URL,
        method="GET",
        content=_zip_bytes(
            {
                "washer_jtw-10-30.stl": b"solid washer\nendsolid\n",
                "docs/info.txt": b"catalog info",
            }
        ),
        status_code=200,
    )
    paths = await src.download_files(detail, tmp_path / "out")
    assert sorted(p.relative_to(tmp_path / "out").as_posix() for p in paths) == [
        "docs/info.txt",
        "washer_jtw-10-30.stl",
    ]
    assert (tmp_path / "out" / "washer_jtw-10-30.stl").read_bytes().startswith(b"solid")

    requests = httpx_mock.get_requests()
    req_calls = [r for r in requests if str(r.url) == REQUEST_CAD_URL]
    assert len(req_calls) == 1
    payload = json.loads(req_calls[0].content)
    assert payload["cadFormatId"] == 21
    assert payload["productFamilyId"] == "50-02022015-087242"
    assert payload["productClassificationCode"] == "ANCHI"
    assert payload["action"] == 1
    # x-token header from product PageParameters
    assert req_calls[0].headers["x-token-abc123"] == "TOKEN_123"


@pytest.mark.asyncio
async def test_download_files_preferred_format_and_polling(
    httpx_mock, tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("STLHUNT_TRACEPARTS_POLL_SECONDS", "0")
    model_id = _add_product(httpx_mock)
    src = _source()
    src.preferred_format = "step"
    detail = await src.get(model_id)
    pending = {"id": None, "state": 0, "jobId": 197639630}
    ready = {"id": 1, "state": 1, "action": 1, "url": SIGNED_URL}
    httpx_mock.add_response(url=REQUEST_CAD_URL, method="POST", json=pending, status_code=200)
    httpx_mock.add_response(url=REQUEST_CAD_URL, method="POST", json=ready, status_code=200)
    httpx_mock.add_response(url=DOWNLOAD_CAD_URL, method="POST", text=SIGNED_URL, status_code=200)
    httpx_mock.add_response(url=SIGNED_URL, method="GET", content=_zip_bytes({"part.step": b"ISO"}))
    paths = await src.download_files(detail, tmp_path)
    assert [p.name for p in paths] == ["part.step"]
    req_calls = [r for r in httpx_mock.get_requests() if str(r.url) == REQUEST_CAD_URL]
    assert len(req_calls) == 2
    payload = json.loads(req_calls[0].content)
    assert payload["cadFormatId"] == 19
    assert payload["cadFormatName"] == "STEP AP214"


@pytest.mark.asyncio
async def test_download_files_format_override(httpx_mock, tmp_path: Path) -> None:
    model_id = _add_product(httpx_mock)
    src = _source()
    detail = await src.get(model_id)
    ready = {"id": 1, "state": 1, "action": 1, "url": SIGNED_URL}
    httpx_mock.add_response(url=REQUEST_CAD_URL, method="POST", json=ready, status_code=200)
    httpx_mock.add_response(url=DOWNLOAD_CAD_URL, method="POST", text=SIGNED_URL, status_code=200)
    httpx_mock.add_response(url=SIGNED_URL, method="GET", content=_zip_bytes({"part.igs": b"IGES"}))
    paths = await src.download_files(detail, tmp_path, format_name="iges")
    assert [p.name for p in paths] == ["part.igs"]


@pytest.mark.asyncio
async def test_download_files_download_url_json_variant(httpx_mock, tmp_path: Path) -> None:
    model_id = _add_product(httpx_mock)
    src = _source()
    detail = await src.get(model_id)
    ready = {"id": 1, "state": 1, "action": 1, "url": SIGNED_URL}
    httpx_mock.add_response(url=REQUEST_CAD_URL, method="POST", json=ready, status_code=200)
    httpx_mock.add_response(url=DOWNLOAD_CAD_URL, method="POST", json=SIGNED_URL, status_code=200)
    httpx_mock.add_response(url=SIGNED_URL, method="GET", content=_zip_bytes({"part.stl": b"STL"}))
    paths = await src.download_files(detail, tmp_path)
    assert [p.name for p in paths] == ["part.stl"]


@pytest.mark.asyncio
async def test_download_files_error_state(httpx_mock, tmp_path: Path) -> None:
    model_id = _add_product(httpx_mock)
    src = _source()
    detail = await src.get(model_id)
    httpx_mock.add_response(
        url=REQUEST_CAD_URL,
        method="POST",
        json={"state": -1},
        status_code=200,
    )
    with pytest.raises(RuntimeError, match="state=-1"):
        await src.download_files(detail, tmp_path)


@pytest.mark.asyncio
async def test_download_files_checkpoint(httpx_mock, tmp_path: Path) -> None:
    model_id = _add_product(httpx_mock)
    src = _source()
    detail = await src.get(model_id)
    httpx_mock.add_response(
        url=REQUEST_CAD_URL,
        method="POST",
        text="<title>CheckPoint</title>Please correctly complete the captcha",
        status_code=200,
    )
    with pytest.raises(TracePartsVerificationError):
        await src.download_files(detail, tmp_path)


# ---------------------------------------------------------------------------
# availability / zip safety
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_requires_session_cookie() -> None:
    assert await _source("apollo_auth=x").is_available() is True
    assert await _source(None).is_available() is False


@pytest.mark.asyncio
async def test_missing_session_raises() -> None:
    src = _source(None)
    with pytest.raises(TracePartsVerificationError, match="not configured"):
        await src.search("bearing")


def test_safe_extract_rejects_traversal(tmp_path: Path) -> None:
    bad_zip = tmp_path / "bad.zip"
    bad_zip.write_bytes(_zip_bytes({"../evil.stl": b"x"}))
    with pytest.raises(ValueError, match="Unsafe path"):
        _safe_extract_zip(bad_zip, tmp_path / "out")


def test_source_prefers_unified_store_session_over_stale_config() -> None:
    from stlhunt.config import Config
    from stlhunt.session_store import CookieStore

    cfg = Config.load()
    cfg.traceparts_session_cookie = "apollo_auth=stale; stale-extra=old"
    cfg.save()
    store = CookieStore()
    store.add("apollo_auth", "fresh", ".traceparts.com")
    store.add("aws-waf-token", "waf-fresh", ".www.traceparts.com")
    store.save()

    src = TracePartsSource()
    assert src.session_cookie is not None
    assert "apollo_auth=fresh" in src.session_cookie
    assert "aws-waf-token=waf-fresh" in src.session_cookie
    assert "stale-extra" not in src.session_cookie


@pytest.mark.asyncio
async def test_cookie_rotation_persists_to_store_and_config(httpx_mock) -> None:
    from stlhunt.config import Config
    from stlhunt.session_store import CookieStore

    cfg = Config.load()
    cfg.traceparts_session_cookie = "apollo_auth=auth; tp_hv=hv; aws-waf-token=old"
    cfg.save()
    store = CookieStore()
    store.add("apollo_auth", "auth", ".traceparts.com")
    store.add("tp_hv", "hv", ".traceparts.com")
    store.add("aws-waf-token", "old", ".traceparts.com")
    store.save()

    httpx_mock.add_response(
        url=re.compile(r"https://www\.traceparts\.com/en/search\?Keywords=bearing.*"),
        text=SEARCH_HTML,
        headers=[
            ("set-cookie", "aws-waf-token=rotated; Domain=.www.traceparts.com; Path=/; Secure")
        ],
        status_code=200,
    )
    src = TracePartsSource()
    results = await src.search("bearing", limit=1)
    assert len(results) == 1
    assert src._cookies.get("aws-waf-token") == "rotated"

    reloaded = CookieStore()
    header = reloaded.header_for_url("https://www.traceparts.com/en/search")
    assert "aws-waf-token=rotated" in header
    assert "aws-waf-token=old" not in header
    cfg_after = Config.load()
    assert cfg_after.traceparts_session_cookie is not None
    assert "aws-waf-token=rotated" in cfg_after.traceparts_session_cookie
    assert "aws-waf-token=old" not in cfg_after.traceparts_session_cookie
