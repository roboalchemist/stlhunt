"""Pinshape source adapter — public search API + item detail HTML.

Pinshape's browse page (``/items?search=...``) is backed by a public JSON
endpoint at ``GET https://pinshape.com/api/items/search`` which returns an
HTML item-card fragment plus pagination metadata.  The website natural page
size is 12 items (the infinite-scroll batch size and API default); the API
honours larger ``per_page`` values, so requests are capped at
``max_page_size`` to keep responses bounded.

Item details come from the public HTML item page (``/items/<id>``).  Individual
file downloads (``/download/<id>`` and ``/items/.../download/file/...``)
generally require a Pinshape login, but STL files are also served publicly at
``https://pinshape.com/stl/<filename>`` and that public URL is used when
available.

All network calls go through the repo's shared ``HTTPClient`` /
``make_http_client`` (curl_cffi impersonation + unified cookie store); search
errors degrade gracefully to an empty list.
"""

from __future__ import annotations

import html
import logging
import re
import urllib.parse

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://pinshape.com"
API_SEARCH_URL = f"{BASE_URL}/api/items/search"
ITEMS_URL = f"{BASE_URL}/items"

_FILE_EXT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_CARD_START_RE = re.compile(r'<div class="card card-item\b')
_FILE_ROW_RE = re.compile(
    r'<div class="d-flex align-items-center justify-content-between mb-3 p-3 border rounded"'
)
_IMG_TAG_RE = re.compile(r"<img\b[^>]*>", re.S)


# ---------------------------------------------------------------------------
# Parsing helpers
# ---------------------------------------------------------------------------


def _clean_text(value: str | None, *, multiline: bool = False) -> str:
    """Strip HTML tags/entities and normalize whitespace."""
    if not value:
        return ""
    value = re.sub(r"(?i)<br\s*/?>", "\n", value)
    value = re.sub(r"(?i)</p\s*>", "\n", value)
    value = re.sub(r"<[^>]+>", " ", value)
    value = html.unescape(value)
    if multiline:
        lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in value.splitlines()]
        return "\n".join(line for line in lines if line).strip()
    return re.sub(r"\s+", " ", value).strip()


def _extract_attr(tag: str, name: str) -> str | None:
    """Extract an attribute value from an HTML tag or fragment."""
    match = re.search(rf'\b{re.escape(name)}\s*=\s*"([^"]*)"', tag, re.S)
    if not match:
        match = re.search(rf"\b{re.escape(name)}\s*=\s*'([^']*)'", tag, re.S)
    return html.unescape(match.group(1)) if match else None


def _absolute_url(url: str | None) -> str | None:
    """Normalize protocol-relative and root-relative Pinshape URLs."""
    if not url:
        return None
    url = url.strip()
    if not url:
        return None
    if url.startswith("//"):
        return "https:" + url
    if url.startswith("/"):
        return BASE_URL + url
    return url


def _parse_int(value: str | None) -> int:
    """Parse a possibly comma-formatted integer, returning 0 on failure."""
    if not value:
        return 0
    match = re.search(r"[\d,]+", value)
    if not match:
        return 0
    try:
        return int(match.group(0).replace(",", ""))
    except ValueError:
        return 0


def _parse_size_bytes(value: str | None) -> int | None:
    """Convert a human-readable file size such as ``6.0 MB`` to bytes."""
    if not value:
        return None
    match = re.search(
        r"([\d.,]+)\s*(bytes?|[KMGT]?B)\b",
        html.unescape(value),
        re.I,
    )
    if not match:
        return None
    try:
        number = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    unit = match.group(2).upper()
    multiplier = {
        "B": 1,
        "BYTE": 1,
        "BYTES": 1,
        "KB": 1024,
        "MB": 1024**2,
        "GB": 1024**3,
        "TB": 1024**4,
    }.get(unit)
    if multiplier is None:
        return None
    return int(number * multiplier)


