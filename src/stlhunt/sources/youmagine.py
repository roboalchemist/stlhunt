"""YouMagine source adapter — public server-rendered HTML search and design pages.

YouMagine (https://youmagine.com) is Ultimaker's former model community,
now operated as an RC/mechanical design marketplace by MyMiniFactory.  It
has no public JSON API: search results are rendered as HTML cards at
``/search?query=<q>&page=<n>`` (20 cards per server-rendered page; the
``per_page``/``limit`` parameters are ignored) and model pages live at
``/designs/<uuid>``.

Search cards expose the numeric database id (``design_<n>`` turbo-frame),
slug id, title, thumbnail, creator and sale price.  Likes and tags are only
on the detail page, so they are populated by :meth:`YouMagineSource.get`.

Design files are gated behind a purchase/login flow on YouMagine; the
anonymous detail page lists archive names/sizes but has no direct file URLs.
``ModelDetail.files`` therefore stays empty and the archive metadata is kept
in ``ModelDetail.metadata`` (with a note appended to the description).
"""

from __future__ import annotations

import html as html_lib
import logging
import math
import re
import urllib.parse

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://youmagine.com"
SEARCH_URL = f"{BASE_URL}/search"
DESIGN_URL = f"{BASE_URL}/designs"

_FILES_NOTE = "(files must be purchased/downloaded from youmagine.com)"

_ATTR_RE = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:"([^"]*)"|\'([^\']*)\')')
_TAG_RE = re.compile(r"<[^>]+>")
_CARD_FRAME_RE = re.compile(r'<turbo-frame\b[^>]*\bid="design_(\d+)"[^>]*>')
_SLUG_RE = re.compile(r'href="/designs/([^"#?]+)')
_BR_RE = re.compile(r"<br\s*/?>", re.I)
_WS_RE = re.compile(r"\s+")

_LICENSE_ASSETS = {
    "ccbysa": "CC BY-SA",
    "ccby": "CC BY",
    "ccbynd": "CC BY-ND",
    "ccbync": "CC BY-NC",
    "cc0": "CC0",
    "commercial": "Premium Content License",
}


def _attrs(tag_inner: str) -> dict[str, str]:
    """Parse HTML tag attributes into a lowercase-keyed dict."""
    attrs: dict[str, str] = {}
    for match in _ATTR_RE.finditer(tag_inner):
        name = match.group(1).lower()
        value = match.group(2) if match.group(2) is not None else match.group(3)
        attrs[name] = html_lib.unescape(value or "")
    return attrs


def _strip_tags(value: str) -> str:
    return html_lib.unescape(_TAG_RE.sub(" ", value))


def _norm_text(value: str) -> str:
    return _WS_RE.sub(" ", _strip_tags(value)).strip()


def _element_text_by_class(html_text: str, tag: str, class_token: str) -> str | None:
    """Return normalized text of the first <tag> whose class list has *class_token*."""
    pattern = re.compile(rf"<{tag}\b([^>]*)>(.*?)</{tag}>", re.I | re.S)
    for match in pattern.finditer(html_text):
        classes = _attrs(match.group(1)).get("class", "").split()
        if class_token in classes:
            text = _norm_text(match.group(2))
            if text:
                return text
    return None


def _element_attr_by_class(html_text: str, tag: str, class_token: str, attr: str) -> str | None:
    """Return *attr* of the first <tag> whose class list has *class_token*."""
    pattern = re.compile(rf"<{tag}\b([^>]*?)/?>", re.I | re.S)
    for match in pattern.finditer(html_text):
        attrs = _attrs(match.group(1))
        if class_token in attrs.get("class", "").split():
            value = attrs.get(attr)
            if value:
                return value
    return None


def _meta_content(html_text: str, key: str) -> str | None:
    """Return content of a <meta property/name=key> tag."""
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


def _int(text: str | None) -> int:
    if not text:
        return 0
    digits = re.sub(r"[^\d]", "", text)
    return int(digits) if digits else 0


def _parse_size_bytes(size_text: str) -> int | None:
    """Parse a human size like '1.28 MB' or '71.9 KB' into bytes."""
    match = re.search(r"([\d.]+)\s*(B|KB|MB|GB|TB)\b", size_text, re.I)
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    units = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4}
    return int(number * units[match.group(2).lower()])


