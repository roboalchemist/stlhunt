"""Tinkercad source adapter — public gallery/search and design detail JSON APIs.

Tinkercad (https://www.tinkercad.com) is Autodesk's browser-based 3D design
tool.  Its public gallery search page is an Angular app backed by the
``api-reader.tinkercad.com`` JSON API:

* Search: ``GET /api/opensearch/designs`` with query params
  ``offset``, ``limit``, ``type=tinkercad`` and ``q``.  The website requests
  page size 60 (``Bt = 60`` in the frontend bundle) and the server caps
  ``limit`` at 60, so the natural page size is 60.  Results can be paged with
  ``offset``.
* Detail: ``GET /designs/detail/<id>`` returns the public design record.
* Author: ``GET /users/<user_id>`` returns the public profile (``screen_name``).

Both APIs work anonymously without credentials.  Design files are edited in
Tinkercad's web editor and STL export requires a Tinkercad account, so
``ModelDetail.files`` stays empty and a note is kept in ``metadata``.
"""

from __future__ import annotations

import json
import logging
import re
import urllib.parse
from datetime import UTC, datetime

import httpx

from stlhunt.http_client import HTTPClient, make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://www.tinkercad.com"
API_BASE = "https://api-reader.tinkercad.com"
SEARCH_URL = f"{API_BASE}/api/opensearch/designs"
DETAIL_URL = f"{API_BASE}/designs/detail"
USER_URL = f"{API_BASE}/users"

# Website gallery/search page size (frontend bundle constant ``Bt = 60``) and
# the server-side maximum accepted by the opensearch ``limit`` parameter.
DEFAULT_PAGE_SIZE = 60
MAX_PAGE_SIZE = 60

#: Tinkercad's search is for 3D designs (the website's "3D Designs" tab).
DESIGN_TYPE = "tinkercad"

_FILES_NOTE = (
    "Tinkercad designs are browser-edited projects; STL export requires a "
    "Tinkercad account and is not offered by the public read API."
)

_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.tinkercad.com/",
    "Origin": "https://www.tinkercad.com",
}

_LICENSE_NAMES = {
    0: "CC BY-SA 3.0",
    1: "CC BY 3.0",
    2: "CC BY-ND 3.0",
    3: "CC BY-NC-ND 3.0",
    4: "CC BY-NC 3.0",
    5: "CC BY-NC-SA 3.0",
    1000: "CC BY-SA+ 3.0",
    1001: "GPL",
    1002: "Public Domain",
    1003: "LGPL",
    1004: "BSD",
    1005: "MIT",
    1006: "CERN Open Hardware License",
    1007: "TAPR Open Hardware License",
}


def _to_int(value: object, default: int = 0) -> int:
    """Coerce API numbers (often strings) to int without raising."""
    if value is None or value == "":
        return default
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _parse_datetime(value: object) -> datetime | None:
    """Parse Tinkercad nanosecond/microsecond timestamps into an aware datetime."""
    if value is None or value == "":
        return None
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    if number <= 0:
        return None
    if number > 10**17:  # nanoseconds
        seconds = number / 1_000_000_000
    elif number > 10**14:  # microseconds
        seconds = number / 1_000_000
    elif number > 10**11:  # milliseconds
        seconds = number / 1_000
    else:
        seconds = number
    try:
        return datetime.fromtimestamp(seconds, tz=UTC)
    except (OverflowError, OSError, ValueError):
        return None


