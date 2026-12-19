"""Makerworld (Bambu Lab) source adapter.

Search is attempted via makerworld.com — this endpoint may be blocked by
Cloudflare on server-side requests, in which case it returns empty results
rather than raising.  Model detail lookups use api.bambulab.com which is NOT
Cloudflare-protected and works without authentication.

Optionally, a session-cookie header string from a logged-in makerworld.com
browser session (``makerworld_session_cookie`` config key, e.g.
``"name1=value1; name2=value2"``) is sent with search requests, which
unlocks keyword search behind Cloudflare and account-scoped results.
Use ``stlhunt auth import-state makerworld <storage_state.json>`` to set it
from a saved Playwright/camoufox session.

Files are not available via the API — users must download through the Bambu
Lab website or Bambu Studio.
"""

from __future__ import annotations

import logging
import random
import string
from datetime import datetime

import httpx

from stlhunt.http_client import HTTPClient, make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

SEARCH_URL = "https://makerworld.com/api/v1/search-service/select/design2"
DESIGN_URL = "https://api.bambulab.com/v1/design-service/design/{design_id}"
MODEL_PAGE = "https://makerworld.com/en/models/{design_id}"

# Headers to reduce the chance of Cloudflare blocking search requests.
_SEARCH_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Referer": "https://makerworld.com/",
    "Accept": "application/json, */*",
}

_NO_FILES_NOTE = "(files require a Bambu Lab account — download via makerworld.com or Bambu Studio)"


def _gen_session_id() -> str:
    """Random 32-char alphanumeric searchSessionId (matches the site's own search calls)."""
    return "".join(random.choices(string.ascii_letters + string.digits, k=32))


def _cookie_header() -> dict[str, str]:
    """Return Cookie headers when a makerworld session cookie is configured."""
    from stlhunt.config import get_config

    cookie = get_config().makerworld_session_cookie
    if cookie:
        return {"Cookie": cookie}
    return {}


def _model_url(design_id: int | str) -> str:
    """Return the canonical Makerworld model page URL."""
    return MODEL_PAGE.format(design_id=design_id)


def _parse_timestamp(value: object) -> datetime | None:
    """Parse an ISO-8601 timestamp, returning None for missing/invalid values."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


def _name_list(value: object) -> list[str]:
    """Normalize a list of strings or {name: ...} objects to a list of names."""
    if not isinstance(value, list):
        return []
    names: list[str] = []
    for item in value:
        if isinstance(item, str) and item:
            names.append(item)
        elif isinstance(item, dict):
            name = item.get("name")
            if isinstance(name, str) and name:
                names.append(name)
    return names


class MakerworldSource(Source):
    """Source adapter for Makerworld (makerworld.com / api.bambulab.com)."""

    name = SourceName.MAKERWORLD
    default_page_size = 20
    max_page_size = 100

    async def is_available(self) -> bool:
        """Always available — no auth required.

        Note: search may silently return empty results if Cloudflare blocks
        the makerworld.com endpoint from the current network/IP.
        """
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Makerworld for models matching *query*.

        Uses the makerworld.com search API.  On any HTTP error or Cloudflare
        block (empty hits list), logs a warning and returns an empty list so
        that callers continue to function.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {
            "orderBy": "score",
            "searchSessionId": _gen_session_id(),
            "designType": 0,
            "isFromSearchList": "false",
            "keyword": query,
            "limit": self.request_page_size(limit),
            "offset": 0,
        }
        try:
            headers = {**_SEARCH_HEADERS, **_cookie_header()}
            async with make_http_client(
                headers=headers, use_proxy=True, source=SourceName.MAKERWORLD.value
            ) as client:
                data = await client.get(SEARCH_URL, params=params)
        except httpx.HTTPError as exc:
            logger.warning("Makerworld search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Makerworld search failed (unexpected error): %s", exc)
            return []

        hits: list[dict] = []
        try:
            hits = data.get("hits", []) or []
        except (AttributeError, TypeError) as exc:
            logger.warning("Makerworld search: unexpected response shape: %s", exc)
            return []

        if not hits:
            logger.warning(
                "Makerworld search returned no hits for %r — keyword search may require auth", query
            )
            return []

        # The API's own keyword search is authoritative; do not post-filter by
        # title substring (it drops relevant hits whose titles don't literally
        # contain the query and makes page sizes / explicit limits under-deliver).
        hits = hits[:limit]

        results: list[SearchResult] = []
        for hit in hits:
            try:
                design_id = str(hit["id"])
                creator_node = hit.get("designCreator") or {}
                results.append(
                    SearchResult(
                        id=design_id,
                        source=SourceName.MAKERWORLD,
                        title=hit.get("title") or "",
                        description=hit.get("description"),
                        url=_model_url(design_id),
                        thumbnail_url=hit.get("cover") or hit.get("coverUrl") or None,
                        creator=(
                            creator_node.get("name") if isinstance(creator_node, dict) else None
                        ),
                        license=hit.get("license") or None,
                        likes=hit.get("likeCount") or 0,
                        downloads=hit.get("downloadCount") or 0,
                        created_at=_parse_timestamp(hit.get("createTime")),
                        tags=_name_list(hit.get("tags")),
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Makerworld search: failed to parse hit %s: %s",
                    hit.get("id"),
                    exc,
                )

        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details from api.bambulab.com (no Cloudflare).

        Args:
            model_id: Numeric Makerworld design ID as a string.

        Returns:
            A :class:`~stlhunt.models.ModelDetail` instance.

        Raises:
            ValueError: If the design is not found or the response is malformed.
        """
        url = DESIGN_URL.format(design_id=model_id)
        try:
            async with HTTPClient() as client:
                data = await client.get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"Makerworld design {model_id!r} not found") from exc
            raise ValueError(f"Makerworld get({model_id!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Makerworld get({model_id!r}) failed: {exc}") from exc

        if not data or not isinstance(data, dict):
            raise ValueError(f"Makerworld get({model_id!r}): unexpected response shape")

        try:
            design_id = str(data["id"])
        except (KeyError, TypeError) as exc:
            raise ValueError(
                f"Makerworld get({model_id!r}): missing 'id' in response: {exc}"
            ) from exc

        creator_node = data.get("designCreator") or {}
        creator = creator_node.get("name") if isinstance(creator_node, dict) else None

        # The live design API uses coverUrl and summary/summaryTranslated;
        # keep legacy cover/description fallbacks for older payloads.
        cover = data.get("coverUrl") or data.get("cover") or None
        images = [cover] if cover else []

        raw_desc: str | None = (
            data.get("summaryTranslated") or data.get("summary") or data.get("description")
        )
        if raw_desc:
            description = f"{raw_desc}\n\n{_NO_FILES_NOTE}"
        else:
            description = _NO_FILES_NOTE

        return ModelDetail(
            id=design_id,
            source=SourceName.MAKERWORLD,
            title=data.get("title") or "",
            description=description,
            url=_model_url(design_id),
            thumbnail_url=cover,
            creator=creator,
            license=data.get("license") or None,
            likes=data.get("likeCount") or 0,
            downloads=data.get("downloadCount") or 0,
            created_at=_parse_timestamp(data.get("createTime")),
            tags=_name_list(data.get("tags")),
            files=[],
            images=images,
            categories=_name_list(data.get("categories")),
        )
