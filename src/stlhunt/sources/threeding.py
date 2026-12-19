"""Threeding source adapter — public server-rendered HTML search and model pages.

Threeding (https://www.threeding.com) is a 3D-model marketplace/community.
It has no public JSON API: search results are rendered as HTML cards at
``/category/all?keyword=<q>&page=<n>`` (24 cards per fixed server-rendered
page; the site ignores ``per_page``/``limit``/``page_size`` parameters) and
model pages live at ``/3d-model/<numeric-id>-<slug>``.

Search cards expose the numeric model id, title, thumbnail, creator and price.
Likes/downloads are not shown publicly, and file downloads require signing in
to a Threeding account, so :meth:`ThreedingSource.get` parses the public detail
page (description, tags, category, images, file format/size, upload date,
price, license label) and leaves ``ModelDetail.files`` empty with a note.

A bare numeric id does not resolve directly (``/3d-model/<id>`` is 404); the
server 301-redirects ``/3d-model/<id>-model`` to the canonical slug URL, which
the HTTP client follows automatically.
"""

from __future__ import annotations

import html as html_lib
import logging
import math
import re
import urllib.parse
from datetime import datetime

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://www.threeding.com"
SEARCH_URL = f"{BASE_URL}/category/all"
MODEL_URL = f"{BASE_URL}/3d-model"

# Fixed server-rendered page size observed on /category/all (per_page, limit
# and page_size query params are ignored by the site).
DEFAULT_PAGE_SIZE = 24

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

_FILES_NOTE = "(files require signing in to a Threeding account to download from threeding.com)"

_ITEM_MARKER_RE = re.compile(r'<div\s+class="item"\s*>', re.I)
_ANCHOR_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_IMG_RE = re.compile(r"<img\b([^>]*?)/?>", re.I | re.S)
_ATTR_RE = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_WS_RE = re.compile(r"\s+")
_PRICE_RE = re.compile(r'<p\s+class="price"\s*>(.*?)</p>', re.I | re.S)
_MODEL_PATH_RE = re.compile(r"/3d-model/(\d+)(?:-([^/?#]+))?")
_DIGITS_RE = re.compile(r"^\d+$")


def _attrs(tag_inner: str) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(tag_inner):
        name = match.group(1).lower()
        value = match.group(2) if match.group(2) is not None else match.group(3)
        attrs[name] = html_lib.unescape(value or "")
    return attrs


def _clean_text(fragment: str) -> str:
    return _WS_RE.sub(" ", html_lib.unescape(_TAG_RE.sub(" ", fragment or ""))).strip()


def _meta_content(html_text: str, key: str) -> str | None:
    pattern = re.compile(r"<meta\b([^>]*?)/?>", re.I | re.S)
    for match in pattern.finditer(html_text):
        attrs = _attrs(match.group(1))
        if attrs.get("property") == key or attrs.get("name") == key:
            content = attrs.get("content")
            if content:
                return html_lib.unescape(content).strip()
    return None


def _absolute_url(value: str) -> str:
    return urllib.parse.urljoin(BASE_URL + "/", html_lib.unescape(value).strip())


def _parse_size_bytes(size_text: str | None) -> int | None:
    if not size_text:
        return None
    match = re.search(r"([\d.]+)\s*(B|KB|MB|GB|TB)\b", size_text, re.I)
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    units = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}
    return int(number * units[match.group(2).lower()])


