"""3D Warehouse source adapter — public SketchUp model search and details API.

3D Warehouse (https://3dwarehouse.sketchup.com) is operated by Trimble for
SketchUp models.  The website is a Vue single-page app backed by an anonymous
JSON API under ``https://3dwarehouse.sketchup.com/warehouse/v1.0``:

* Search: ``GET /entities?q=<query>&contentType=3dw&offset=<n>&count=<n>``
  returns ``{"entries": [...], "startRow": ..., "endRow": ..., "total": ...}``.
  The website loads models in infinite-scroll batches of 64; the API accepts
  larger ``count`` values (up to 1000 is honoured).
* Detail: ``GET /entities/<id>?show=all&showAttributes=true&showBinaryMetadata=true``
  returns the full entity with binaries (thumbnails, SketchUp files, GLB, USDZ).

Model pages live at ``https://3dwarehouse.sketchup.com/model/<id>[/<title>]``.
Thumbnails, preview images and public conversion binaries (GLB/USDZ) are
served anonymously from the ``public`` content path and are exposed as
``ModelDetail.files``.  The original SketchUp/archive binaries (SKP/ZIP) live
on the ``restricted`` content path and require a SketchUp account (anonymous
access returns HTTP 401); those are omitted from ``files`` and noted in the
description.

Likes are not exposed by the anonymous entity API; ``SearchResult.likes`` is
populated from a like-count field when present and otherwise stays 0.  Review
counts, views and downloads are kept in ``ModelDetail.metadata``.

All network calls go through the repository's shared ``make_http_client``
(curl_cffi browser impersonation + unified cookie store).  Search degrades
gracefully to an empty/partial list on HTTP or parse errors.
"""

from __future__ import annotations

import html
import logging
import math
import re
import urllib.parse
from datetime import UTC, datetime
from typing import Any

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://3dwarehouse.sketchup.com"
API_BASE = f"{BASE_URL}/warehouse/v1.0"
ENTITIES_URL = f"{API_BASE}/entities"
MODEL_BASE = f"{BASE_URL}/model"

#: Website search page uses infinite-scroll batches of 64 models.
DEFAULT_PAGE_SIZE = 64
#: Largest ``count`` the entities API accepts (verified live).
MAX_PAGE_SIZE = 1000

NO_FILES_NOTE = (
    "(SketchUp SKP/ZIP downloads require a SketchUp account — public GLB/USDZ files are "
    "listed when available)"
)

# Thumbnail preference order mirroring the website's model card renderer.
_THUMBNAIL_PRIORITY = (
    "custom_ft",
    "custom_st",
    "bot_tt_wp_ao",
    "bot_tt_ao",
    "bot_tt_wp",
    "bot_st_wp_ao",
    "bot_st_ao",
    "bot_st_wp",
    "bot_lt_wp_ao",
    "bot_lt_ao",
    "bot_lt_wp",
    "bot_st",
    "bot_lt",
    "bot_tt",
)

# Larger preview images preferred for the detail gallery.
_IMAGE_PRIORITY = (
    "custom_ft",
    "custom_st",
    "bot_lt_wp",
    "bot_lt",
    "bot_lt_wp_ao",
    "bot_lt_ao",
    "bot_st_wp",
    "bot_st",
)

_MODEL_BINARY_EXTS = {"stl", "obj", "step", "stp", "3mf", "glb", "usdz", "zip", "skp"}
_FILE_EXT_FORMATS: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}
_PUBLIC_BINARY_PRIORITY = {
    "glb": 0,
    "usdz": 1,
    "stl": 2,
    "obj": 3,
    "step": 4,
    "stp": 5,
    "3mf": 6,
    "zip": 7,
    "skp": 8,
}


def _request_headers() -> dict[str, str]:
    """Return the headers used by the 3D Warehouse web app's API calls."""
    return {
        "Accept": "application/json, text/plain, */*",
        "Origin": BASE_URL,
        "Referer": f"{BASE_URL}/",
    }


