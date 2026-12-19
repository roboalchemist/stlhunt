"""Thingiverse source adapter for stlhunt.

Thingiverse API is known to be unreliable — this adapter uses 5 retry attempts
with exponential backoff (max 30s) on 429 and 5xx responses.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://api.thingiverse.com"
V2_BASE_URL = "https://www.thingiverse.com/api/v2"
_V2_LOGIN_HINT = (
    "Run `python tools/thingiverse_login.py` (headless, 1Password or "
    "STLHUNT_THINGIVERSE_EMAIL/PASSWORD) to refresh the session."
)


def _looks_like_v2_token(token: str | None) -> bool:
    """Return True for a Thingiverse website JWT (new v2 API token)."""
    if not token:
        return False
    parts = token.split(".")
    return len(parts) == 3 and all(parts) and len(token) > 80


def _plain_text_from_html(value: Any) -> str | None:
    """Convert Thingiverse HTML descriptions to compact plain text."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = html_lib.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def extract_storage_state_token(state: Any) -> str | None:
    """Extract the Thingiverse ``tv_access_token`` JWT from a storage_state dict.

    The site stores ``localStorage.tv_access_token`` as a JSON object shaped
    ``{"data": "<jwt>", "expires": "..."}``. Also accepts a raw JWT string for
    resilience across site revisions.
    """
    if not isinstance(state, dict):
        return None
    origins = state.get("origins")
    if not isinstance(origins, list):
        return None
    for origin in origins:
        if not isinstance(origin, dict):
            continue
        origin_url = str(origin.get("origin") or "").lower()
        if "thingiverse.com" not in origin_url:
            continue
        for item in origin.get("localStorage") or []:
            if not isinstance(item, dict) or item.get("name") != "tv_access_token":
                continue
            raw = item.get("value")
            if not isinstance(raw, str) or not raw.strip():
                continue
            token: Any = raw.strip()
            try:
                parsed = json.loads(token)
            except (ValueError, TypeError):
                parsed = None
            if isinstance(parsed, dict):
                token = parsed.get("data")
            if isinstance(token, str) and _looks_like_v2_token(token):
                return token
    return None


_FILE_EXT_MAP: dict[str, FileFormat] = {
    ".stl": FileFormat.STL,
    ".obj": FileFormat.OBJ,
    ".step": FileFormat.STEP,
    ".stp": FileFormat.STEP,
    ".3mf": FileFormat.THREE_MF,
    ".ply": FileFormat.PLY,
}


def _format_from_filename(name: str) -> FileFormat:
    """Infer FileFormat from a filename extension."""
    ext = "." + name.rsplit(".", 1)[-1].lower() if "." in name else ""
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _should_retry_thingiverse(exc: BaseException) -> bool:
    """Retry on 429 and 5xx HTTP errors (not 401/403/404)."""
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        return code == 429 or code >= 500
    return False