def _detect_format(filename: str) -> FileFormat:
    lower = filename.lower()
    if lower.endswith(".stl"):
        return FileFormat.STL
    if lower.endswith(".obj"):
        return FileFormat.OBJ
    if lower.endswith((".step", ".stp")):
        return FileFormat.STEP
    if lower.endswith(".3mf"):
        return FileFormat.THREE_MF
    if lower.endswith(".ply"):
        return FileFormat.PLY
    return FileFormat.OTHER


def _parse_price(chunk: str) -> tuple[str | None, str | None]:
    """Extract (sale_price, original_price) from a card/page chunk."""
    price: str | None = None
    original: str | None = None
    for match in re.finditer(r"<span\b([^>]*)>(.*?)</span>", chunk, re.I | re.S):
        attrs = _attrs(match.group(1))
        classes = attrs.get("class", "").split()
        if "font-bold" not in classes:
            continue
        text = _norm_text(match.group(2))
        if not text.startswith("$"):
            continue
        if "line-through" in classes:
            if original is None:
                original = text
        elif price is None:
            price = text
    return price, original


def _parse_search_cards(html_text: str) -> list[SearchResult]:
    """Parse server-rendered YouMagine search result cards."""
    markers = list(_CARD_FRAME_RE.finditer(html_text))
    results: list[SearchResult] = []
    for idx, marker in enumerate(markers):
        start = marker.end()
        end = markers[idx + 1].start() if idx + 1 < len(markers) else len(html_text)
        chunk = html_text[start:end]

        slug_match = _SLUG_RE.search(chunk)
        if not slug_match:
            onclick = re.search(r"window\.location='([^']+)'", chunk)
            if onclick:
                url_path = html_lib.unescape(onclick.group(1))
                slug_match = re.search(r"/designs/([^#?]+)", url_path)
        if not slug_match:
            logger.debug("YouMagine: skipping card design_%s without slug", marker.group(1))
            continue
        slug = html_lib.unescape(slug_match.group(1)).strip("/")
        if not slug:
            continue

        title = _element_text_by_class(chunk, "h2", "y-card-title")
        thumb_src = _element_attr_by_class(chunk, "img", "w-full", "src")
        if not thumb_src:
            for img_match in re.finditer(r"<img\b([^>]*?)/?>", chunk, re.I | re.S):
                attrs = _attrs(img_match.group(1))
                classes = attrs.get("class", "").split()
                src = attrs.get("src", "")
                if src and "rounded-full" not in classes:
                    thumb_src = src
                    break
        if not title:
            alt = _element_attr_by_class(chunk, "img", "w-full", "alt")
            title = alt or ""

        creator = _element_text_by_class(chunk, "a", "y-card-creator-name")
        thumbnail = _absolute_url(thumb_src) if thumb_src else None

        results.append(
            SearchResult(
                id=slug,
                source=SourceName.YOUMAGINE,
                title=title,
                url=f"{DESIGN_URL}/{slug}",
                thumbnail_url=thumbnail,
                creator=creator,
                likes=0,
                downloads=0,
                tags=[],
            )
        )
    return results


def _parse_description(html_text: str) -> str | None:
    """Extract the overview description text from a design page."""
    start = html_text.find('class="ym-design-desc"')
    if start != -1:
        start = html_text.find(">", start) + 1
        end = len(html_text)
        for marker in ("<!-- Tags -->", "<!-- Technical info -->", "<!-- Comments Tab -->"):
            pos = html_text.find(marker, start)
            if pos != -1:
                end = min(end, pos)
        chunk = html_text[start:end]
        chunk = _BR_RE.sub("\n", chunk)
        chunk = _TAG_RE.sub("\n", chunk)
        chunk = html_lib.unescape(chunk)
        lines = [_WS_RE.sub(" ", line).strip() for line in chunk.splitlines()]
        text = "\n".join(line for line in lines if line)
        if text:
            return text
    meta_desc = _meta_content(html_text, "og:description")
    return meta_desc or None


def _parse_tags(html_text: str) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r'href="/designs\?tag=([^"]+)"', html_text):
        raw = html_lib.unescape(match.group(1))
        tag = urllib.parse.unquote_plus(raw).strip()
        if tag and tag not in seen:
            seen.add(tag)
            tags.append(tag)
    return tags


