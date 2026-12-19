"""Smithsonian Open Access 3D source — ~2,339 museum 3D scans.

Uses the Smithsonian Open Access API. No auth required (uses DEMO_KEY).
Users can set STLHUNT_SMITHSONIAN_API_KEY for higher rate limits.
Register free at https://api.si.edu.
"""

from __future__ import annotations

import logging

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

SEARCH_URL = "https://api.si.edu/openaccess/api/v1.0/search"
CONTENT_URL = "https://api.si.edu/openaccess/api/v1.0/content/{item_id}"
DOWNLOAD_BASE = "https://3d-api.si.edu/content/document/3d_package:{uuid}/resources/"

_FILE_EXT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}


def _detect_format(filename: str) -> FileFormat:
    """Detect FileFormat from a filename extension."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _extract_uuid(url_field: str) -> str | None:
    """Extract UUID from Smithsonian url field.

    The url field has the form ``3d_package:{UUID}``.

    Returns the UUID string, or None if the format is not recognised.
    """
    prefix = "3d_package:"
    if url_field.startswith(prefix):
        return url_field[len(prefix) :]
    return None


def _row_to_search_result(row: dict) -> SearchResult:
    """Convert a single search-result row to a :class:`SearchResult`."""
    item_id = str(row.get("id", ""))
    title = row.get("title") or item_id

    # Creator: prefer data_source from descriptiveNonRepeating, fall back to unitCode
    content = row.get("content") or {}
    dnr = content.get("descriptiveNonRepeating") or {}

    # Thumbnail from top-level field, falling back to online media entries
    # (search rows often omit `thumbnail` even when media is present).
    thumbnail_url: str | None = row.get("thumbnail") or None
    if thumbnail_url is None:
        media_group = dnr.get("online_media") or {}
        for media in media_group.get("media") or []:
            media_url = media.get("thumbnail") or media.get("content") or ""
            if media_url:
                thumbnail_url = media_url
                break
    creator: str | None = dnr.get("data_source") or row.get("unitCode") or None

    # Tags from object_type in indexedStructured
    indexed = content.get("indexedStructured") or {}
    object_types = indexed.get("object_type") or []
    tags: list[str] = [t for t in object_types if isinstance(t, str)]

    # Description: first freetext note if present
    freetext = content.get("freetext") or {}
    notes = freetext.get("notes") or []
    description: str | None = None
    if notes:
        first = notes[0]
        description = (first.get("content") or "").strip() or None

    # Construct the public viewer URL using item id
    url_field = row.get("url") or ""
    uuid = _extract_uuid(url_field)
    if uuid:
        page_url = f"https://3d.si.edu/object/3d/{uuid}"
    else:
        # Fallback: use the SI content URL by item id
        page_url = f"https://si.edu/object/{item_id}"

    return SearchResult(
        id=item_id,
        source=SourceName.SMITHSONIAN,
        title=title,
        description=description,
        url=page_url,
        thumbnail_url=thumbnail_url,
        creator=creator,
        tags=tags,
    )


def _detail_to_model_detail(item_id: str, data: dict) -> ModelDetail:
    """Convert a detail endpoint response to a :class:`ModelDetail`.

    The detail endpoint wraps the record under ``response.row[0]`` (a list).
    Pass the already-unwrapped row dict.
    """
    title = data.get("title") or item_id

    content = data.get("content") or {}
    dnr = content.get("descriptiveNonRepeating") or {}
    creator: str | None = dnr.get("data_source") or data.get("unitCode") or None

    # Thumbnail
    thumbnail_url: str | None = data.get("thumbnail") or None

    # Tags
    indexed = content.get("indexedStructured") or {}
    object_types = indexed.get("object_type") or []
    tags: list[str] = [t for t in object_types if isinstance(t, str)]

    # Description
    freetext = content.get("freetext") or {}
    notes = freetext.get("notes") or []
    description: str | None = None
    if notes:
        first = notes[0]
        description = (first.get("content") or "").strip() or None

    # Extract UUID and build URLs
    url_field = data.get("url") or ""
    uuid = _extract_uuid(url_field)
    if uuid:
        page_url = f"https://3d.si.edu/object/3d/{uuid}"
    else:
        page_url = f"https://si.edu/object/{item_id}"

    # Build SourceFile entries from physicalDescription in freetext
    files: list[SourceFile] = []
    images: list[str] = []

    if uuid:
        # Attempt to find downloadable resource filenames from freetext.physicalDescription
        phys_descs = freetext.get("physicalDescription") or []
        for desc_entry in phys_descs:
            content_str = (desc_entry.get("content") or "").strip()
            if not content_str:
                continue
            # Each physicalDescription entry may name a resource file
            # e.g. "model.zip", "scan_data.glb"
            for token in content_str.split():
                token = token.strip(".,;")
                if "." in token:
                    file_url = f"{DOWNLOAD_BASE.format(uuid=uuid)}{token}"
                    fmt = _detect_format(token)
                    files.append(
                        SourceFile(
                            name=token,
                            url=file_url,
                            format=fmt,
                        )
                    )

    # Collect any image URLs from online_media
    media_group = dnr.get("online_media") or {}
    for media in media_group.get("media") or []:
        media_url = media.get("content") or media.get("thumbnail") or ""
        if media_url:
            images.append(media_url)
            if thumbnail_url is None:
                thumbnail_url = media_url

    return ModelDetail(
        id=item_id,
        source=SourceName.SMITHSONIAN,
        title=title,
        description=description,
        url=page_url,
        thumbnail_url=thumbnail_url,
        creator=creator,
        tags=tags,
        files=files,
        images=images,
    )


class SmithsonianSource(Source):
    """Smithsonian Open Access 3D source adapter.

    Provides access to ~2,339 museum 3D scans via the Smithsonian Open
    Access API. No registration required — the special ``DEMO_KEY`` value
    is accepted by the API for anonymous access.

    For higher rate limits, users can register a free key at
    https://api.si.edu and set ``STLHUNT_SMITHSONIAN_API_KEY``.
    """

    name = SourceName.SMITHSONIAN
    default_page_size = 24
    max_page_size = 1000

    def __init__(self) -> None:
        cfg = get_config()
        self.api_key: str = cfg.smithsonian_api_key or "DEMO_KEY"

    async def is_available(self) -> bool:
        """Always available — DEMO_KEY works without registration."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Smithsonian Open Access for 3D models matching *query*.

        Calls the Smithsonian search API with ``fq[]=type:3d_package`` to
        restrict results to 3D content only.

        Args:
            query: Keywords to search for.
            limit: Maximum number of results to return (default: website page size 24).

        Returns:
            Up to *limit* :class:`SearchResult` objects.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {
            "q": query,
            "fq[]": "type:3d_package",
            "api_key": self.api_key,
            "rows": str(self.request_page_size(limit)),
        }
        async with HTTPClient() as client:
            data = await client.get(SEARCH_URL, params=params)

        rows = (data.get("response") or {}).get("rows") or []
        results: list[SearchResult] = []
        for row in rows[:limit]:
            try:
                results.append(_row_to_search_result(row))
            except Exception as exc:
                logger.debug("Smithsonian: skipping row %s — %s", row.get("id"), exc)
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by Smithsonian item ID.

        Args:
            model_id: The item ID from a search result (e.g.
                ``"3dp-1709242684445-1712962901015-0"``).

        Returns:
            A :class:`ModelDetail` with files and images where available.

        Raises:
            ValueError: If the item is not found (404) or the response is
                malformed.
        """
        url = CONTENT_URL.format(item_id=model_id)
        params = {"api_key": self.api_key}

        async with HTTPClient() as client:
            data = await client.get(url, params=params)

        # Detail endpoint: response.row is a list with one element
        response = data.get("response") or {}
        rows = response.get("row") or []
        if not rows:
            raise ValueError(f"Smithsonian item not found: {model_id!r}")

        row = rows[0] if isinstance(rows, list) else rows
        return _detail_to_model_detail(model_id, row)