def _as_int(value: Any) -> int:
    """Convert an API numeric field to int, defaulting to 0."""
    if isinstance(value, bool):
        return int(value)
    if value is None:
        return 0
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return 0


def _first_int(*values: Any) -> int:
    """Return the first non-zero int among candidate count fields."""
    for value in values:
        number = _as_int(value)
        if number:
            return number
    return 0


def _parse_datetime(value: Any) -> datetime | None:
    """Parse 3D Warehouse's ``YYYY-MM-DD HH:MM:SS.mmm`` timestamps as UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _clean_description(raw: Any) -> str | None:
    """Strip HTML from a model description while preserving line breaks."""
    if not isinstance(raw, str):
        return None
    text = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    text = re.sub(r"(?i)</(?:p|div|li)\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line).strip()
    return cleaned or None


def _parse_tags(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    tags: list[str] = []
    for value in raw:
        if not isinstance(value, str):
            continue
        tag = value.strip()
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _creator_name(entry: dict[str, Any]) -> str | None:
    creator = entry.get("creator")
    if isinstance(creator, dict):
        name = creator.get("displayName")
        if isinstance(name, str) and name.strip():
            return name.strip()
    return None


def _binary_url(binary: Any) -> str | None:
    if not isinstance(binary, dict):
        return None
    for key in ("contentUrl", "url"):
        value = binary.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _content_url(binary: Any) -> str | None:
    if not isinstance(binary, dict):
        return None
    value = binary.get("contentUrl")
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def _is_public_content_url(url: str | None) -> bool:
    return bool(url) and "/restricted/" not in url


def _pick_thumbnail(binaries: Any) -> str | None:
    if not isinstance(binaries, dict):
        return None
    for name in _THUMBNAIL_PRIORITY:
        url = _binary_url(binaries.get(name))
        if url:
            return url
    for binary in binaries.values():
        if isinstance(binary, dict) and str(binary.get("ext", "")).lower() in {
            "jpg",
            "jpeg",
            "png",
            "webp",
        }:
            url = _binary_url(binary)
            if url:
                return url
    return None


def _image_urls(binaries: Any) -> list[str]:
    if not isinstance(binaries, dict):
        return []
    urls: list[str] = []

    def _add(name: str) -> None:
        url = _binary_url(binaries.get(name))
        if url and url not in urls:
            urls.append(url)

    for name in _IMAGE_PRIORITY:
        _add(name)
    orbit_names = sorted(
        (name for name in binaries if name.startswith("bot_st_wp_or")),
        key=lambda name: _as_int(re.sub(r"\D", "", name.split("_or", 1)[-1].split("_", 1)[0])),
    )
    for name in orbit_names:
        _add(name)
        if len(urls) >= 12:
            break
    return urls[:12]


def _model_url(model_id: str) -> str:
    return f"{MODEL_BASE}/{urllib.parse.quote(model_id, safe='')}"


def _normalize_model_id(model_id: str) -> str:
    """Accept a model UUID/id, ``3dwarehouse:<id>``, or a 3D Warehouse URL."""
    value = str(model_id).strip()
    if value.startswith("3dwarehouse:"):
        value = value.split(":", 1)[1]
    if "3dwarehouse.sketchup.com" in value or value.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(value)
        match = re.search(r"/model/([^/?#]+)", parsed.path)
        if match:
            value = urllib.parse.unquote(match.group(1))
        else:
            qs = urllib.parse.parse_qs(parsed.query)
            mid = (qs.get("mid") or qs.get("id") or qs.get("entityId") or [None])[0]
            if mid:
                value = mid
    value = urllib.parse.unquote(value.split("?", 1)[0].split("#", 1)[0]).strip("/")
    if not value or "/" in value:
        raise ValueError(f"Invalid 3D Warehouse model id: {model_id!r}")
    return value


def _extract_likes(entry: dict[str, Any]) -> int:
    """Read a like/favorite count when the API response includes one."""
    likes = _first_int(
        entry.get("likeCount"),
        entry.get("likesCount"),
        entry.get("likes"),
        entry.get("like_count"),
        entry.get("favoriteCount"),
    )
    if likes:
        return likes
    for container_key in ("attributes", "stats"):
        container = entry.get(container_key)
        if not isinstance(container, dict):
            continue
        likes = _first_int(
            container.get("likeCount"),
            container.get("likesCount"),
            container.get("likes"),
            container.get("favoriteCount"),
        )
        if likes:
            return likes
        for sub_key in ("3dw", "stats", "analytics"):
            sub = container.get(sub_key)
            if not isinstance(sub, dict):
                continue
            for field in ("likeCount", "likesCount", "likes", "favoriteCount"):
                raw = sub.get(field)
                if isinstance(raw, dict):
                    raw = raw.get("value")
                likes = _as_int(raw)
                if likes:
                    return likes
    return 0


def _parse_entity_fields(
    entry: dict[str, Any], *, fallback_id: str | None = None
) -> dict[str, Any]:
    """Map a 3D Warehouse entity JSON object onto SearchResult fields."""
    raw_id = entry.get("id") or fallback_id
    if not raw_id:
        raise ValueError("3D Warehouse entity is missing an id")
    model_id = str(raw_id)

    title = entry.get("title")
    title = title.strip() if isinstance(title, str) else ""

    thumbnail = _pick_thumbnail(entry.get("binaries"))
    if not thumbnail:
        for key in ("thumbnailUrl", "thumbnail", "imageUrl"):
            value = entry.get(key)
            if isinstance(value, str) and value.strip():
                thumbnail = value.strip()
                break

    license_value = entry.get("license")
    license_text = (
        license_value.strip() if isinstance(license_value, str) and license_value.strip() else None
    )

    return {
        "id": model_id,
        "source": SourceName.WAREHOUSE3D,
        "title": title,
        "description": _clean_description(entry.get("description")),
        "url": _model_url(model_id),
        "thumbnail_url": thumbnail,
        "creator": _creator_name(entry),
        "license": license_text,
        "likes": _extract_likes(entry),
        "downloads": _as_int(entry.get("downloads")),
        "created_at": _parse_datetime(entry.get("createTime")),
        "tags": _parse_tags(entry.get("tags")),
    }


def _parse_categories(attributes: Any) -> list[str]:
    if not isinstance(attributes, dict):
        return []
    categories: list[str] = []
    cat_obj = attributes.get("categories")
    if isinstance(cat_obj, dict):
        for key in ("domain", "subdomain", "category"):
            raw = cat_obj.get(key)
            if isinstance(raw, dict):
                raw = raw.get("value")
            if isinstance(raw, str) and raw.strip() and raw.strip() not in categories:
                categories.append(raw.strip())
    for key in ("domain", "subdomain"):
        raw = attributes.get(key)
        if isinstance(raw, dict):
            raw = raw.get("value")
        if isinstance(raw, str) and raw.strip() and raw.strip() not in categories:
            categories.append(raw.strip())
    return categories


def _model_binaries(binaries: Any) -> list[dict[str, Any]]:
    """Summarize downloadable/geometry binaries for ModelDetail.metadata."""
    if not isinstance(binaries, dict):
        return []
    summary: list[dict[str, Any]] = []
    for name, binary in binaries.items():
        if not isinstance(binary, dict):
            continue
        ext = str(binary.get("ext", "")).lower()
        if name.startswith(("bot_", "custom_")) or name in {"log", "trimBim", "stl"}:
            continue
        if ext not in _MODEL_BINARY_EXTS:
            continue
        content_url = _content_url(binary)
        is_public = _is_public_content_url(content_url)
        summary.append(
            {
                "name": name,
                "ext": ext,
                "size_bytes": _as_int(binary.get("fileSize")) or None,
                "url": binary.get("url"),
                "content_url": content_url,
                "is_public": is_public,
                "original_file_name": binary.get("originalFileName"),
            }
        )
        if len(summary) >= 20:
            break
    return summary


def _model_files(binaries: Any, model_id: str) -> list[SourceFile]:
    """Extract anonymously downloadable public binaries as SourceFiles."""
    if not isinstance(binaries, dict):
        return []
    candidates: list[tuple[int, str, SourceFile]] = []
    seen_urls: set[str] = set()
    for name, binary in binaries.items():
        if not isinstance(binary, dict):
            continue
        if not isinstance(name, str):
            continue
        if name.startswith(("bot_", "custom_")) or name in {"log", "trimBim"}:
            continue
        ext = str(binary.get("ext", "")).lower().strip(".")
        if ext not in _MODEL_BINARY_EXTS:
            continue
        content_url = _content_url(binary)
        if not _is_public_content_url(content_url) or content_url in seen_urls:
            continue
        assert content_url is not None
        seen_urls.add(content_url)

        original = binary.get("originalFileName")
        if isinstance(original, str) and original.strip():
            filename = original.strip().replace("\\", "/").rsplit("/", 1)[-1]
            if "." not in filename:
                filename = f"{filename}.{ext}"
        else:
            filename = f"{model_id}.{ext}"
        candidates.append(
            (
                _PUBLIC_BINARY_PRIORITY.get(ext, 99),
                filename,
                SourceFile(
                    name=filename,
                    url=content_url,
                    size_bytes=_as_int(binary.get("fileSize")) or None,
                    format=_FILE_EXT_FORMATS.get(ext, FileFormat.OTHER),
                ),
            )
        )
    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates]


def _parse_model_detail(entry: dict[str, Any], *, fallback_id: str) -> ModelDetail:
    fields = _parse_entity_fields(entry, fallback_id=fallback_id)
    attributes = entry.get("attributes")
    binaries = entry.get("binaries")
    images = _image_urls(binaries)
    thumbnail = fields["thumbnail_url"]
    if not images and thumbnail:
        images = [thumbnail]
    if not thumbnail and images:
        thumbnail = images[0]

    description = fields["description"]
    if description:
        description = f"{description}\n\n{NO_FILES_NOTE}"
    else:
        description = NO_FILES_NOTE

    metadata: dict[str, Any] = {
        "review_count": _as_int(entry.get("reviewCount")),
        "views": _as_int(entry.get("views")),
        "downloads": _as_int(entry.get("downloads")),
        "comment_count": _as_int(entry.get("commentCount")),
        "material_count": _as_int(entry.get("materialCount")),
        "content_type": entry.get("contentType"),
        "entity_type": entry.get("type"),
        "copyright": entry.get("copyright") or None,
        "modify_time": entry.get("modifyTime"),
        "binaries": _model_binaries(binaries),
    }
    if isinstance(attributes, dict):
        skp = attributes.get("skp")
        if isinstance(skp, dict):
            polygons = skp.get("polygons")
            if isinstance(polygons, dict):
                polygons = polygons.get("value")
            if polygons is not None:
                metadata["polygons"] = polygons
            client_version = skp.get("clientVersion")
            if isinstance(client_version, dict):
                client_version = client_version.get("value")
            if isinstance(client_version, str) and client_version.strip():
                metadata["sketchup_client_version"] = client_version.strip()

    fields["description"] = description
    fields["thumbnail_url"] = thumbnail
    return ModelDetail(
        **fields,
        files=_model_files(binaries, fields["id"]),
        images=images,
        categories=_parse_categories(attributes),
        softwares=[],
        comments=[],
        related_models=[],
        metadata=metadata,
    )


class Warehouse3DSource(Source):
    """Source adapter for SketchUp 3D Warehouse (3dwarehouse.sketchup.com)."""

    name = SourceName.WAREHOUSE3D
    default_page_size = DEFAULT_PAGE_SIZE
    max_page_size = MAX_PAGE_SIZE

    async def is_available(self) -> bool:
        """3D Warehouse's public search/detail API needs no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search 3D Warehouse models matching *query*.

        Returns an empty list (or partial results) on HTTP/parse errors so a
        single failing source cannot abort a multi-source search.
        """
        query = (query or "").strip()
        resolved = self.resolve_limit(limit)
        if not query or resolved <= 0:
            return []

        per_page = self.request_page_size(resolved)
        max_pages = max(1, math.ceil(resolved / per_page))
        results: list[SearchResult] = []
        offset = 0

        try:
            async with make_http_client(
                headers=_request_headers(),
                use_proxy=True,
                source=SourceName.WAREHOUSE3D.value,
            ) as client:
                for page in range(max_pages):
                    params: dict[str, Any] = {
                        "q": query,
                        "contentType": "3dw",
                        "offset": offset,
                        "count": per_page,
                        "showBinaryMetadata": "true",
                        "recordEvent": "false",
                    }
                    try:
                        data = await client.get(ENTITIES_URL, params=params)
                    except httpx.HTTPError as exc:
                        logger.warning(
                            "3D Warehouse search failed (HTTP error, page %s): %s", page + 1, exc
                        )
                        break
                    except Exception as exc:
                        logger.warning("3D Warehouse search failed (page %s): %s", page + 1, exc)
                        break

                    if not isinstance(data, dict):
                        logger.warning("3D Warehouse search: unexpected response type")
                        break
                    entries = data.get("entries")
                    if not isinstance(entries, list) or not entries:
                        break

                    for item in entries:
                        if len(results) >= resolved:
                            break
                        if not isinstance(item, dict):
                            continue
                        try:
                            results.append(SearchResult(**_parse_entity_fields(item)))
                        except Exception as exc:
                            logger.warning(
                                "3D Warehouse search: failed to parse item %s: %s",
                                item.get("id"),
                                exc,
                            )

                    offset += len(entries)
                    if len(results) >= resolved:
                        break
                    if len(entries) < per_page:
                        break
                    total = _as_int(data.get("total"))
                    if total and offset >= total:
                        break
        except Exception as exc:
            logger.warning("3D Warehouse search failed: %s", exc)

        return results[:resolved]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a 3D Warehouse model by id or URL.

        Raises:
            ValueError: If the id is invalid, the model is missing/deleted, or
                the API response is malformed.
        """
        normalized = _normalize_model_id(model_id)
        url = f"{ENTITIES_URL}/{urllib.parse.quote(normalized, safe='')}"
        params = {
            "show": "all",
            "showAttributes": "true",
            "showBinaryMetadata": "true",
            "recordEvent": "false",
        }
        try:
            async with make_http_client(
                headers=_request_headers(),
                use_proxy=True,
                source=SourceName.WAREHOUSE3D.value,
            ) as client:
                data = await client.get(url, params=params)
        except httpx.HTTPStatusError as exc:
            status = getattr(exc.response, "status_code", None)
            if status == 404:
                raise ValueError(f"3D Warehouse model {normalized!r} not found") from exc
            raise ValueError(f"3D Warehouse get({normalized!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"3D Warehouse get({normalized!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"3D Warehouse get({normalized!r}) failed: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"3D Warehouse get({normalized!r}): unexpected response shape")
        if not data.get("id"):
            message = data.get("message") or data.get("errorId") or "missing entity id"
            raise ValueError(f"3D Warehouse model {normalized!r} not found: {message}")
        try:
            return _parse_model_detail(data, fallback_id=normalized)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"3D Warehouse get({normalized!r}) parse failed: {exc}") from exc


# Convenience alias for callers using the spelled-out module/file name.
ThreeDWarehouseSource = Warehouse3DSource
