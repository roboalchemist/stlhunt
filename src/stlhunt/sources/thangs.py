"""Thangs source — no-auth search via reverse-engineered API.

The Thangs search API is undocumented and requires no credentials for basic
search. All calls are wrapped in try/except to degrade gracefully (log warning,
return empty) rather than hard-crashing.

Note: Downloading files requires a Thangs account (JWT auth). The search result
exposes a ``downloadUrl`` endpoint but calling it without credentials returns
HTTP 401.
"""

from __future__ import annotations

import logging
from datetime import datetime
from urllib.parse import quote

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://thangs.com/api"
SEARCH_URL = f"{BASE_URL}/models/v3/search-by-text"
DETAIL_URL = f"{BASE_URL}/models/v2"

# Thangs blocks requests without a browser User-Agent.
_BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"


def _parse_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp, returning None for missing/invalid values."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _detect_format(filename: str) -> FileFormat:
    """Infer FileFormat from a filename extension."""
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


def _result_to_search_result(item: dict) -> SearchResult | None:
    """Convert a single Thangs search result dict to a SearchResult.

    Returns None if the item is malformed or not from the Thangs domain.
    """
    try:
        if item.get("domain") != "Thangs":
            return None

        model_id = str(item["modelId"])
        tags = list(item.get("tags") or [])

        return SearchResult(
            id=model_id,
            source=SourceName.THANGS,
            title=item.get("name") or "",
            description=None,
            url=item.get("modelPageUrl") or f"https://thangs.com/m/{model_id}",
            thumbnail_url=item.get("thumbnailUrl") or None,
            creator=item.get("ownerUsername") or None,
            likes=item.get("likesCount") or 0,
            downloads=item.get("downloadCount") or 0,
            tags=tags,
        )
    except Exception as exc:
        logger.warning("Thangs: failed to parse result item %s: %s", item.get("modelId"), exc)
        return None