def _parse_price_number(price_text: str | None) -> float | None:
    if not price_text:
        return None
    text = price_text.strip()
    if text.lower() == "free":
        return 0.0
    match = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", text)
    if not match:
        match = re.search(r"([\d,]+(?:\.\d+)?)", text)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_us_date(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.strptime(value.strip(), "%m/%d/%Y")
    except ValueError:
        return None


def _extract_thumbnail(chunk: str) -> str | None:
    for match in _IMG_RE.finditer(chunk):
        attrs = _attrs(match.group(1))
        classes = attrs.get("class", "").split()
        src = attrs.get("src", "").strip()
        if not src:
            continue
        if "bottom" in classes:
            return _absolute_url(src)
    for match in _IMG_RE.finditer(chunk):
        attrs = _attrs(match.group(1))
        src = attrs.get("src", "").strip()
        if src:
            return _absolute_url(src)
    return None


def _parse_card_chunk(chunk: str) -> SearchResult | None:
    model_path: str | None = None
    title: str | None = None
    title_end = -1

    # Prefer the title anchor (class contains "title"); fall back to the first
    # anchor pointing at /3d-model/.
    for match in _ANCHOR_RE.finditer(chunk):
        attrs = _attrs(match.group(1))
        href = attrs.get("href", "")
        if "/3d-model/" not in href:
            continue
        clean = _clean_text(match.group(2))
        if model_path is None:
            model_path = href
        if "title" in attrs.get("class", "").split() and clean:
            title = clean
            title_end = match.end()
            break
    if model_path is None:
        return None

    path_parts = urllib.parse.urlsplit(model_path)
    id_match = _MODEL_PATH_RE.search(path_parts.path)
    if not id_match:
        return None
    model_id = id_match.group(1)

    url = _absolute_url(model_path)
    if not title:
        title = id_match.group(2) or model_id
        img_alt = None
        for match in _IMG_RE.finditer(chunk):
            attrs = _attrs(match.group(1))
            if attrs.get("alt"):
                img_alt = attrs["alt"].strip()
                break
        if img_alt:
            title = img_alt
        if title_end == -1:
            title_end = 0

    creator: str | None = None
    price_match = _PRICE_RE.search(chunk)
    if title_end:
        tail = chunk[title_end : price_match.start() if price_match else len(chunk)]
        creator_text = _clean_text(tail)
        if creator_text:
            creator = creator_text

    return SearchResult(
        id=model_id,
        source=SourceName.THREEDING,
        title=title,
        url=url,
        thumbnail_url=_extract_thumbnail(chunk),
        creator=creator,
        likes=0,
        downloads=0,
        tags=[],
    )


def _parse_search_cards(html_text: str) -> list[SearchResult]:
    """Parse server-rendered Threeding model cards from a listing page."""
    markers = list(_ITEM_MARKER_RE.finditer(html_text))
    results: list[SearchResult] = []
    seen: set[str] = set()
    for idx, marker in enumerate(markers):
        start = marker.end()
        end = markers[idx + 1].start() if idx + 1 < len(markers) else len(html_text)
        section_end = html_text.find("</section>", start, end)
        if section_end != -1:
            end = section_end
        chunk = html_text[start:end]
        try:
            card = _parse_card_chunk(chunk)
        except Exception as exc:
            logger.debug("Threeding: skipping malformed card: %s", exc)
            continue
        if card is None or card.id in seen:
            continue
        seen.add(card.id)
        results.append(card)
    return results


def _parse_detail_field(html_text: str, div_id: str, label: str) -> str | None:
    pattern = re.compile(
        rf'<div\s+id="{re.escape(div_id)}">.*?{re.escape(label)}:\s*<b>(.*?)</b>',
        re.I | re.S,
    )
    match = pattern.search(html_text)
    if not match:
        return None
    text = _clean_text(match.group(1))
    return text or None


def _parse_description(html_text: str) -> str | None:
    start_marker = '<div class="model-single-description">'
    start = html_text.find(start_marker)
    if start == -1:
        return _meta_content(html_text, "og:description") or _meta_content(html_text, "description")
    end = html_text.find('<div class="model-single-tag">', start)
    if end == -1:
        end = html_text.find('<div class="report-this-design"', start)
    if end == -1:
        end = len(html_text)
    block = html_text[start:end]
    block = re.sub(
        r'<div\s+class="model-single-description-title">.*?</div>',
        "",
        block,
        count=1,
        flags=re.I | re.S,
    )
    block = _BR_RE.sub("\n", block)
    block = _TAG_RE.sub("\n", block)
    block = html_lib.unescape(block)
    lines = [_WS_RE.sub(" ", line).strip() for line in block.splitlines()]
    text = "\n".join(line for line in lines if line)
    return text or _meta_content(html_text, "og:description")


def _parse_tags(html_text: str) -> list[str]:
    start = html_text.find('<div class="model-single-tag">')
    if start == -1:
        return []
    end = html_text.find("</ul>", start)
    block = html_text[start : end + 5 if end != -1 else len(html_text)]
    tags: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r"<li\b[^>]*>(.*?)</li>", block, re.I | re.S):
        tag = _clean_text(match.group(1))
        if tag and tag not in seen:
            seen.add(tag)
            tags.append(tag)
    return tags


def _parse_categories(html_text: str) -> list[str]:
    breadcrumb = re.search(r'<ol\s+class="breadcrumb".*?</ol>', html_text, re.I | re.S)
    if not breadcrumb:
        return []
    categories: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(
        r'<a\b[^>]*href="/category/[^"]*"[^>]*>(.*?)</a>',
        breadcrumb.group(0),
        re.I | re.S,
    ):
        label = _clean_text(match.group(1))
        if label and label not in seen:
            seen.add(label)
            categories.append(label)
    return categories


