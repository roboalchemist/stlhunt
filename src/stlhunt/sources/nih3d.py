"""NIH 3D Print Exchange source — public domain scientific/medical models.

The NIH 3D Print Exchange (https://3d.nih.gov) provides free, scientifically
accurate 3D-printable models of biological structures, medical devices, and
scientific equipment. No authentication is required.

Since there is no search API, search is implemented by fetching recent IDs
in parallel batches and filtering by whole-word keyword matches on
title/description/keywords/category/collections.
"""

from __future__ import annotations

import asyncio
import logging
import os
import re

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://3d.nih.gov/api"
#: Highest existing entry id (verified live 2026-12-18: 24014 is 200,
#: 24015-24200 are 404).  Override with STLHUNT_NIH3D_MAX_ID if new entries
#: are published before this constant is refreshed.
MAX_ID = 24014

# Number of recent IDs to scan when searching
_SEARCH_SCAN_COUNT = 200
# Concurrent requests per batch
_BATCH_SIZE = 20

_FILE_EXT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_IMAGE_FORMATS = {"png", "jpg", "jpeg", "gif", "tiff"}


def _detect_format_from_extension(filename: str) -> FileFormat:
    """Infer FileFormat from a filename or file format string."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else filename.lower()
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _detect_format_from_api(fmt: str) -> FileFormat:
    """Map API fileFormat string (e.g. 'STL', 'OBJ') to FileFormat enum."""
    return _FILE_EXT_MAP.get(fmt.lower(), FileFormat.OTHER)


def _normalize_id(model_id: str) -> int:
    """Normalize model_id to integer, stripping '3DPX-' prefix if present.

    Accepts: '3DPX-021858', '21858', '21858'
    Returns: 21858
    """
    cleaned = model_id.strip()
    if cleaned.upper().startswith("3DPX-"):
        cleaned = cleaned[5:]
    try:
        return int(cleaned)
    except ValueError as exc:
        raise ValueError(f"Invalid NIH 3D model ID: {model_id!r}") from exc


def _public_file_url(file_data: dict) -> str:
    """Return the public download URL for an NIH 3D file entry."""
    file_id = file_data.get("fileId")
    if file_id is not None:
        return f"https://3d.nih.gov/api/files/{file_id}"
    location = file_data.get("s3Location") or ""
    return location if isinstance(location, str) else ""


def _entry_to_search_result(data: dict) -> SearchResult:
    """Convert a raw API entry dict to a SearchResult."""
    entry_id = str(data.get("entryId", ""))
    threedpx_id = data.get("threedpxId", f"3DPX-{entry_id.zfill(6)}")

    submissions = data.get("submissions") or []
    sub = submissions[0] if submissions else {}
    meta = sub.get("metadata") or {}

    title = meta.get("title") or data.get("category") or threedpx_id
    description = meta.get("description") or None
    license_str = meta.get("license") or None
    creator = meta.get("author") or None

    # Build tags from keywords + category
    keywords = [k for k in (data.get("keywords") or []) if isinstance(k, str)]
    category = data.get("category") or ""
    tags: list[str] = list(keywords)
    if category and category not in tags:
        tags.append(category)

    # collections as additional tags
    for coll in data.get("collections") or []:
        if isinstance(coll, str) and coll not in tags:
            tags.append(coll)

    # Look for thumbnail: PNG/JPG in workflowRuns[].outputFiles
    thumbnail_url: str | None = None
    for run in sub.get("workflowRuns") or []:
        for out_file in run.get("outputFiles") or []:
            fmt = (out_file.get("fileFormat") or "").lower()
            if fmt in _IMAGE_FORMATS:
                url_str = _public_file_url(out_file)
                if url_str:
                    thumbnail_url = url_str
                    break
        if thumbnail_url:
            break

    url = f"https://3d.nih.gov/entries/{threedpx_id}"

    return SearchResult(
        id=entry_id,
        source=SourceName.NIH3D,
        title=title,
        description=description,
        url=url,
        thumbnail_url=thumbnail_url,
        creator=creator,
        license=license_str,
        tags=tags,
    )


def _entry_to_model_detail(data: dict) -> ModelDetail:
    """Convert a raw API entry dict to a ModelDetail."""
    entry_id = str(data.get("entryId", ""))
    threedpx_id = data.get("threedpxId", f"3DPX-{entry_id.zfill(6)}")

    submissions = data.get("submissions") or []
    sub = submissions[0] if submissions else {}
    meta = sub.get("metadata") or {}

    title = meta.get("title") or data.get("category") or threedpx_id
    description = meta.get("description") or None
    license_str = meta.get("license") or None
    creator = meta.get("author") or None

    # Build tags from keywords + category
    keywords = [k for k in (data.get("keywords") or []) if isinstance(k, str)]
    category = data.get("category") or ""
    tags: list[str] = list(keywords)
    if category and category not in tags:
        tags.append(category)

    for coll in data.get("collections") or []:
        if isinstance(coll, str) and coll not in tags:
            tags.append(coll)

    # Collect image URLs from workflowRuns
    images: list[str] = []
    thumbnail_url: str | None = None
    for run in sub.get("workflowRuns") or []:
        for out_file in run.get("outputFiles") or []:
            fmt = (out_file.get("fileFormat") or "").lower()
            if fmt in _IMAGE_FORMATS:
                loc = _public_file_url(out_file)
                if not loc:
                    continue
                images.append(loc)
                if thumbnail_url is None:
                    thumbnail_url = loc

    # Collect 3D files from inputFiles (preferred) and workflowRuns outputFiles
    _3d_formats = {"stl", "obj", "ply", "3mf", "step", "stp"}
    files: list[SourceFile] = []
    seen_urls: set[str] = set()

    for input_file in sub.get("inputFiles") or []:
        fmt_str = (input_file.get("fileFormat") or "").lower()
        if fmt_str not in _3d_formats:
            continue
        url_str = _public_file_url(input_file)
        if not url_str or url_str in seen_urls:
            continue
        seen_urls.add(url_str)
        name = input_file.get("name") or f"file_{input_file.get('fileId', '')}.{fmt_str}"
        files.append(
            SourceFile(
                name=name,
                url=url_str,
                size_bytes=input_file.get("fileSize") or None,
                format=_detect_format_from_api(fmt_str),
            )
        )

    for run in sub.get("workflowRuns") or []:
        for out_file in run.get("outputFiles") or []:
            fmt_str = (out_file.get("fileFormat") or "").lower()
            if fmt_str not in _3d_formats:
                continue
            url_str = _public_file_url(out_file)
            if not url_str or url_str in seen_urls:
                continue
            seen_urls.add(url_str)
            name = out_file.get("name") or f"output_{out_file.get('fileId', '')}.{fmt_str}"
            files.append(
                SourceFile(
                    name=name,
                    url=url_str,
                    size_bytes=out_file.get("fileSize") or None,
                    format=_detect_format_from_api(fmt_str),
                )
            )

    url = f"https://3d.nih.gov/entries/{threedpx_id}"

    return ModelDetail(
        id=entry_id,
        source=SourceName.NIH3D,
        title=title,
        description=description,
        url=url,
        thumbnail_url=thumbnail_url,
        creator=creator,
        license=license_str,
        tags=tags,
        files=files,
        images=images,
    )


def _token_matches(token: str, text: str) -> bool:
    """Return True if *token* occurs in *text* on word boundaries.

    Allows an optional plural suffix (``s``/``es``) so a singular query such as
    ``biomacromolecule`` still matches ``Biomacromolecules`` while preventing
    substring false positives like ``mount`` matching ``amount``.
    """
    if not token:
        return False
    pattern = rf"(?<![a-z0-9]){re.escape(token)}(?:e?s)?(?![a-z0-9])"
    return re.search(pattern, text) is not None


def _matches_query(data: dict, query: str) -> bool:
    """Return True if every query token matches the entry on word boundaries."""
    tokens = [t for t in (query or "").lower().split() if t]
    if not tokens:
        return False

    submissions = data.get("submissions") or []
    sub = submissions[0] if submissions else {}
    meta = sub.get("metadata") or {}

    fields = [
        meta.get("title") or "",
        meta.get("description") or "",
        data.get("category") or "",
    ]
    fields += [k for k in (data.get("keywords") or []) if isinstance(k, str)]
    fields += [c for c in (data.get("collections") or []) if isinstance(c, str)]
    haystack = " ".join(str(f) for f in fields if f).lower()
    return all(_token_matches(token, haystack) for token in tokens)


def _resolve_max_id() -> int:
    """Return the search scan upper bound, allowing an env override."""
    override = os.environ.get("STLHUNT_NIH3D_MAX_ID")
    if override:
        try:
            value = int(override)
            if value > 0:
                return value
        except ValueError:
            pass
    return MAX_ID


class NIH3DSource(Source):
    """NIH 3D Print Exchange source adapter.

    Fully public — no authentication required.
    Entries are fetched by integer ID from the /api/entries/{id} endpoint.
    Search is implemented by sampling recent IDs concurrently and filtering
    by whole-word keyword matches on description, keywords, category, and
    collections.
    """

    name = SourceName.NIH3D
    default_page_size = 50

    async def is_available(self) -> bool:
        """Always available — no credentials required."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search for models by scanning recent IDs and filtering by query.

        NIH 3D has no search endpoint. We scan the most recent
        _SEARCH_SCAN_COUNT IDs in parallel batches of _BATCH_SIZE,
        filter by whole-word query terms, and stop early once we have
        `limit` matches.

        Args:
            query: Search keywords (case-insensitive, whole-word match).
            limit: Maximum results to return (default: website page size 50).

        Returns:
            Up to `limit` SearchResult objects matching the query.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        results: list[SearchResult] = []
        start_id = _resolve_max_id()
        end_id = max(1, start_id - _SEARCH_SCAN_COUNT + 1)

        # Walk backwards from MAX_ID in batches
        current_id = start_id
        while current_id >= end_id and len(results) < limit:
            batch_start = max(end_id, current_id - _BATCH_SIZE + 1)
            batch_ids = list(range(current_id, batch_start - 1, -1))

            fetched = await asyncio.gather(
                *[self._fetch_entry(eid) for eid in batch_ids],
                return_exceptions=False,
            )

            for entry in fetched:
                if entry is None:
                    continue
                if _matches_query(entry, query):
                    results.append(_entry_to_search_result(entry))
                    if len(results) >= limit:
                        break

            current_id = batch_start - 1

        return results[:limit]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by NIH 3D entry ID.

        Args:
            model_id: Can be '3DPX-021858', '21858', or integer string.

        Returns:
            ModelDetail with files, images, tags, and metadata.

        Raises:
            ValueError: If the model is not found (404) or ID is invalid.
        """
        numeric_id = _normalize_id(model_id)
        url = f"{BASE_URL}/entries/{numeric_id}"

        try:
            async with HTTPClient(
                headers={"User-Agent": "stlhunt/0.1.0"},
                timeout=30.0,
            ) as client:
                response = await client.get_response(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"NIH 3D entry not found: {model_id!r}") from exc
            raise

        return _entry_to_model_detail(response.json())

    async def _fetch_entry(self, entry_id: int) -> dict | None:
        """Fetch a single entry by integer ID.

        Returns None on 404 or any error (entries may be sparse).
        """
        url = f"{BASE_URL}/entries/{entry_id}"
        try:
            async with HTTPClient(
                headers={"User-Agent": "stlhunt/0.1.0"},
                timeout=10.0,
            ) as client:
                response = await client.get_response(url)
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 404:
                logger.debug("NIH 3D entry %d fetch failed: %s", entry_id, exc)
            return None
        except httpx.HTTPError as exc:
            logger.debug("NIH 3D entry %d fetch failed: %s", entry_id, exc)
            return None
        except Exception as exc:
            logger.debug("NIH 3D entry %d fetch failed (parse/other): %s", entry_id, exc)
            return None