def _parse_tags(value: object) -> list[str]:
    """Parse Tinkercad's comma-separated ``asm_tags`` (or list) into tags."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        parts: list[str] = []
        for entry in value:
            parts.extend(str(entry).split(","))
    else:
        parts = str(value).split(",")
    tags: list[str] = []
    seen: set[str] = set()
    for part in parts:
        tag = part.strip()
        if tag and tag not in seen:
            seen.add(tag)
            tags.append(tag)
    return tags


def _license_name(value: object) -> str | None:
    if value is None or value == "":
        return None
    license_id = _to_int(value, default=-1)
    return _LICENSE_NAMES.get(license_id)


def _thumbnail_data(design: dict) -> dict:
    """Return the parsed ``thumbnail_json`` mapping (dict or JSON string)."""
    raw = design.get("thumbnail_json")
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def _fallback_thumbnail(design_id: str, design: dict, size: str) -> str | None:
    rev = design.get("mtime") or design.get("active") or ""
    if rev in ("", "-1", -1, None):
        rev = "0"
    signature = design.get("signature") or ""
    version = _to_int(design.get("migrated_version"), default=1)
    return (
        f"https://csg.tinkercad.com/things/{design_id}/{size}?rev={rev}&s={signature}&v={version}"
    )


def _thumbnail_urls(design: dict) -> list[str]:
    """Collect unique public thumbnail/image URLs for a design record."""
    design_id = str(design.get("id") or "").strip()
    thumb = _thumbnail_data(design)
    urls: list[str] = []
    seen: set[str] = set()

    def _add(url: object) -> None:
        text = str(url or "").strip()
        if text and text not in seen:
            seen.add(text)
            urls.append(text)

    for key in ("detailThumb", "filmstrip", "galleryThumb"):
        entry = thumb.get(key)
        if isinstance(entry, dict):
            _add(entry.get("url"))

    if not urls and design_id:
        _add(_fallback_thumbnail(design_id, design, "t725.png"))
        _add(_fallback_thumbnail(design_id, design, "t300-15.png"))
    return urls


def _design_title(design: dict, fallback: str = "") -> str:
    for key in ("description", "title", "name"):
        value = design.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    if fallback:
        return fallback
    return str(design.get("id") or "").strip()


def _design_to_search_result(design: object) -> SearchResult | None:
    """Convert one opensearch design record into a SearchResult."""
    if not isinstance(design, dict):
        return None
    try:
        design_id = str(design.get("id") or "").strip()
        if not design_id:
            return None
        thumbnails = _thumbnail_urls(design)
        asm_description = design.get("asm_description")
        if isinstance(asm_description, str):
            asm_description = asm_description.strip() or None
        else:
            asm_description = None
        creator = design.get("screen_name")
        if isinstance(creator, str):
            creator = creator.strip() or None
        return SearchResult(
            id=design_id,
            source=SourceName.TINKERCAD,
            title=_design_title(design),
            description=asm_description,
            url=f"{BASE_URL}/things/{design_id}",
            thumbnail_url=thumbnails[0] if thumbnails else None,
            creator=creator,
            license=_license_name(design.get("license_id")),
            likes=max(0, _to_int(design.get("number_likes"))),
            downloads=max(0, _to_int(design.get("copy_count"))),
            created_at=_parse_datetime(design.get("btime")),
            tags=_parse_tags(design.get("asm_tags")),
        )
    except Exception as exc:
        logger.warning("Tinkercad: failed to parse design %s: %s", design.get("id"), exc)
        return None


def _parse_detail(design: dict, model_id: str, creator: str | None = None) -> ModelDetail:
    """Build a ModelDetail from a ``/designs/detail/<id>`` response."""
    design_id = str(design.get("id") or model_id).strip()
    asm_description = design.get("asm_description")
    if isinstance(asm_description, str):
        asm_description = asm_description.strip() or None
    else:
        asm_description = None
    thumbnails = _thumbnail_urls(design)
    license_raw = design.get("license_id")

    metadata: dict = {
        "user_id": design.get("user_id"),
        "asm_type": design.get("asm_type"),
        "license_id": license_raw,
        "copy_count": _to_int(design.get("copy_count")),
        "number_comments": _to_int(design.get("number_comments")),
        "staff_fav": bool(design.get("staff_fav")),
        "is_commercial": design.get("is_commercial"),
        "permission": design.get("permission"),
        "default_image_id": design.get("default_image_id"),
        "mtime": design.get("mtime"),
        "btime": design.get("btime"),
        "maxrev": design.get("maxrev"),
        "active": design.get("active"),
        "files_note": _FILES_NOTE,
    }

    return ModelDetail(
        id=design_id,
        source=SourceName.TINKERCAD,
        title=_design_title(design, fallback=model_id),
        description=asm_description,
        url=f"{BASE_URL}/things/{design_id}",
        thumbnail_url=thumbnails[0] if thumbnails else None,
        creator=creator,
        license=_license_name(license_raw),
        likes=max(0, _to_int(design.get("number_likes"))),
        downloads=max(0, _to_int(design.get("copy_count"))),
        created_at=_parse_datetime(design.get("btime")),
        tags=_parse_tags(design.get("asm_tags")),
        files=[],
        images=thumbnails,
        categories=[],
        softwares=[],
        comments=[],
        related_models=[],
        metadata=metadata,
    )


def _normalize_model_id(model_id: str) -> str:
    """Accept a bare id, ``tinkercad:<id>``, or a Tinkercad thing URL."""
    value = (model_id or "").strip()
    if not value:
        raise ValueError("Invalid Tinkercad model id: empty reference")
    if value.lower().startswith("tinkercad:"):
        value = value.split(":", 1)[1].strip()
    if "tinkercad.com" in value:
        match = re.search(r"/things/([^/?#]+)", value)
        if match:
            value = match.group(1)
    value = urllib.parse.unquote(value.split("#", 1)[0].split("?", 1)[0]).strip("/")
    # Tinkercad URLs use '<id>-<slug>'; the id itself is alphanumeric.
    if "-" in value:
        value = value.split("-", 1)[0]
    if not value:
        raise ValueError(f"Invalid Tinkercad model id: {model_id!r}")
    return value


class TinkercadSource(Source):
    """Source adapter for tinkercad.com using the public read JSON API."""

    name = SourceName.TINKERCAD
    default_page_size = DEFAULT_PAGE_SIZE
    max_page_size = MAX_PAGE_SIZE

    async def is_available(self) -> bool:
        """Public read endpoints need no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search public Tinkercad 3D designs matching *query*.

        Uses the same opensearch endpoint as the website search page.  Returns
        an empty list (or partial results) on HTTP or parse errors.
        """
        query = (query or "").strip()
        resolved = self.resolve_limit(limit)
        if not query or resolved <= 0:
            return []
        page_size = self.request_page_size(resolved)

        results: list[SearchResult] = []
        offset = 0
        async with make_http_client(headers=_HEADERS, source=SourceName.TINKERCAD.value) as client:
            while len(results) < resolved:
                params = {
                    "offset": offset,
                    "limit": page_size,
                    "type": DESIGN_TYPE,
                    "q": query,
                }
                try:
                    response = await client.get_response(SEARCH_URL, params=params)
                    data = response.json()
                except httpx.HTTPError as exc:
                    logger.warning("Tinkercad search failed (HTTP error): %s", exc)
                    break
                except Exception as exc:
                    logger.warning("Tinkercad search failed: %s", exc)
                    break

                if not isinstance(data, dict):
                    logger.warning("Tinkercad search: unexpected response shape")
                    break
                designs = data.get("designs")
                if not isinstance(designs, list):
                    break

                for item in designs:
                    parsed = _design_to_search_result(item)
                    if parsed is not None:
                        results.append(parsed)
                        if len(results) >= resolved:
                            break

                if len(designs) < page_size:
                    break
                total = data.get("totalCount")
                offset += page_size
                if isinstance(total, int) and offset >= total:
                    break

        return results[:resolved]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch public details for a Tinkercad design id or URL."""
        design_id = _normalize_model_id(model_id)
        detail_url = f"{DETAIL_URL}/{design_id}"
        try:
            async with HTTPClient(headers=_HEADERS) as client:
                response = await client.get_response(detail_url)
                data = response.json()
        except httpx.HTTPError as exc:
            raise ValueError(f"Tinkercad get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Tinkercad get({model_id!r}) failed (unexpected): {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Tinkercad get({model_id!r}): unexpected response shape")

        creator: str | None = None
        user_id = data.get("user_id")
        if isinstance(user_id, str) and user_id.strip():
            try:
                async with HTTPClient(headers=_HEADERS) as client:
                    user_response = await client.get_response(f"{USER_URL}/{user_id}")
                    user = user_response.json()
                if isinstance(user, dict):
                    name = user.get("screen_name")
                    if isinstance(name, str) and name.strip():
                        creator = name.strip()
            except Exception as exc:
                logger.debug("Tinkercad: could not fetch author %s: %s", user_id, exc)

        try:
            return _parse_detail(data, design_id, creator=creator)
        except Exception as exc:
            raise ValueError(f"Tinkercad get({model_id!r}) parse failed: {exc}") from exc