def _parse_images(html_text: str) -> list[str]:
    images: list[str] = []
    seen: set[str] = set()
    start = html_text.find('<div class="model-gallery">')
    if start != -1:
        end = html_text.find('<div class="model-gallery-navigation', start)
        if end == -1:
            end = html_text.find("</section>", start)
        block = html_text[start : end if end != -1 else len(html_text)]
        for match in _IMG_RE.finditer(block):
            attrs = _attrs(match.group(1))
            src = attrs.get("src", "").strip()
            if not src:
                continue
            url = _absolute_url(src)
            if url not in seen:
                seen.add(url)
                images.append(url)
    og_image = _meta_content(html_text, "og:image")
    if og_image:
        url = _absolute_url(og_image)
        if url not in seen:
            seen.add(url)
            images.append(url)
    return images


def _parse_creator(html_text: str) -> str | None:
    match = re.search(
        r'<div\s+id="seller-details">.*?<a\b[^>]*href="/designer/[^"]*"[^>]*>(.*?)</a>',
        html_text,
        re.I | re.S,
    )
    if not match:
        return None
    creator = _clean_text(match.group(1))
    return creator or None


def _parse_license_type(html_text: str) -> str | None:
    match = re.search(
        r'<select\b[^>]*name="license_id"[^>]*>(.*?)</select>',
        html_text,
        re.I | re.S,
    )
    if not match:
        return None
    option = re.search(r"<option\b[^>]*>(.*?)</option>", match.group(1), re.I | re.S)
    if not option:
        return None
    label = _clean_text(option.group(1))
    return label or None


def _parse_canonical(html_text: str) -> str | None:
    for match in re.finditer(r"<link\b([^>]*?)/?>", html_text, re.I | re.S):
        attrs = _attrs(match.group(1))
        if attrs.get("rel") == "canonical" and attrs.get("href"):
            return _absolute_url(attrs["href"])
    return None


def _parse_model_detail(model_id: str, request_url: str, html_text: str) -> ModelDetail:
    h1_match = re.search(r"<h1\b[^>]*>(.*?)</h1>", html_text, re.I | re.S)
    title = _clean_text(h1_match.group(1)) if h1_match else ""
    if not title:
        og_title = _meta_content(html_text, "og:title")
        if og_title:
            title = re.sub(r"\s*-\s*Threeding\s*$", "", og_title).strip()
    if not title:
        title_match = re.search(r"<title\b[^>]*>(.*?)</title>", html_text, re.I | re.S)
        if title_match:
            title = re.sub(r"\s*-\s*Threeding\s*$", "", _clean_text(title_match.group(1))).strip()
    if not title:
        raise ValueError(f"Threeding model {model_id!r} could not be parsed (no title found)")

    id_match = re.search(r"ID:\s*(\d+)", html_text)
    page_id = id_match.group(1) if id_match else None
    normalized = _normalize_model_id(model_id)
    leading_id = re.match(r"(\d+)", normalized)
    numeric_id = page_id or (leading_id.group(1) if leading_id else None) or normalized

    price_match = re.search(r'<div\s+id="model-price">(.*?)</div>', html_text, re.I | re.S)
    price = _clean_text(price_match.group(1)) if price_match else None
    price = price or None

    description = _parse_description(html_text)
    if description:
        description = f"{description}\n\n{_FILES_NOTE}"
    else:
        description = _FILES_NOTE

    images = _parse_images(html_text)
    thumbnail = _meta_content(html_text, "og:image") or (images[0] if images else None)
    if thumbnail:
        thumbnail = _absolute_url(thumbnail)

    file_format = _parse_detail_field(html_text, "file-format", "File format")
    file_size = _parse_detail_field(html_text, "file-size", "File size")
    upload_date = _parse_detail_field(html_text, "upload-date", "Upload date")
    last_update = _parse_detail_field(html_text, "last-update", "Last update")
    texture_text = _parse_detail_field(html_text, "texture", "Texture")
    multipart_text = _parse_detail_field(html_text, "multipart-model", "Multipart model")

    viewer_match = re.search(r"var\s+__thr3dv\s*=\s*\[(.*?)\]", html_text, re.S)
    viewer_model_url = None
    if viewer_match:
        first = re.search(r'"(https:[^"]+)"', viewer_match.group(1))
        if first:
            viewer_model_url = html_lib.unescape(first.group(1)).replace("\\/", "/")

    canonical = _parse_canonical(html_text)
    url = canonical or request_url

    related_models: list[dict] = []
    related_start = html_text.find('<section class="model-seller-more">')
    if related_start != -1:
        for card in _parse_search_cards(html_text[related_start:]):
            related_models.append(
                {
                    "id": card.id,
                    "title": card.title,
                    "url": card.url,
                    "thumbnail_url": card.thumbnail_url,
                    "creator": card.creator,
                }
            )

    license_type = _parse_license_type(html_text)

    return ModelDetail(
        id=numeric_id,
        source=SourceName.THREEDING,
        title=title,
        description=description,
        url=url,
        thumbnail_url=thumbnail,
        creator=_parse_creator(html_text),
        license=license_type,
        likes=0,
        downloads=0,
        created_at=_parse_us_date(upload_date),
        tags=_parse_tags(html_text),
        files=[],
        images=images,
        categories=_parse_categories(html_text),
        softwares=[],
        comments=[],
        related_models=related_models,
        metadata={
            "numeric_id": numeric_id,
            "price": price,
            "price_numeric": _parse_price_number(price),
            "price_currency": "USD",
            "license_type": license_type,
            "file_format": file_format,
            "file_size": file_size,
            "file_size_bytes": _parse_size_bytes(file_size),
            "texture": (texture_text or "").lower() == "yes",
            "multipart": (multipart_text or "").lower() == "yes",
            "upload_date": upload_date,
            "last_update": last_update,
            "viewer_model_url": viewer_model_url,
            "files_require_login": True,
        },
    )