class ThingiverseSource(Source):
    """Thingiverse source adapter.

    Auth: ?access_token=TOKEN query parameter (NOT Authorization header).
    Retries: 5 attempts, exponential backoff, max 30s wait.
    """

    name = SourceName.THINGIVERSE
    default_page_size = 20
    max_page_size = 50

    def _token(self) -> str | None:
        return get_config().thingiverse_token

    async def is_available(self) -> bool:
        """Return True if a Thingiverse token is configured."""
        return bool(self._token())

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Thingiverse for models matching *query*.

        GET /search/{query}?access_token=TOKEN&per_page=limit&page=1

        Returns an empty list (rather than raising) if the API returns a
        persistent 5xx after all retries.
        """
        token = self._token()
        if not token:
            raise ValueError(
                "Thingiverse token not configured. "
                "Set STLHUNT_THINGIVERSE_TOKEN or run: stlhunt config set thingiverse_token <TOKEN>"
            )
        if _looks_like_v2_token(token):
            return await self._search_v2(query, limit)
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []

        url = f"{BASE_URL}/search/{query}"
        params = {
            "access_token": token,
            "per_page": self.request_page_size(limit),
            "page": 1,
        }

        try:
            data = await self._get_with_retry(url, params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise ValueError(
                    "Thingiverse API returned 401 Unauthorized. "
                    "Check your token: stlhunt config set thingiverse_token <TOKEN>"
                ) from exc
            # Persistent 5xx after all retries — log and return empty
            logger.warning(
                "Thingiverse search failed after retries (status %d); returning empty results",
                exc.response.status_code,
            )
            return []

        # The API may return a list directly or wrap results in a key
        items: list[dict] = []
        if isinstance(data, list):
            items = data
        elif isinstance(data, dict):
            # Some Thingiverse endpoints wrap results under "hits" or "results"
            for key in ("hits", "results", "things"):
                if key in data and isinstance(data[key], list):
                    items = data[key]
                    break

        results: list[SearchResult] = []
        for item in items:
            tags = [t["name"] for t in item.get("tags", []) if isinstance(t, dict) and "name" in t]
            results.append(
                SearchResult(
                    id=str(item["id"]),
                    source=SourceName.THINGIVERSE,
                    title=item.get("name", ""),
                    description=item.get("description") or None,
                    url=item.get("public_url", f"https://www.thingiverse.com/thing:{item['id']}"),
                    thumbnail_url=item.get("thumbnail") or None,
                    creator=item.get("creator", {}).get("name")
                    if isinstance(item.get("creator"), dict)
                    else None,
                    likes=item.get("like_count", 0),
                    tags=tags,
                )
            )
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model detail (thing + files) by Thingiverse thing ID.

        GET /things/{id}?access_token=TOKEN
        GET /things/{id}/files?access_token=TOKEN
        """
        token = self._token()
        if not token:
            raise ValueError(
                "Thingiverse token not configured. "
                "Set STLHUNT_THINGIVERSE_TOKEN or run: stlhunt config set thingiverse_token <TOKEN>"
            )
        if _looks_like_v2_token(token):
            return await self._get_v2(model_id, token)

        params = {"access_token": token}

        try:
            thing = await self._get_with_retry(f"{BASE_URL}/things/{model_id}", params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise ValueError(
                    "Thingiverse API returned 401 Unauthorized. "
                    "Check your token: stlhunt config set thingiverse_token <TOKEN>"
                ) from exc
            raise

        try:
            files_data = await self._get_with_retry(f"{BASE_URL}/things/{model_id}/files", params)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise ValueError(
                    "Thingiverse API returned 401 Unauthorized. "
                    "Check your token: stlhunt config set thingiverse_token <TOKEN>"
                ) from exc
            # Non-fatal — continue with no files
            logger.warning(
                "Could not fetch files for thing %s (status %d)",
                model_id,
                exc.response.status_code,
            )
            files_data = []

        source_files: list[SourceFile] = []
        if isinstance(files_data, list):
            for f in files_data:
                name = f.get("name", "")
                url = f.get("download_url") or f.get("public_url", "")
                source_files.append(
                    SourceFile(
                        name=name,
                        url=url,
                        size_bytes=f.get("size"),
                        format=_format_from_filename(name),
                    )
                )

        tags = [t["name"] for t in thing.get("tags", []) if isinstance(t, dict) and "name" in t]

        return ModelDetail(
            id=str(thing["id"]),
            source=SourceName.THINGIVERSE,
            title=thing.get("name", ""),
            description=thing.get("description") or None,
            url=thing.get("public_url", f"https://www.thingiverse.com/thing:{thing['id']}"),
            thumbnail_url=thing.get("thumbnail") or None,
            creator=(
                thing.get("creator", {}).get("name")
                if isinstance(thing.get("creator"), dict)
                else None
            ),
            likes=thing.get("like_count", 0),
            tags=tags,
            files=source_files,
        )

    @staticmethod
    def _v2_headers(token: str) -> dict[str, str]:
        """Headers for the Thingiverse website v2 API (JWT session token)."""
        return {
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "Referer": "https://www.thingiverse.com/",
        }

    async def _search_v2(self, query: str, limit: int | None) -> list[SearchResult]:
        """Search the Thingiverse website v2 API with a headless login JWT."""
        token = self._token()
        if not token:
            raise ValueError("Thingiverse token not configured")
        resolved = self.resolve_limit(limit)
        if resolved <= 0:
            return []

        try:
            data = await self._get_with_retry(
                f"{V2_BASE_URL}/search/things",
                params={
                    "term": query,
                    "page": 1,
                    "per_page": resolved,
                    "sort": "relevant",
                },
                headers=self._v2_headers(token),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise ValueError(
                    "Thingiverse session is unauthorized or expired. " + _V2_LOGIN_HINT
                ) from exc
            raise

        hits = data.get("hits", []) if isinstance(data, dict) else []
        if not isinstance(hits, list):
            hits = []
        results: list[SearchResult] = []
        for item in hits:
            if not isinstance(item, dict):
                continue
            creator = item.get("creator")
            results.append(
                SearchResult(
                    id=str(item.get("id", "")),
                    source=SourceName.THINGIVERSE,
                    title=item.get("name", "") or "",
                    description=None,
                    url=item.get("public_url")
                    or f"https://www.thingiverse.com/thing:{item.get('id', '')}",
                    thumbnail_url=item.get("thumbnail") or item.get("preview_image") or None,
                    creator=creator.get("name") if isinstance(creator, dict) else None,
                    likes=item.get("like_count", 0) or 0,
                    downloads=item.get("download_count", 0) or 0,
                    tags=[],
                )
            )
        return results

    async def _get_v2(self, model_id: str, token: str) -> ModelDetail:
        """Fetch full Thingiverse model detail from the website v2 API."""
        try:
            thing = await self._get_with_retry(
                f"{V2_BASE_URL}/things/{model_id}/complete",
                headers=self._v2_headers(token),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                raise ValueError(
                    "Thingiverse session is unauthorized or expired. " + _V2_LOGIN_HINT
                ) from exc
            raise
        if not isinstance(thing, dict):
            raise ValueError(f"Unexpected Thingiverse response for {model_id}")

        zip_data = thing.get("zip_data")
        if not isinstance(zip_data, dict):
            zip_data = {}
        source_files: list[SourceFile] = []
        for item in zip_data.get("files") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "")
            url = str(item.get("url") or "")
            if not name or not url:
                continue
            source_files.append(
                SourceFile(
                    name=name,
                    url=url,
                    size_bytes=item.get("size") if isinstance(item.get("size"), int) else None,
                    format=_format_from_filename(name),
                )
            )
        images: list[str] = []
        for item in zip_data.get("images") or []:
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                url = item["url"]
                if url and url not in images:
                    images.append(url)

        tags = [
            str(t["name"])
            for t in (thing.get("tags") or [])
            if isinstance(t, dict) and t.get("name")
        ]
        creator = thing.get("creator")
        default_image = thing.get("default_image")
        thumbnail = (
            thing.get("thumbnail")
            or (default_image.get("url") if isinstance(default_image, dict) else None)
            or thing.get("preview_image")
        )
        license_value = thing.get("license")
        description = _plain_text_from_html(thing.get("description_html") or thing.get("details"))

        return ModelDetail(
            id=str(thing.get("id", model_id)),
            source=SourceName.THINGIVERSE,
            title=str(thing.get("name") or ""),
            description=description,
            url=str(
                thing.get("public_url")
                or f"https://www.thingiverse.com/thing:{thing.get('id', model_id)}"
            ),
            thumbnail_url=thumbnail if isinstance(thumbnail, str) else None,
            creator=creator.get("name") if isinstance(creator, dict) else None,
            license=license_value if isinstance(license_value, str) and license_value else None,
            likes=thing.get("like_count", 0) or 0,
            downloads=thing.get("download_count", 0) or 0,
            tags=tags,
            files=source_files,
            images=images,
        )

    async def _get_with_retry(
        self,
        url: str,
        params: dict | None = None,
        headers: dict | None = None,
    ) -> list | dict:
        """GET with 5-attempt retry, exponential backoff capped at 30s.

        Uses httpx.AsyncClient directly (no nested retry layer) so the 5-attempt
        Thingiverse-specific retry is the only active retry logic.
        """

        @retry(
            retry=retry_if_exception(_should_retry_thingiverse),
            stop=stop_after_attempt(5),
            wait=wait_exponential(multiplier=2, min=2, max=30),
            reraise=True,
        )
        async def _do_get() -> list | dict:
            client_headers = {"User-Agent": "stlhunt/0.1.0"}
            if headers:
                client_headers.update(headers)
            async with HTTPClient(
                headers=client_headers,
                timeout=30.0,
            ) as client:
                response = await client.get_response(
                    url, params=params, headers=headers, retry_request=False
                )
                return response.json()

        return await _do_get()
