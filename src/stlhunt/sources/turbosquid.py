"""TurboSquid source adapter — public HTML search + JSON-LD model pages.

TurboSquid (https://www.turbosquid.com) is a large 3D-model marketplace.  It
has no public search API (the documented ``api.turbosquid.com`` v1 API is for
seller publishing and requires an account token), so this adapter reads the
public search HTML at ``/Search/3D-Models`` and the schema.org JSON-LD embedded
in model detail pages.

Search pages default to 50 results and expose a View dropdown with 50 / 100 /
200 (`?size=200`); pagination is `?page_num=N`.  Each card carries the product
id (`data-ts-id`), title, canonical `/3d-models/<slug>-<id>` URL, thumbnail,
formats, price and feature badges (Rigged / Animated / Bundle).  Creator,
description, tags, categories, preview images and specifications come from the
model page's JSON-LD.

The production site is fronted by DataDome, which returns HTTP 403 to plain
HTTP clients unless a browser session is established.  This adapter uses the
repository's browser-impersonating ``HTTPClient`` / ``make_http_client``
(curl_cffi + unified cookies, optional configured proxy) and degrades
gracefully (logs a warning and returns an empty list) when challenged.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import math
import re
import urllib.parse
from datetime import datetime
from typing import Any

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://www.turbosquid.com"
SEARCH_URL = f"{BASE_URL}/Search/3D-Models"

# The search page's View dropdown offers 50 / 100 / 200 results per page and
# defaults to 50.
DEFAULT_PAGE_SIZE = 50
MAX_PAGE_SIZE = 200

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": f"{BASE_URL}/",
}

_FILES_NOTE = (
    "TurboSquid model files require a TurboSquid account/purchase on "
    "turbosquid.com; no direct download URLs are exposed on the public page."
)

_ATTR_RE = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_ITEM_SPLIT_RE = re.compile(r'data-monitor="srp-result-item"')
_IMG_TAG_RE = re.compile(r"<img\b([^>]*?)/?>", re.I | re.S)
_SCRIPT_LD_RE = re.compile(
    r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>',
    re.I | re.S,
)
_META_TAG_RE = re.compile(r"<meta\b([^>]*?)/?>", re.I | re.S)
_TITLE_TAG_RE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.I | re.S)
_FORMATS_DIV_RE = re.compile(r'<div class="formats[^"]*">(.*?)</div>', re.I | re.S)
_SPAN_RE = re.compile(r"<span\b([^>]*)>(.*?)</span>", re.I | re.S)
_BADGE_SPAN_RE = re.compile(
    r'<span\b[^>]*data-search-result-target="([^"]+)"[^>]*>(.*?)</span>',
    re.I | re.S,
)

_CHALLENGE_MARKERS = (
    "please enable js and disable any ad blocker",
    "captcha-delivery.com",
    "#cmsg",
    "var dd={'rt'",
    "var dd = {'rt'",
    "x-datadome",
)

# MIME types seen in schema.org 3DModel.encoding.encodingFormat.
_MIME_SOFTWARE = {
    "application/x-blender": "Blender",
    "application/x-3ds-max": "3ds Max",
    "application/x-maya": "Maya",
    "application/x-cinema4d": "Cinema 4D",
    "application/x-fbx": "FBX",
    "model/obj": "OBJ",
    "model/stl": "STL",
    "application/octet-stream": "Other",
    "application/x-3ds": "3D Studio",
}

_SPEC_KEYS = {
    "Polygon Count": "polygons",
    "Vertex Count": "vertices",
    "Geometry Type": "geometry",
    "Textures": "textures",
    "Materials": "materials",
    "UV Mapped": "uv_mapped",
    "Animated": "animated",
    "Rigged": "rigged",
    "PBR": "pbr",
    "Real-Time": "real_time",
    "TurboSquid Exclusive": "exclusive",
}


def looks_like_challenge(html_text: str) -> bool:
    """Return True when *html_text* is a DataDome/bot-check interstitial."""
    if not html_text:
        return False
    lowered = html_text.lower()
    return any(marker in lowered for marker in _CHALLENGE_MARKERS)


def _clean_text(fragment: str | None) -> str:
    """Strip HTML tags, unescape entities and collapse whitespace."""
    if not fragment:
        return ""
    text = html_lib.unescape(_TAG_RE.sub(" ", fragment))
    return _WS_RE.sub(" ", text.replace("\xa0", " ")).strip()


def _attrs(tag_inner: str) -> dict[str, str]:
    """Parse HTML tag attributes into a lowercase-keyed dict."""
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(tag_inner):
        name = match.group(1).lower()
        value = match.group(2) if match.group(2) is not None else match.group(3)
        attrs[name] = html_lib.unescape(value or "")
    return attrs


def _absolute_url(value: str | None) -> str | None:
    if not value:
        return None
    value = html_lib.unescape(value).strip()
    if not value:
        return None
    if value.startswith("//"):
        value = "https:" + value
    return urllib.parse.urljoin(BASE_URL + "/", value)


def _meta_content(html_text: str, key: str) -> str | None:
    """Return content of a <meta property/name=key> tag."""
    for match in _META_TAG_RE.finditer(html_text):
        attrs = _attrs(match.group(1))
        if attrs.get("property") == key or attrs.get("name") == key:
            content = attrs.get("content")
            if content:
                return html_lib.unescape(content).strip()
    return None


def _extract_thumbnail(chunk: str) -> str | None:
    for match in _IMG_TAG_RE.finditer(chunk):
        attrs = _attrs(match.group(1))
        for key in ("data-src", "src", "srcset"):
            src = attrs.get(key)
            if not src:
                continue
            if key == "srcset":
                src = src.split(",", 1)[0].strip().split(" ", 1)[0]
            if src.startswith("data:"):
                continue
            return _absolute_url(src)
    return None


def _extract_id(chunk: str, url: str | None) -> str | None:
    match = re.search(r'data-ts-id="(\d+)"', chunk)
    if match:
        return match.group(1)
    if url:
        match = re.search(r"-(\d+)(?:[/?#]|$)", url)
        if match:
            return match.group(1)
    return None


def _extract_title(chunk: str, url: str | None) -> str | None:
    for pattern in (
        r'data-click-event-name-value="([^"]*)"',
        r'data-detail-panel-product-name="([^"]*)"',
        r'aria-label="\d+-([^"]*)"',
    ):
        match = re.search(pattern, chunk, re.I)
        if match:
            title = _clean_text(match.group(1))
            if title:
                return title
    for match in _IMG_TAG_RE.finditer(chunk):
        alt = _clean_text(_attrs(match.group(1)).get("alt"))
        if alt:
            return alt
    if url:
        path = urllib.parse.urlparse(url).path.rstrip("/")
        slug = path.rsplit("/", 1)[-1]
        slug = re.sub(r"-\d+$", "", slug)
        if slug:
            return slug.replace("-", " ").strip().title()
    return None


def _extract_formats(chunk: str) -> list[str]:
    match = _FORMATS_DIV_RE.search(chunk)
    if not match:
        return []
    formats: list[str] = []
    for span in _SPAN_RE.finditer(match.group(1)):
        label = _clean_text(span.group(2))
        if not label or re.fullmatch(r"\[\+\d+\]", label):
            continue
        if label not in formats:
            formats.append(label)
    return formats


def _extract_badges(chunk: str) -> list[str]:
    badges: list[str] = []
    for match in _BADGE_SPAN_RE.finditer(chunk):
        key = match.group(1).lower()
        if key in {"header", "footer"}:
            continue
        label = _clean_text(match.group(2))
        if label and label not in badges:
            badges.append(label)
    return badges


def _extract_price_cents(chunk: str) -> int | None:
    match = re.search(r'data-pricing-price-value="([^"]*)"', chunk)
    if not match:
        return None
    raw = match.group(1).strip()
    if not raw:
        return None
    try:
        return int(float(raw))
    except ValueError:
        return None


def _parse_card(chunk: str) -> SearchResult | None:
    url_match = re.search(r'href="([^"]*?/3d-models/[^"]+)"', chunk, re.I)
    url = _absolute_url(url_match.group(1)) if url_match else None
    if not url:
        return None
    item_id = _extract_id(chunk, url)
    if not item_id:
        return None
    title = _extract_title(chunk, url)
    if not title:
        return None
    thumbnail = _extract_thumbnail(chunk)
    formats = _extract_formats(chunk)
    badges = _extract_badges(chunk)
    tags: list[str] = []
    for value in [*formats, *badges]:
        if value not in tags:
            tags.append(value)
    price_cents = _extract_price_cents(chunk)
    is_free = price_cents == 0
    return SearchResult(
        id=item_id,
        source=SourceName.TURBOSQUID,
        title=title,
        url=url,
        thumbnail_url=thumbnail,
        creator=None,
        license="Free" if is_free else None,
        likes=0,
        downloads=0,
        tags=tags,
    )


def parse_turbosquid_search(html_text: str, *, limit: int | None = None) -> list[SearchResult]:
    """Parse TurboSquid search HTML into deduplicated :class:`SearchResult`s."""
    if not html_text or looks_like_challenge(html_text):
        return []
    results: list[SearchResult] = []
    seen_ids: set[str] = set()
    seen_urls: set[str] = set()
    for chunk in _ITEM_SPLIT_RE.split(html_text)[1:]:
        parsed = _parse_card(chunk)
        if parsed is None:
            continue
        if parsed.id in seen_ids or parsed.url in seen_urls:
            continue
        seen_ids.add(parsed.id)
        seen_urls.add(parsed.url)
        results.append(parsed)
        if limit is not None and len(results) >= limit:
            break
    return results


def _iter_json_ld(html_text: str) -> list[Any]:
    objects: list[Any] = []
    for match in _SCRIPT_LD_RE.finditer(html_text or ""):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            objects.append(json.loads(raw))
        except (ValueError, TypeError):
            continue
    return objects


def _find_product_json_ld(html_text: str) -> dict[str, Any] | None:
    for obj in _iter_json_ld(html_text):
        candidates = obj if isinstance(obj, list) else [obj]
        for candidate in candidates:
            if isinstance(candidate, dict) and candidate.get("@type") == "Product":
                return candidate
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def _parse_price(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _additional_properties(node: Any) -> dict[str, Any]:
    props: dict[str, Any] = {}
    if not isinstance(node, dict):
        return props
    for prop in _as_list(node.get("additionalProperty")):
        if isinstance(prop, dict) and prop.get("name"):
            props[str(prop["name"])] = prop.get("value")
    return props


def _software_from_mime(mime: str) -> str:
    lower = mime.lower().strip()
    if lower in _MIME_SOFTWARE:
        return _MIME_SOFTWARE[lower]
    subtype = lower.split("/", 1)[-1]
    subtype = subtype.removeprefix("x-").replace("_", " ").replace("-", " ")
    return subtype.title() or mime


def parse_turbosquid_detail(
    html_text: str,
    *,
    model_id: str,
    requested_url: str,
) -> ModelDetail:
    """Parse a TurboSquid model page's JSON-LD into :class:`ModelDetail`."""
    product = _find_product_json_ld(html_text)
    if product is None:
        # Fallback: basic meta tags, if the page rendered without JSON-LD.
        title = _clean_text(_meta_content(html_text, "og:title"))
        if not title:
            match = _TITLE_TAG_RE.search(html_text or "")
            title = _clean_text(match.group(1)) if match else ""
        if not title:
            raise ValueError(f"TurboSquid detail page for {model_id!r} had no model metadata")
        fallback_image = _absolute_url(_meta_content(html_text, "og:image"))
        return ModelDetail(
            id=model_id,
            source=SourceName.TURBOSQUID,
            title=title,
            url=requested_url,
            description=_clean_text(_meta_content(html_text, "og:description")) or None,
            thumbnail_url=fallback_image,
            images=[fallback_image] if fallback_image else [],
            metadata={"product_id": model_id, "files_note": _FILES_NOTE},
        )

    product_id = str(product.get("productID") or product.get("sku") or model_id)
    title = _clean_text(str(product.get("name") or ""))
    if not title:
        title = (
            _clean_text(_meta_content(html_text, "og:title")) or f"TurboSquid model {product_id}"
        )

    brand = product.get("brand")
    creator = brand.get("name") if isinstance(brand, dict) else None
    subject = product.get("subjectOf")
    if isinstance(subject, dict):
        subject_creator = subject.get("creator")
        if not creator and isinstance(subject_creator, dict):
            creator = subject_creator.get("name")

    offers = product.get("offers")
    if isinstance(offers, list):
        offers = offers[0] if offers else {}
    if not isinstance(offers, dict):
        offers = {}
    price = _parse_price(offers.get("price"))
    currency = offers.get("currency") or offers.get("priceCurrency")
    license_name = offers.get("name") or None
    if price == 0 and not license_name:
        license_name = "Free"

    url = product.get("@id") or offers.get("url") or requested_url
    if isinstance(url, str):
        url = _absolute_url(url) or requested_url
    else:
        url = requested_url

    keywords_raw = product.get("keywords")
    if isinstance(keywords_raw, str):
        keywords = keywords_raw.split(",")
    else:
        keywords = _as_list(keywords_raw)
    tags: list[str] = []
    for keyword in keywords:
        if not isinstance(keyword, str):
            continue
        label = keyword.strip()
        if label and label not in tags:
            tags.append(label)

    categories: list[str] = []
    for category in _as_list(product.get("category")):
        if isinstance(category, str) and category.strip():
            categories.append(category.strip())

    images: list[str] = []
    for image in _as_list(product.get("image")):
        if isinstance(image, str):
            absolute = _absolute_url(image)
            if absolute and absolute not in images:
                images.append(absolute)
    og_image = _absolute_url(_meta_content(html_text, "og:image"))
    if not images and og_image:
        images.append(og_image)
    thumbnail = images[0] if images else og_image

    encoding_formats: list[str] = []
    if isinstance(subject, dict):
        encoding = subject.get("encoding")
        if isinstance(encoding, dict):
            encoding_formats = [
                str(fmt) for fmt in _as_list(encoding.get("encodingFormat")) if isinstance(fmt, str)
            ]
    softwares = []
    for mime in encoding_formats:
        name = _software_from_mime(mime)
        if name not in softwares:
            softwares.append(name)

    props = _additional_properties(subject)
    metadata: dict[str, Any] = {
        "product_id": product_id,
        "price": price,
        "currency": currency,
        "formats": encoding_formats,
        "files_note": _FILES_NOTE,
        "download_requires_account": True,
    }
    for source_key, dest_key in _SPEC_KEYS.items():
        if source_key in props:
            metadata[dest_key] = props[source_key]

    related_models: list[dict[str, Any]] = []
    for entry in _as_list(product.get("isSimilarTo")):
        if not isinstance(entry, dict):
            continue
        item = entry.get("item")
        if not isinstance(item, dict):
            continue
        item_offer = item.get("offers")
        if isinstance(item_offer, list):
            item_offer = item_offer[0] if item_offer else {}
        related_models.append(
            {
                "id": str(item.get("productID") or item.get("sku") or ""),
                "title": _clean_text(str(item.get("name") or "")),
                "url": item.get("url") or item.get("@id"),
                "thumbnail_url": item.get("image"),
                "price": _parse_price(item_offer.get("price"))
                if isinstance(item_offer, dict)
                else None,
            }
        )

    description = _clean_text(str(product.get("description") or "")) or None
    return ModelDetail(
        id=product_id,
        source=SourceName.TURBOSQUID,
        title=title,
        description=description,
        url=url,
        thumbnail_url=thumbnail,
        creator=str(creator) if creator else None,
        license=str(license_name) if license_name else None,
        likes=0,
        downloads=0,
        created_at=_parse_datetime(product.get("releaseDate")),
        tags=tags,
        files=[],
        images=images,
        categories=categories,
        softwares=softwares,
        comments=[],
        related_models=related_models,
        metadata=metadata,
    )