def _normalize_model_id(model_id: str) -> str:
    """Accept a numeric id, ``numeric-slug``, URL, or ``threeding:<id>``."""
    value = (model_id or "").strip()
    if not value:
        raise ValueError(f"Invalid Threeding model id: {model_id!r}")
    if value.startswith("threeding:"):
        value = value.split(":", 1)[1].strip()
    if "threeding.com" in value:
        match = _MODEL_PATH_RE.search(value)
        if match:
            value = match.group(0).split("/3d-model/", 1)[1]
    value = urllib.parse.unquote(value.split("#", 1)[0].split("?", 1)[0]).strip("/")
    if not value:
        raise ValueError(f"Invalid Threeding model id: {model_id!r}")
    return value


def _detail_path_for(model_id: str) -> str:
    normalized = _normalize_model_id(model_id)
    if _DIGITS_RE.match(normalized):
        # Bare /3d-model/<id> is 404; the site redirects <id>-model to the
        # canonical slug URL.
        return f"{MODEL_URL}/{normalized}-model"
    return f"{MODEL_URL}/{normalized}"


class ThreedingSource(Source):
    """Source adapter for threeding.com using public server-rendered HTML."""

    name = SourceName.THREEDING
    default_page_size = DEFAULT_PAGE_SIZE
    max_page_size = DEFAULT_PAGE_SIZE

    async def is_available(self) -> bool:
        """Public HTML search needs no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Threeding models matching *query*.

        The site renders 24 cards per page and ignores page-size parameters, so
        larger explicit limits are fetched page by page.  Returns an empty list
        (or partial results) on HTTP/parse errors.
        """
        query = (query or "").strip()
        resolved = self.resolve_limit(limit)
        if not query or resolved <= 0:
            return []
        per_page = self.request_page_size(resolved)
        max_pages = max(1, math.ceil(resolved / per_page))

        results: list[SearchResult] = []
        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=True,
                source=SourceName.THREEDING.value,
            ) as client:
                for page in range(1, max_pages + 1):
                    try:
                        response = await client.get_response(
                            SEARCH_URL,
                            params={"keyword": query, "page": page},
                        )
                        html_text = response.text if hasattr(response, "text") else str(response)
                    except httpx.HTTPStatusError as exc:
                        logger.warning(
                            "Threeding search failed (HTTP %d, page %s); returning partial results",
                            exc.response.status_code,
                            page,
                        )
                        break
                    except httpx.HTTPError as exc:
                        logger.warning(
                            "Threeding search failed (HTTP error, page %s): %s", page, exc
                        )
                        break
                    except Exception as exc:
                        logger.warning("Threeding search failed (page %s): %s", page, exc)
                        break

                    try:
                        cards = _parse_search_cards(html_text)
                    except Exception as exc:
                        logger.warning("Threeding search parse failed (page %s): %s", page, exc)
                        break
                    if not cards:
                        break
                    results.extend(cards)
                    if len(results) >= resolved:
                        break
                    if len(cards) < per_page:
                        break
        except Exception as exc:
            logger.warning("Threeding search failed: %s", exc)
            return []

        return results[:resolved]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a Threeding model by id, id-slug or URL."""
        normalized = _normalize_model_id(model_id)
        url = _detail_path_for(model_id)
        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=True,
                source=SourceName.THREEDING.value,
            ) as client:
                response = await client.get_response(url)
                html_text = response.text if hasattr(response, "text") else str(response)
                final_url = str(getattr(response, "url", "") or url)
        except httpx.HTTPStatusError as exc:
            raise ValueError(
                f"Threeding get({model_id!r}) failed: HTTP {exc.response.status_code}"
            ) from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Threeding get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Threeding get({model_id!r}) failed (unexpected): {exc}") from exc

        try:
            detail = _parse_model_detail(normalized, final_url or url, html_text)
            if not _parse_canonical(html_text) and not final_url:
                detail.url = url
            return detail
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"Threeding get({model_id!r}) parse failed: {exc}") from exc