class ThangsSource(Source):
    """Source adapter for thangs.com using the unofficial search API."""

    name = SourceName.THANGS
    default_page_size = 50

    async def is_available(self) -> bool:
        """Always available — no credentials required for search."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Thangs for models matching *query*.

        Returns an empty list on any HTTP or parse error so callers continue to
        function even when the unofficial API misbehaves.
        Only results with ``domain == "Thangs"`` are included (some searches
        return cross-platform results from partner sites).
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {
            "page": 0,
            "searchTerm": query,
            "pageSize": self.request_page_size(limit),
            "collapse": "true",
            "freeModels": "true",
        }
        try:
            async with HTTPClient(headers={"User-Agent": _BROWSER_UA}) as client:
                data = await client.get(SEARCH_URL, params=params)
        except httpx.HTTPError as exc:
            logger.warning("Thangs search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Thangs search failed (unexpected error): %s", exc)
            return []

        try:
            raw_results = data["results"]
        except (KeyError, TypeError) as exc:
            logger.warning("Thangs search: unexpected response shape: %s", exc)
            return []

        if not raw_results:
            return []

        results: list[SearchResult] = []
        for item in raw_results:
            parsed = _result_to_search_result(item)
            if parsed is not None:
                results.append(parsed)

        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch details for a single Thangs model by ID.

        Uses the public v2 model endpoint by numeric ID (text-searching a
        numeric ID does not work).  The ``files`` list contains a single entry
        pointing at the Thangs download-URL endpoint; downloading requires a
        Thangs account (JWT auth), so the endpoint returns HTTP 401 without
        credentials.

        Raises ValueError if the model cannot be found or the response is
        malformed.
        """
        url = f"{DETAIL_URL}/{quote(str(model_id), safe='')}"
        try:
            async with HTTPClient(headers={"User-Agent": _BROWSER_UA}) as client:
                data = await client.get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"Thangs model {model_id!r} not found") from exc
            raise ValueError(f"Thangs get({model_id!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Thangs get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Thangs get({model_id!r}) failed (unexpected): {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Thangs get({model_id!r}): unexpected response shape")

        raw_id = data.get("id")
        if raw_id is None:
            raise ValueError(f"Thangs model {model_id!r} not found")
        model_id_str = str(raw_id)

        parts = [p for p in (data.get("parts") or []) if isinstance(p, dict)]
        attachments = [a for a in (data.get("attachments") or []) if isinstance(a, dict)]

        primary_part: dict | None = next((p for p in parts if p.get("isPrimary")), None)
        if primary_part is None and data.get("primary"):
            primary_part = next((p for p in parts if p.get("name") == data.get("primary")), None)
        if primary_part is None and parts:
            primary_part = parts[0]

        # Pick a representative thumbnail: primary part render, any part render,
        # first image attachment, then the legacy top-level image field.
        thumbnail_url: str | None = None
        candidates: list[dict] = ([primary_part] if primary_part else []) + [
            p for p in parts if p is not primary_part
        ]
        for part in candidates:
            candidate = part.get("thumbnailUrl")
            if isinstance(candidate, str) and candidate:
                thumbnail_url = candidate
                break
        if thumbnail_url is None:
            for attachment in attachments:
                candidate = attachment.get("imageUrl")
                if isinstance(candidate, str) and candidate:
                    thumbnail_url = candidate
                    break
        if thumbnail_url is None:
            candidate = data.get("image")
            if isinstance(candidate, str) and candidate:
                thumbnail_url = candidate

        images: list[str] = []
        if thumbnail_url:
            images.append(thumbnail_url)
        for attachment in attachments:
            candidate = attachment.get("imageUrl")
            if isinstance(candidate, str) and candidate and candidate not in images:
                images.append(candidate)

        raw_tags = data.get("tags") or []
        tags = [t for t in raw_tags if isinstance(t, str) and t]

        raw_owner = data.get("owner")
        creator = (
            raw_owner.get("username")
            if isinstance(raw_owner, dict) and raw_owner.get("username")
            else data.get("ownerUsername") or data.get("updatingUser") or None
        )

        raw_license = data.get("license")
        license_name: str | None = None
        if isinstance(raw_license, str) and raw_license.strip():
            cleaned = raw_license.strip().rstrip("/").rsplit("/", 1)[-1]
            if cleaned.lower().endswith(".txt"):
                cleaned = cleaned[:-4]
            license_name = cleaned or None

        raw_file_types = data.get("fileTypes")
        fallback_ext = (
            str(raw_file_types[0]).lower()
            if isinstance(raw_file_types, list) and raw_file_types
            else "stl"
        )
        primary_name = (primary_part or {}).get("name") or data.get("primary") or ""
        primary_ext = (
            str(primary_name).rsplit(".", 1)[1].lower()
            if isinstance(primary_name, str) and "." in primary_name
            else fallback_ext
        )
        file_name = f"model-{model_id_str}.{primary_ext} (requires Thangs login)"
        fmt = _detect_format(f"model.{primary_ext}")
        size_bytes: int | None = None
        if primary_part is not None and primary_part.get("size") is not None:
            try:
                size_bytes = int(primary_part["size"])
            except (TypeError, ValueError):
                size_bytes = None

        download_url = (
            data.get("downloadUrl") or f"{BASE_URL}/v2/models/{model_id_str}/download-url"
        )
        files = [
            SourceFile(
                name=file_name,
                url=str(download_url),
                size_bytes=size_bytes,
                format=fmt,
            )
        ]

        categories: list[str] = []
        for cat in data.get("v3Categories") or []:
            if isinstance(cat, dict) and isinstance(cat.get("name"), str) and cat["name"]:
                categories.append(cat["name"])
            elif isinstance(cat, str) and cat:
                categories.append(cat)

        return ModelDetail(
            id=model_id_str,
            source=SourceName.THANGS,
            title=data.get("name") or "",
            description=data.get("description") or None,
            url=f"https://thangs.com/m/{model_id_str}",
            thumbnail_url=thumbnail_url,
            creator=creator,
            license=license_name,
            likes=data.get("likesCount") or 0,
            downloads=data.get("downloadCount") or 0,
            created_at=_parse_timestamp(data.get("created") or data.get("published")),
            tags=tags,
            images=images,
            files=files,
            categories=categories,
        )