class TurboSquidSource(Source):
    """Source adapter for TurboSquid public search pages and model pages."""

    name = SourceName.TURBOSQUID
    default_page_size = DEFAULT_PAGE_SIZE
    max_page_size = MAX_PAGE_SIZE

    async def is_available(self) -> bool:
        """Always available — TurboSquid public pages require no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search TurboSquid public models for *query*.

        Returns an empty list on HTTP, bot-challenge, or parse errors so a
        blocked or unavailable TurboSquid never aborts a multi-source search.
        """
        query = (query or "").strip()
        limit = self.resolve_limit(limit)
        if not query or limit <= 0:
            return []
        page_size = self.request_page_size(limit)
        max_pages = max(1, math.ceil(limit / page_size))

        results: list[SearchResult] = []
        seen_ids: set[str] = set()
        seen_urls: set[str] = set()

        for page in range(1, max_pages + 1):
            params: dict[str, Any] = {
                "keyword": query,
                "media_typeid": "2",
                "size": page_size,
            }
            if page > 1:
                params["page_num"] = page

            try:
                async with make_http_client(
                    headers=_HEADERS,
                    use_proxy=True,
                    source=SourceName.TURBOSQUID.value,
                ) as client:
                    response = await client.get_response(SEARCH_URL, params=params)
                html_text = response.text
            except httpx.HTTPStatusError as exc:
                status = exc.response.status_code
                if status in (403, 429):
                    logger.warning(
                        "TurboSquid search blocked (HTTP %d; DataDome bot challenge or rate limit); "
                        "returning empty results",
                        status,
                    )
                else:
                    logger.warning(
                        "TurboSquid search failed (HTTP %d); returning empty results", status
                    )
                return results
            except httpx.HTTPError as exc:
                logger.warning(
                    "TurboSquid search failed (HTTP error): %s; returning empty results", exc
                )
                return results
            except Exception as exc:
                logger.warning(
                    "TurboSquid search failed (unexpected error): %s; returning empty results", exc
                )
                return results

            if looks_like_challenge(html_text):
                logger.warning(
                    "TurboSquid search blocked by DataDome bot challenge; returning empty results"
                )
                return results

            page_results = parse_turbosquid_search(html_text)
            added = 0
            for result in page_results:
                if result.id in seen_ids or result.url in seen_urls:
                    continue
                seen_ids.add(result.id)
                seen_urls.add(result.url)
                results.append(result)
                added += 1
                if len(results) >= limit:
                    break

            if len(results) >= limit:
                break
            if not page_results or added == 0:
                break
            if len(page_results) < page_size:
                break

        return results[:limit]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch model details from a TurboSquid product page.

        Accepts a numeric product ID (resolved through TurboSquid's legacy
        FullPreview redirect) or a full ``/3d-models/<slug>-<id>`` URL.
        """
        value = (model_id or "").strip()
        if not value:
            raise ValueError("TurboSquid model reference is empty")

        if value.startswith(("http://", "https://")):
            parsed = urllib.parse.urlparse(value)
            host = parsed.netloc.lower()
            if host != "turbosquid.com" and not host.endswith(".turbosquid.com"):
                raise ValueError(f"TurboSquid ref {model_id!r} is not a turbosquid.com URL")
            url = value
        elif value.startswith("/"):
            url = f"{BASE_URL}{value}"
        elif value.lower().startswith(("3d-models/", "fullpreview/")):
            url = f"{BASE_URL}/{value}"
        elif value.isdigit():
            url = f"{BASE_URL}/FullPreview/Index.cfm/ID/{value}"
        else:
            raise ValueError(
                f"TurboSquid ref {model_id!r} is not a numeric product ID or model URL"
            )

        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=True,
                source=SourceName.TURBOSQUID.value,
            ) as client:
                response = await client.get_response(url)
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if status in (403, 429):
                raise ValueError(
                    f"TurboSquid get({model_id!r}) blocked (HTTP {status}; "
                    "DataDome bot challenge or rate limit)"
                ) from exc
            raise ValueError(f"TurboSquid get({model_id!r}) failed: HTTP {status}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"TurboSquid get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"TurboSquid get({model_id!r}) failed: {exc}") from exc

        try:
            body = response.text
        except Exception:
            body = ""
        if looks_like_challenge(body):
            raise ValueError("TurboSquid blocked the request with a DataDome bot challenge")

        final_url = str(getattr(response, "url", url) or url)
        try:
            return parse_turbosquid_detail(body, model_id=value, requested_url=final_url)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"TurboSquid get({model_id!r}) parse failed: {exc}") from exc