def _detect_format(filename: str) -> FileFormat:
    """Infer FileFormat from a filename extension."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else filename.lower()
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _parse_card_block(block: str) -> SearchResult | None:
    """Parse one item card HTML block into a SearchResult.

    Returns ``None`` for malformed blocks and promoted featured-product cards
    (which use ``href="#"`` instead of an item link).
    """
    try:
        link_match = re.search(r'href="(/items/(\d+)(?:-([^"?#]+))?)"', block)
        if not link_match:
            return None

        raw_path, item_id, slug = link_match.groups()
        title_match = re.search(
            r'<h5[^>]*class="[^"]*card-title[^"]*"[^>]*>(.*?)</h5>', block, re.S
        )
        title = _clean_text(title_match.group(1)) if title_match else ""

        desc_match = re.search(r'<p[^>]*class="[^"]*card-text[^"]*"[^>]*>(.*?)</p>', block, re.S)
        description = _clean_text(desc_match.group(1)) if desc_match else ""
        if not description:
            description = None

        thumbnail_url = None
        for tag in _IMG_TAG_RE.findall(block):
            classes = _extract_attr(tag, "class") or ""
            if "card-img-top" not in classes or "item-image" not in classes:
                continue
            raw_thumb = _extract_attr(tag, "src")
            if not raw_thumb:
                srcset = _extract_attr(tag, "srcset") or ""
                srcset_match = re.search(r"(\S+)\s+\d+w", srcset)
                raw_thumb = srcset_match.group(1) if srcset_match else None
            thumbnail_url = _absolute_url(raw_thumb)
            break

        creator = None
        creator_match = re.search(
            r'<span[^>]*class="[^"]*designer-name[^"]*"[^>]*>(.*?)</span>', block, re.S
        )
        if creator_match:
            cleaned_creator = _clean_text(creator_match.group(1))
            if cleaned_creator.lower().startswith("by "):
                cleaned_creator = cleaned_creator[3:].strip()
            creator = cleaned_creator or None

        likes_match = re.search(r"likes-count[^>]*>\s*([\d,]+)", block)
        likes = _parse_int(likes_match.group(1)) if likes_match else 0

        downloads_match = re.search(r"bi-download[^>]*>\s*</i>\s*([\d,]+)", block)
        downloads = _parse_int(downloads_match.group(1)) if downloads_match else 0

        url = f"{BASE_URL}{raw_path}"
        if not slug:
            url = f"{ITEMS_URL}/{item_id}"

        return SearchResult(
            id=item_id,
            source=SourceName.PINSHAPE,
            title=title,
            description=description,
            url=url,
            thumbnail_url=thumbnail_url,
            creator=creator,
            likes=likes,
            downloads=downloads,
            tags=[],
        )
    except Exception as exc:  # pragma: no cover - defensive guard
        logger.warning("Pinshape: failed to parse search card: %s", exc)
        return None


def _parse_search_html(html_fragment: str, limit: int) -> list[SearchResult]:
    """Parse all item cards from a search API HTML fragment."""
    starts = [match.start() for match in _CARD_START_RE.finditer(html_fragment)]
    results: list[SearchResult] = []
    for index, start in enumerate(starts):
        end = starts[index + 1] if index + 1 < len(starts) else len(html_fragment)
        parsed = _parse_card_block(html_fragment[start:end])
        if parsed is not None:
            results.append(parsed)
            if len(results) >= limit:
                break
    return results


def _parse_images(page_html: str) -> list[str]:
    """Extract normalized item gallery image URLs."""
    images: list[str] = []
    for tag in _IMG_TAG_RE.findall(page_html):
        classes = _extract_attr(tag, "class") or ""
        if "carousel-thumbnail" not in classes and "item-detail-image" not in classes:
            continue
        raw_url = _extract_attr(tag, "data-large-src") or _extract_attr(tag, "src")
        url = _absolute_url(raw_url)
        if url and url not in images:
            images.append(url)
    return images


def _parse_files(page_html: str) -> list[SourceFile]:
    """Parse the Files Included card into SourceFile entries."""
    section_start = page_html.find('class="card file-info-card"')
    if section_start == -1:
        return []
    section_end = page_html.find("<!-- Related Items", section_start)
    section = page_html[section_start : section_end if section_end != -1 else len(page_html)]

    row_starts = [match.start() for match in _FILE_ROW_RE.finditer(section)]
    files: list[SourceFile] = []
    for index, start in enumerate(row_starts):
        end = row_starts[index + 1] if index + 1 < len(row_starts) else len(section)
        row = section[start:end]
        if "download-file-btn" not in row and "data-file-id" not in row:
            continue

        filename = _extract_attr(row, "data-file-name")
        if not filename:
            name_match = re.search(r'<div class="fw-medium">(.*?)</div>', row, re.S)
            if name_match:
                filename = _clean_text(name_match.group(1))
        if not filename:
            title_match = re.search(r'title="Download ([^"]+)"', row)
            if title_match:
                filename = html.unescape(title_match.group(1))
        if not filename:
            continue

        size_text = _extract_attr(row, "data-file-size")
        if not size_text:
            size_match = re.search(r"file-size-display[^>]*>(.*?)</div>", row, re.S)
            if size_match:
                size_text = _clean_text(size_match.group(1))
        size_bytes = _parse_size_bytes(size_text)

        stl_url = _extract_attr(row, "data-stl-url")
        href_match = re.search(r'href="([^"]*?/download/file/\d+[^"]*)"', row)
        href = href_match.group(1) if href_match else None

        url: str | None = None
        if stl_url:
            normalized_stl = _absolute_url(stl_url)
            if normalized_stl and normalized_stl.startswith(f"{BASE_URL}/stl/"):
                url = normalized_stl
            else:
                # Private S3 / legacy viewer URLs are publicly served under /stl/.
                url = f"{BASE_URL}/stl/{urllib.parse.quote(filename)}"
        elif href:
            url = _absolute_url(href)
        if not url:
            continue

        files.append(
            SourceFile(
                name=filename,
                url=url,
                size_bytes=size_bytes,
                format=_detect_format(filename),
            )
        )
    return files


# ---------------------------------------------------------------------------
# Source adapter
# ---------------------------------------------------------------------------


class PinshapeSource(Source):
    """Source adapter for pinshape.com (public search API + item HTML)."""

    name = SourceName.PINSHAPE
    default_page_size = 12
    max_page_size = 1000

    async def is_available(self) -> bool:
        """Always available — no credentials required for search/details."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Pinshape for models matching *query*.

        Returns an empty list on HTTP/JSON/shape errors so multi-source searches
        continue gracefully.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {
            "search": query,
            "page": 1,
            "per_page": self.request_page_size(limit),
        }
        try:
            async with make_http_client(use_proxy=True, source=SourceName.PINSHAPE.value) as client:
                data = await client.get(API_SEARCH_URL, params=params)
        except httpx.HTTPError as exc:
            logger.warning("Pinshape search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Pinshape search failed (unexpected error): %s", exc)
            return []

        if not isinstance(data, dict) or not data.get("success"):
            logger.warning("Pinshape search: unsuccessful or malformed response")
            return []
        html_fragment = data.get("html")
        if not isinstance(html_fragment, str):
            logger.warning("Pinshape search: response missing html fragment")
            return []
        return _parse_search_html(html_fragment, limit)

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a single Pinshape item by ID or slug-ID.

        Raises ValueError when the item is not found or the page cannot be
        fetched/parsed.
        """
        ref = str(model_id).strip().strip("/")
        if not ref:
            raise ValueError("Pinshape get() requires a model ID")
        if ref.startswith("http"):
            ref = ref.split("/items/", 1)[-1].split("?", 1)[0].strip("/")
        page_url = f"{ITEMS_URL}/{urllib.parse.quote(ref, safe='-')}"
        try:
            async with make_http_client(use_proxy=True, source=SourceName.PINSHAPE.value) as client:
                response = await client.get_response(page_url)
        except httpx.HTTPError as exc:
            raise ValueError(f"Pinshape get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Pinshape get({model_id!r}) failed (unexpected): {exc}") from exc

        page_html = getattr(response, "text", "") or ""
        if "main-item-container" not in page_html:
            raise ValueError(f"Pinshape model {model_id!r} not found")

        id_match = re.search(r'data-item-id="(\d+)"', page_html)
        if not id_match:
            id_match = re.search(r"/items/(\d+)", page_html)
        numeric_fallback = re.search(r"\d+", ref)
        item_id = (
            id_match.group(1)
            if id_match
            else (numeric_fallback.group(0) if numeric_fallback else ref)
        )

        slug_match = re.search(rf'href="/items/{re.escape(item_id)}-([^"/?#]+)', page_html)
        slug = slug_match.group(1) if slug_match else None
        url = f"{ITEMS_URL}/{item_id}-{slug}" if slug else f"{ITEMS_URL}/{item_id}"

        title_match = re.search(
            r'<h1[^>]*class="[^"]*fw-bold[^"]*"[^>]*>(.*?)</h1>', page_html, re.S
        )
        if not title_match:
            title_match = re.search(r"<h1[^>]*>(.*?)</h1>", page_html, re.S)
        title = _clean_text(title_match.group(1)) if title_match else ""
        if not title:
            page_title = re.search(r"<title>(.*?)</title>", page_html, re.S)
            if page_title:
                title = _clean_text(page_title.group(1)).removesuffix(" - Pinshape").strip()

        desc_match = re.search(
            r'<div[^>]*class="[^"]*description-content[^"]*"[^>]*>(.*?)</div>',
            page_html,
            re.S,
        )
        description = _clean_text(desc_match.group(1), multiline=True) if desc_match else ""
        if not description:
            description = None

        creator = None
        creator_match = re.search(
            r'<span[^>]*class="[^"]*designer-name[^"]*"[^>]*>(.*?)</span>', page_html, re.S
        )
        if creator_match:
            cleaned_creator = _clean_text(creator_match.group(1))
            if cleaned_creator.lower().startswith("by "):
                cleaned_creator = cleaned_creator[3:].strip()
            creator = cleaned_creator or None

        likes_match = re.search(r"likes-count[^>]*>\s*([\d,]+)", page_html)
        likes = _parse_int(likes_match.group(1)) if likes_match else 0

        downloads_match = re.search(r"Downloaded:\s*([\d,]+)\s*times", page_html)
        downloads = _parse_int(downloads_match.group(1)) if downloads_match else 0

        tags: list[str] = []
        for tag_match in re.finditer(
            r'<a\b[^>]*class="[^"]*tag-button[^"]*"[^>]*>(.*?)</a>', page_html, re.S
        ):
            tag = _clean_text(tag_match.group(1))
            if tag and tag not in tags:
                tags.append(tag)

        license_name = None
        license_match = re.search(
            r'<h6[^>]*class="[^"]*mb-2[^"]*"[^>]*>(.*?)</h6>', page_html, re.S
        )
        if license_match:
            license_name = _clean_text(license_match.group(1)) or None
        if not license_name:
            license_match = re.search(r"Licensed under\s*<a[^>]*>(.*?)</a>", page_html, re.S)
            if license_match:
                license_name = _clean_text(license_match.group(1)) or None

        images = _parse_images(page_html)
        files = _parse_files(page_html)
        thumbnail_url = images[0] if images else None

        return ModelDetail(
            id=item_id,
            source=SourceName.PINSHAPE,
            title=title,
            description=description,
            url=url,
            thumbnail_url=thumbnail_url,
            creator=creator,
            license=license_name,
            likes=likes,
            downloads=downloads,
            tags=tags,
            files=files,
            images=images,
        )