def _parse_categories(html_text: str) -> list[str]:
    """Extract primary category + subcategory labels from the page header."""
    title_match = re.search(
        r'<h1\b[^>]*class="[^"]*y-product-page-title[^"]*"[^>]*>.*?</h1>', html_text, re.S
    )
    start = title_match.end() if title_match else 0
    end_marker = html_text.find("<!-- Main Content Grid -->", start)
    if end_marker == -1:
        end_marker = html_text.find('class="y-product-grid"', start)
    header = html_text[start : end_marker if end_marker != -1 else len(html_text)]

    categories: list[str] = []
    seen: set[str] = set()

    def _add(label: str | None) -> None:
        if label and label not in seen:
            seen.add(label)
            categories.append(label)

    for match in re.finditer(
        r'<span\b[^>]*class="[^"]*uppercase[^"]*tracking-wide[^"]*"[^>]*>(.*?)</span>',
        header,
        re.I | re.S,
    ):
        _add(_norm_text(match.group(1)))

    for match in re.finditer(r"<a\b([^>]*)>(.*?)</a>", header, re.I | re.S):
        attrs = _attrs(match.group(1))
        href = attrs.get("href", "")
        if href.startswith("/categories/"):
            _add(_norm_text(match.group(2)))
    return categories


def _parse_images(html_text: str) -> list[str]:
    images: list[str] = []
    seen: set[str] = set()
    for match in re.finditer(r'data-yslider-url="([^"]+)"', html_text):
        url = _absolute_url(match.group(1))
        if url not in seen:
            seen.add(url)
            images.append(url)
    if not images:
        og_image = _meta_content(html_text, "og:image")
        if og_image:
            images.append(og_image)
    return images


def _parse_likes(html_text: str) -> int:
    frame = re.search(
        r'<turbo-frame\b[^>]*\bid="likes_frame_[^"]*"[^>]*>(.*?)</turbo-frame>',
        html_text,
        re.I | re.S,
    )
    if not frame:
        return 0
    count = re.search(r"<span\b[^>]*>(.*?)</span>", frame.group(1), re.I | re.S)
    return _int(_strip_tags(count.group(1))) if count else 0


def _parse_views(html_text: str) -> int:
    stats = re.search(r'class="y-purchase-stats".*?</div></div>', html_text, re.I | re.S)
    if not stats:
        return 0
    count = re.search(r'<span[^>]*class="ml-2"[^>]*>([\d,]+)</span>', stats.group(0))
    return _int(count.group(1)) if count else 0


def _parse_numeric_id(html_text: str) -> str | None:
    match = re.search(r"likes_frame_(\d+)", html_text)
    return match.group(1) if match else None


def _parse_license(html_text: str) -> str | None:
    match = re.search(
        r'href="/information/[^"]*license[^"]*"[^>]*>\s*<img\b[^>]*src="/assets/([a-z0-9]+)-',
        html_text,
        re.I | re.S,
    )
    if not match:
        return None
    key = match.group(1).lower()
    return _LICENSE_ASSETS.get(key, key)


def _parse_files_metadata(html_text: str) -> tuple[list[dict], list[str]]:
    """Parse archive names/sizes and preview filenames from the files panel."""
    design_files: list[dict] = []
    archives_match = re.search(
        r"<h3>Files and Archives.*?</h3>.*?<table[^>]*>(.*?)</table>", html_text, re.I | re.S
    )
    if archives_match:
        for row in re.finditer(r"<tr\b[^>]*>(.*?)</tr>", archives_match.group(1), re.I | re.S):
            cells = re.findall(r"<td\b[^>]*>(.*?)</td>", row.group(1), re.I | re.S)
            if len(cells) < 2:
                continue
            name_match = re.search(r"<span[^>]*>(.*?)</span>", cells[0], re.I | re.S)
            if not name_match:
                continue
            name = _norm_text(name_match.group(1))
            if not name:
                continue
            size_text = _norm_text(cells[1])
            design_files.append(
                {
                    "name": name,
                    "size": size_text,
                    "size_bytes": _parse_size_bytes(size_text),
                    "format": _detect_format(name).value,
                }
            )

    preview_files: list[str] = []
    preview_start = html_text.find("Files And Folders preview")
    if preview_start == -1:
        preview_start = html_text.find("Files and Folders preview")
    if preview_start != -1:
        preview_end = html_text.find("<!-- Builds Tab -->", preview_start)
        chunk = html_text[preview_start : preview_end if preview_end != -1 else len(html_text)]
        for match in re.finditer(
            r'<i class="fa fa-[\w-]+[^"]*"></i>\s*([^<]+?)\s*</td>', chunk, re.I | re.S
        ):
            name = _norm_text(match.group(1))
            if name and name not in preview_files:
                preview_files.append(name)
    return design_files, preview_files


