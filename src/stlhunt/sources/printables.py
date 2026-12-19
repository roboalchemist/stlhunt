"""Printables (by Prusa) source adapter using the unofficial GraphQL API.

The Printables GraphQL API is undocumented and public — it works without
credentials.  Optionally, a bearer token from a logged-in session (the
``auth.access_token`` cookie value, or a developer token) raises rate limits
and unlocks account-scoped data; see ``stlhunt auth`` and the
``printables_token`` config key.

The API may change without notice, so all calls are wrapped in try/except to
degrade gracefully (log warning, return empty) rather than hard-crashing.
"""

from __future__ import annotations

import logging
import re
import urllib.parse

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

GRAPHQL_URL = "https://api.printables.com/graphql/"
MEDIA_BASE = "https://media.printables.com"
MODEL_BASE = "https://www.printables.com/model"

_SEARCH_QUERY = """
query SearchPrints($query: String!, $limit: Int!) {
  searchPrints2(query: $query, offset: 0, limit: $limit) {
    items {
      id
      name
      slug
      summary
      image { filePath }
      user { publicUsername }
      likesCount
      downloadCount
      stls { name }
      tags { name }
    }
  }
}
"""

_GET_QUERY = """
query GetPrint($id: ID!) {
  print(id: $id) {
    id
    name
    slug
    summary
    description
    images { filePath }
    user { publicUsername }
    likesCount
    downloadCount
    stls { name fileSize filePreviewPath }
    tags { name }
  }
}
"""


def _auth_headers() -> dict[str, str]:
    """Auth headers for the Printables API.

    Prefers the auth.* session-cookie header (longer-lived — carries
    auth.refresh_token) and falls back to the short-lived bearer token.
    """
    from stlhunt.config import get_config

    cfg = get_config()
    if cfg.printables_session_cookie:
        return {"Cookie": cfg.printables_session_cookie}
    if cfg.printables_token:
        return {"Authorization": f"Bearer {cfg.printables_token}"}
    return {}


def _thumbnail_url(file_path: str | None) -> str | None:
    """Build a full media URL from a relative filePath, or return None."""
    if not file_path:
        return None
    if file_path.startswith("http"):
        return file_path
    return f"{MEDIA_BASE}/{file_path.lstrip('/')}"


def _model_url(model_id: str, slug: str | None) -> str:
    """Build the canonical model page URL."""
    if slug:
        return f"{MODEL_BASE}/{model_id}-{slug}"
    return f"{MODEL_BASE}/{model_id}"


_PREVIEW_SUFFIX_RE = re.compile(r"^(?P<stem>.+)_preview\.(?P<ext>[A-Za-z0-9]+)$", re.IGNORECASE)
_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif"})


def _model_extension(filename: str) -> str:
    """Return a lower-case model-file extension, or '' when unusable."""
    name = (filename or "").strip()
    if "." not in name:
        return ""
    ext = name.rsplit(".", 1)[1].strip().lower()
    if not ext or f".{ext}" in _IMAGE_EXTENSIONS:
        return ""
    return ext


def _resolve_file_url(file_preview_path: str | None, filename: str) -> str:
    """Resolve a real model-file download URL from a Printables preview path.

    The GraphQL API only exposes ``stls.filePreviewPath`` (a preview image),
    not a direct file URL. For files stored in the standard
    ``.../stls/<id>_<uuid>/<slug>_preview.png`` layout, the model sits next to
    the preview with the ``_preview`` suffix stripped and the original file's
    extension. Newer records can have opaque preview hashes
    (``.../previews/<hash>.png``) that do not reveal the model file path; in
    that case return an empty URL instead of handing the preview image to the
    downloader as if it were the model.
    """
    if not file_preview_path:
        return ""
    raw = file_preview_path.strip()
    if not raw:
        return ""
    parsed = urllib.parse.urlsplit(raw)
    url_path = parsed.path
    match = _PREVIEW_SUFFIX_RE.match(url_path)
    if match:
        ext = _model_extension(filename)
        if not ext:
            return ""
        resolved_path = f"{match.group('stem')}.{ext}"
        if parsed.scheme in ("http", "https") and parsed.netloc:
            return urllib.parse.urlunsplit((parsed.scheme, parsed.netloc, resolved_path, "", ""))
        return f"{MEDIA_BASE}/{resolved_path.lstrip('/')}"

    lowered = url_path.lower()
    basename = lowered.rsplit("/", 1)[-1]
    suffix = f".{basename.rsplit('.', 1)[1]}" if "." in basename else ""
    if (
        suffix in _IMAGE_EXTENSIONS
        or "_preview." in lowered
        or "/previews/" in lowered
        or "/preview/" in lowered
        or "/cache/preview/" in lowered
    ):
        return ""
    if parsed.scheme in ("http", "https") and parsed.netloc:
        return raw
    return f"{MEDIA_BASE}/{raw.lstrip('/')}"


