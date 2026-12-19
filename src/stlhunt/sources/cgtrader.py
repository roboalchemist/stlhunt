"""CGTrader source — official REST API v1, OAuth2/API token.

Requires a CGTrader API token (set STLHUNT_CGTRADER_API_TOKEN or run:
  stlhunt config set cgtrader_api_token YOUR_TOKEN
).

Only free printable models are returned (product_type=printable, max_price=0).
"""

from __future__ import annotations

import logging
import re

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://api.cgtrader.com/v1"

_FILE_EXT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_AUTH_ERROR_MSG = (
    "STLHUNT_CGTRADER_API_TOKEN not set or invalid. Get a token at cgtrader.com/developers"
)


def _format_from_ext(ext: str) -> FileFormat:
    """Return FileFormat for a raw extension string (no leading dot)."""
    return _FILE_EXT_MAP.get(ext.lower(), FileFormat.OTHER)


def _format_from_filename(name: str) -> FileFormat:
    """Infer FileFormat from a filename or extension string."""
    if "." in name:
        ext = name.rsplit(".", 1)[-1].lower()
    else:
        ext = name.lower()
    return _FILE_EXT_MAP.get(ext, FileFormat.OTHER)


def _slugify(title: str) -> str:
    """Convert a model title to a URL-safe slug."""
    slug = title.lower()
    slug = re.sub(r"[^a-z0-9]+", "-", slug)
    slug = slug.strip("-")
    return slug or "model"


class CGTraderSource(Source):
    """Source adapter for the CGTrader REST API v1.

    Auth: ``Authorization: Bearer {token}`` header.
    Only free, printable models are returned.
    """

    name = SourceName.CGTRADER
    default_page_size = 120
    max_page_size = 120

    def __init__(self) -> None:
        cfg = get_config()
        self.api_token: str | None = cfg.cgtrader_api_token

    async def is_available(self) -> bool:
        """Return True only when a CGTrader API token is configured."""
        return self.api_token is not None

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search CGTrader for free, printable models matching *query*.

        Calls GET /v1/models?keywords=<query>&product_type=printable&max_price=0

        Raises ValueError on missing or invalid token (401).
        Returns an empty list on other HTTP errors.
        """
        if not self.api_token:
            raise ValueError(_AUTH_ERROR_MSG)
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []

        params = {
            "keywords": query,
            "product_type": "printable",
            "max_price": 0,
            "per_page": self.request_page_size(limit),
            "page": 1,
            "sort": "best_match",
            "extensions": "stl,obj,3mf",
        }
        headers = {"Authorization": f"Bearer {self.api_token}"}

        try:
            async with HTTPClient(headers=headers) as client:
                data = await client.get(f"{BASE_URL}/models", params=params)
        except Exception as exc:
            # Detect 401 inside HTTPStatusError wrapped by HTTPClient
            import httpx

            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
                raise ValueError(_AUTH_ERROR_MSG) from exc
            logger.warning("CGTrader search failed: %s; returning empty results", exc)
            return []

        results: list[SearchResult] = []
        for item in data.get("models", []):
            thumbnail = None
            thumbnails = item.get("thumbnails") or []
            if thumbnails:
                thumbnail = thumbnails[0] if isinstance(thumbnails[0], str) else None

            # Build file format list from availableFileExtensions
            extensions: list[str] = item.get("availableFileExtensions") or []

            results.append(
                SearchResult(
                    id=str(item["id"]),
                    source=SourceName.CGTRADER,
                    title=item.get("title", ""),
                    description=None,
                    url=item.get("url") or _build_url(item),
                    thumbnail_url=thumbnail,
                    creator=item.get("author_name") or None,
                    license=item.get("license") or None,
                    likes=0,
                    downloads=0,
                    tags=extensions,  # extensions double as searchable tags
                )
            )
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model detail (metadata + files) by CGTrader model ID.

        Calls GET /v1/models/{id} then GET /v1/models/{id}/files.

        Raises ValueError on missing or invalid token (401).
        """
        if not self.api_token:
            raise ValueError(_AUTH_ERROR_MSG)

        headers = {"Authorization": f"Bearer {self.api_token}"}
        model_url = f"{BASE_URL}/models/{model_id}"
        files_url = f"{BASE_URL}/models/{model_id}/files"

        import httpx

        try:
            async with HTTPClient(headers=headers) as client:
                item = await client.get(model_url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 401:
                raise ValueError(_AUTH_ERROR_MSG) from exc
            raise

        # Fetch file list
        try:
            async with HTTPClient(headers=headers) as client:
                files_data = await client.get(files_url)
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
                raise ValueError(_AUTH_ERROR_MSG) from exc
            logger.warning("Could not fetch files for CGTrader model %s: %s", model_id, exc)
            files_data = {}

        source_files: list[SourceFile] = []
        for f in files_data.get("files", []):
            name = f.get("name", "")
            url = f.get("download_url", "")
            if not url:
                # Construct download URL path from model/file IDs
                url = f"{BASE_URL}/models/{model_id}/files/{f['id']}?access_token={self.api_token}"
            source_files.append(
                SourceFile(
                    name=name,
                    url=url,
                    size_bytes=f.get("size_bytes"),
                    format=_format_from_filename(name),
                )
            )

        thumbnail = None
        thumbnails = item.get("thumbnails") or []
        if thumbnails:
            thumbnail = thumbnails[0] if isinstance(thumbnails[0], str) else None

        extensions: list[str] = item.get("availableFileExtensions") or []

        return ModelDetail(
            id=str(item["id"]),
            source=SourceName.CGTRADER,
            title=item.get("title", ""),
            description=item.get("description") or None,
            url=item.get("url") or _build_url(item),
            thumbnail_url=thumbnail,
            creator=item.get("author_name") or None,
            license=item.get("license") or None,
            likes=0,
            downloads=0,
            tags=extensions,
            files=source_files,
            images=list(thumbnails) if thumbnails and isinstance(thumbnails[0], str) else [],
        )


def _build_url(item: dict) -> str:
    """Construct a CGTrader model URL from the item dict."""
    model_id = item.get("id", "")
    title = item.get("title", "model")
    slug = _slugify(title)
    return f"https://www.cgtrader.com/free-3d-print-models/{slug}-{model_id}"