def _parse_model_detail(model_id: str, html_text: str) -> ModelDetail:
    title = _element_text_by_class(html_text, "h1", "y-product-page-title")
    if not title:
        og_title = _meta_content(html_text, "og:title")
        if og_title:
            title = og_title.split(" | YouMagine")[0].strip()
    if not title:
        raise ValueError(f"YouMagine model {model_id!r} could not be parsed (no title found)")

    creator = _element_text_by_class(html_text, "a", "y-creator-name-inline")
    description = _parse_description(html_text)
    if description:
        description = f"{description}\n\n{_FILES_NOTE}"
    else:
        description = _FILES_NOTE

    thumbnail = _meta_content(html_text, "og:image")
    images = _parse_images(html_text)
    if not images and thumbnail:
        images = [thumbnail]
    if not thumbnail and images:
        thumbnail = images[0]

    price, original_price = _parse_price(html_text)
    design_files, preview_files = _parse_files_metadata(html_text)
    views = _parse_views(html_text)
    numeric_id = _parse_numeric_id(html_text)

    return ModelDetail(
        id=model_id,
        source=SourceName.YOUMAGINE,
        title=title,
        description=description,
        url=f"{DESIGN_URL}/{model_id}",
        thumbnail_url=thumbnail,
        creator=creator,
        license=_parse_license(html_text),
        likes=_parse_likes(html_text),
        downloads=0,
        tags=_parse_tags(html_text),
        files=[],
        images=images,
        categories=_parse_categories(html_text),
        softwares=[],
        comments=[],
        related_models=[],
        metadata={
            "numeric_id": numeric_id,
            "price": price,
            "original_price": original_price,
            "views": views,
            "design_files": design_files,
            "preview_files": preview_files,
        },
    )


def _normalize_model_id(model_id: str) -> str:
    """Accept a slug, full design URL, or 'youmagine:<slug>' identifier."""
    value = model_id.strip()
    if value.startswith("youmagine:"):
        value = value.split(":", 1)[1]
    if "youmagine.com" in value:
        match = re.search(r"/designs/([^/#?]+)", value)
        if match:
            value = match.group(1)
    value = urllib.parse.unquote(value.split("#", 1)[0].split("?", 1)[0]).strip("/")
    if not value:
        raise ValueError(f"Invalid YouMagine model id: {model_id!r}")
    return value


class YouMagineSource(Source):
    """Source adapter for youmagine.com using public server-rendered HTML."""

    name = SourceName.YOUMAGINE
    default_page_size = 20
    max_page_size = 20

    async def is_available(self) -> bool:
        """Public HTML search needs no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search YouMagine designs matching *query*.

        The server renders 20 cards per page and ignores per_page/limit
        overrides, so larger explicit limits are fetched page by page.
        Returns an empty list (or partial results) on HTTP/parse errors.
        """
        resolved = self.resolve_limit(limit)
        if resolved <= 0:
            return []
        per_page = self.request_page_size(resolved)
        max_pages = max(1, math.ceil(resolved / per_page))

        results: list[SearchResult] = []
        async with HTTPClient() as client:
            for page in range(1, max_pages + 1):
                try:
                    response = await client.get_response(
                        SEARCH_URL, params={"query": query, "page": page}
                    )
                    html_text = response.text if hasattr(response, "text") else str(response)
                except httpx.HTTPError as exc:
                    logger.warning("YouMagine search failed (HTTP error, page %s): %s", page, exc)
                    break
                except Exception as exc:
                    logger.warning("YouMagine search failed (page %s): %s", page, exc)
                    break

                try:
                    cards = _parse_search_cards(html_text)
                except Exception as exc:
                    logger.warning("YouMagine search parse failed (page %s): %s", page, exc)
                    break
                if not cards:
                    break
                results.extend(cards)
                if len(results) >= resolved:
                    break
                if len(cards) < per_page:
                    break

        return results[:resolved]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a YouMagine design by slug/UUID or URL."""
        slug = _normalize_model_id(model_id)
        url = f"{DESIGN_URL}/{slug}"
        try:
            async with HTTPClient() as client:
                response = await client.get_response(url)
                html_text = response.text if hasattr(response, "text") else str(response)
        except httpx.HTTPError as exc:
            raise ValueError(f"YouMagine get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"YouMagine get({model_id!r}) failed (unexpected): {exc}") from exc

        try:
            return _parse_model_detail(slug, html_text)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"YouMagine get({model_id!r}) parse failed: {exc}") from exc