def _detect_format(filename: str) -> FileFormat:
    """Infer FileFormat from the filename extension."""
    name_lower = filename.lower()
    if name_lower.endswith(".stl"):
        return FileFormat.STL
    if name_lower.endswith(".obj"):
        return FileFormat.OBJ
    if name_lower.endswith((".step", ".stp")):
        return FileFormat.STEP
    if name_lower.endswith(".3mf"):
        return FileFormat.THREE_MF
    if name_lower.endswith(".ply"):
        return FileFormat.PLY
    return FileFormat.OTHER


class PrintablesSource(Source):
    """Source adapter for printables.com using the unofficial GraphQL API."""

    name = SourceName.PRINTABLES
    default_page_size = 36
    max_page_size = 100

    async def is_available(self) -> bool:
        """Always available — no auth required."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Printables for models matching *query*.

        Returns an empty list on any HTTP or parse error so that callers
        continue to function even when the unofficial API misbehaves.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        page_size = self.request_page_size(limit)
        payload = {
            "query": _SEARCH_QUERY,
            "variables": {"query": query, "limit": page_size},
        }
        try:
            async with make_http_client(
                headers=_auth_headers(), use_proxy=True, source=SourceName.PRINTABLES.value
            ) as client:
                data = await client.post(GRAPHQL_URL, json=payload)
        except httpx.HTTPError as exc:
            logger.warning("Printables search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Printables search failed (unexpected error): %s", exc)
            return []

        try:
            items = data["data"]["searchPrints2"]["items"] or []
        except (KeyError, TypeError) as exc:
            logger.warning("Printables search: unexpected response shape: %s", exc)
            return []

        results: list[SearchResult] = []
        for item in items:
            try:
                model_id = str(item["id"])
                slug = item.get("slug")
                image_node = item.get("image") or {}
                file_path = image_node.get("filePath") if isinstance(image_node, dict) else None
                user_node = item.get("user") or {}
                tags = [t["name"] for t in (item.get("tags") or []) if t.get("name")]

                results.append(
                    SearchResult(
                        id=model_id,
                        source=SourceName.PRINTABLES,
                        title=item.get("name") or "",
                        description=item.get("summary"),
                        url=_model_url(model_id, slug),
                        thumbnail_url=_thumbnail_url(file_path),
                        creator=(
                            user_node.get("publicUsername") if isinstance(user_node, dict) else None
                        ),
                        likes=item.get("likesCount") or 0,
                        downloads=item.get("downloadCount") or 0,
                        tags=tags,
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Printables search: failed to parse item %s: %s", item.get("id"), exc
                )

        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a single Printables model by ID.

        Raises ValueError if the model is not found or the response is malformed.
        """
        payload = {
            "query": _GET_QUERY,
            "variables": {"id": model_id},
        }
        try:
            async with make_http_client(
                headers=_auth_headers(), use_proxy=True, source=SourceName.PRINTABLES.value
            ) as client:
                data = await client.post(GRAPHQL_URL, json=payload)
        except httpx.HTTPError as exc:
            raise ValueError(f"Printables get({model_id!r}) failed: {exc}") from exc

        try:
            item = data["data"]["print"]
        except (KeyError, TypeError) as exc:
            raise ValueError(
                f"Printables get({model_id!r}): unexpected response shape: {exc}"
            ) from exc

        if item is None:
            raise ValueError(f"Printables model {model_id!r} not found")

        slug = item.get("slug")
        user_node = item.get("user") or {}
        tags = [t["name"] for t in (item.get("tags") or []) if t.get("name")]

        images_raw = item.get("images") or []
        image_urls = [
            url
            for img in images_raw
            if isinstance(img, dict)
            for url in [_thumbnail_url(img.get("filePath"))]
            if url
        ]

        files: list[SourceFile] = []
        for stl in item.get("stls") or []:
            if not isinstance(stl, dict):
                continue
            name = stl.get("name") or "file.stl"
            preview_path = stl.get("filePreviewPath") or ""
            download_url = _resolve_file_url(preview_path, name)
            if preview_path and not download_url:
                logger.warning(
                    "Printables get(%s): no download URL exposed for %s (preview: %s)",
                    model_id,
                    name,
                    preview_path,
                )
            size_bytes = stl.get("fileSize")
            files.append(
                SourceFile(
                    name=name,
                    url=download_url,
                    size_bytes=int(size_bytes) if size_bytes is not None else None,
                    format=_detect_format(name),
                )
            )

        return ModelDetail(
            id=str(item["id"]),
            source=SourceName.PRINTABLES,
            title=item.get("name") or "",
            description=item.get("summary") or item.get("description"),
            url=_model_url(str(item["id"]), slug),
            creator=(user_node.get("publicUsername") if isinstance(user_node, dict) else None),
            likes=item.get("likesCount") or 0,
            downloads=item.get("downloadCount") or 0,
            tags=tags,
            images=image_urls,
            files=files,
        )
