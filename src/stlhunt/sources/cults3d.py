"""Cults3D GraphQL source adapter.

Cults3D exposes a GraphQL API at https://cults3d.com/graphql with HTTP Basic
authentication using ``username:api_key`` encoded as base64.

NOTE: The API does NOT provide 3D file download URLs — only metadata and
images are available. ``ModelDetail.files`` will always be empty, and a note
is appended to the description reminding users to download files manually from
cults3d.com.
"""

from __future__ import annotations

import base64

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

GRAPHQL_URL = "https://cults3d.com/graphql"

_SEARCH_QUERY = """
query SearchCreations($q: String!, $limit: Int!) {
  creationsSearchBatch(query: $q, limit: $limit) {
    results {
      id
      slug
      name
      description
      url
      creator { nick }
      illustrationImageUrl
      tags
      likesCount
      price { cents currency formatted value }
      openPriced
    }
  }
}
"""

_GET_QUERY = """
query GetCreation($slug: String!) {
  creation(slug: $slug) {
    id
    slug
    name
    description
    url
    creator { nick }
    illustrationImageUrl
    illustrations { imageUrl }
    tags
    likesCount
    downloadsCount
    price { cents currency formatted value }
    openPriced
  }
}
"""

_NO_FILES_NOTE = "(files must be downloaded manually from cults3d.com)"


def _tag_names(raw_tags: object) -> list[str]:
    """Normalise Cults3D tags (a list of strings) to a list of names."""
    if not isinstance(raw_tags, list):
        return []
    names: list[str] = []
    for tag in raw_tags:
        if isinstance(tag, dict):
            name = tag.get("name")
        else:
            name = tag
        if name:
            names.append(str(name))
    return names


def _price_metadata(data: dict) -> tuple[float | None, str | None, bool | None, bool]:
    """Parse Cults3D price/openPriced fields.

    Returns ``(price, currency, is_free, open_priced)``. A zero price is
    explicitly free (``is_free=True``); a positive price is paid
    (``is_free=False``); missing or malformed price data stays unknown
    (``None``).
    """
    raw_price = data.get("price")
    price: float | None = None
    currency: str | None = None
    is_free: bool | None = None

    if isinstance(raw_price, dict):
        raw_currency = raw_price.get("currency")
        if isinstance(raw_currency, str) and raw_currency:
            currency = raw_currency

        raw_value = raw_price.get("value")
        raw_cents = raw_price.get("cents")
        if isinstance(raw_value, (int, float)) and not isinstance(raw_value, bool):
            price = float(raw_value)
        elif isinstance(raw_cents, (int, float)) and not isinstance(raw_cents, bool):
            price = float(raw_cents) / 100

        if price is not None:
            is_free = price == 0

    open_priced = data.get("openPriced") is True
    return price, currency, is_free, open_priced


class Cults3DSource(Source):
    """Source adapter for Cults3D via GraphQL API."""

    name = SourceName.CULTS3D
    default_page_size = 48
    max_page_size = 100

    def __init__(self) -> None:
        cfg = get_config()
        self.api_key: str | None = cfg.cults3d_api_key
        self.username: str | None = cfg.cults3d_username

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    def _auth_header(self) -> str:
        """Return HTTP Basic Authorization header value."""
        token = base64.b64encode(f"{self.username}:{self.api_key}".encode()).decode()
        return f"Basic {token}"

    # ------------------------------------------------------------------
    # Source interface
    # ------------------------------------------------------------------

    async def is_available(self) -> bool:
        """Return True when both username and api_key are configured."""
        return self.api_key is not None and self.username is not None

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Cults3D creations matching *query*.

        Returns a list of :class:`~stlhunt.models.SearchResult` instances.
        Raises :class:`ValueError` if credentials are not configured.
        """
        if not await self.is_available():
            raise ValueError(
                "Cults3D credentials not configured. "
                "Set STLHUNT_CULTS3D_USERNAME and STLHUNT_CULTS3D_API_KEY."
            )
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []

        payload = {
            "query": _SEARCH_QUERY,
            "variables": {"q": query, "limit": self.request_page_size(limit)},
        }
        auth_headers = {"Authorization": self._auth_header()}

        async with HTTPClient() as client:
            data = await client.post(GRAPHQL_URL, json=payload, headers=auth_headers)

        batch = (data.get("data") or {}).get("creationsSearchBatch") or {}
        creations: list[dict] = batch.get("results") or []
        results: list[SearchResult] = []
        for c in creations:
            price, currency, is_free, open_priced = _price_metadata(c)
            results.append(
                SearchResult(
                    id=str(c.get("slug") or c.get("id") or ""),
                    source=SourceName.CULTS3D,
                    title=c.get("name") or "",
                    description=c.get("description"),
                    url=c.get("url") or "",
                    thumbnail_url=c.get("illustrationImageUrl"),
                    creator=(c.get("creator") or {}).get("nick"),
                    likes=c.get("likesCount") or 0,
                    tags=_tag_names(c.get("tags")),
                    price=price,
                    currency=currency,
                    is_free=is_free,
                    open_priced=open_priced,
                )
            )
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a Cults3D creation by its slug.

        ``ModelDetail.files`` will always be empty — Cults3D does not expose
        file download URLs through the API.

        Raises :class:`ValueError` if credentials are not configured.
        """
        if not await self.is_available():
            raise ValueError(
                "Cults3D credentials not configured. "
                "Set STLHUNT_CULTS3D_USERNAME and STLHUNT_CULTS3D_API_KEY."
            )

        payload = {
            "query": _GET_QUERY,
            "variables": {"slug": model_id},
        }
        auth_headers = {"Authorization": self._auth_header()}

        async with HTTPClient() as client:
            data = await client.post(GRAPHQL_URL, json=payload, headers=auth_headers)

        c: dict = (data.get("data") or {}).get("creation") or {}

        raw_desc: str | None = c.get("description")
        if raw_desc:
            description = f"{raw_desc}\n\n{_NO_FILES_NOTE}"
        else:
            description = _NO_FILES_NOTE

        images = [
            img["imageUrl"]
            for img in (c.get("illustrations") or [])
            if isinstance(img, dict) and img.get("imageUrl")
        ]

        price, currency, is_free, open_priced = _price_metadata(c)

        return ModelDetail(
            id=str(c.get("slug") or c.get("id") or model_id),
            source=SourceName.CULTS3D,
            title=c.get("name") or "",
            description=description,
            url=c.get("url") or "",
            thumbnail_url=c.get("illustrationImageUrl"),
            creator=(c.get("creator") or {}).get("nick"),
            likes=c.get("likesCount") or 0,
            downloads=c.get("downloadsCount") or 0,
            tags=_tag_names(c.get("tags")),
            price=price,
            currency=currency,
            is_free=is_free,
            open_priced=open_priced,
            files=[],
            images=images,
        )
