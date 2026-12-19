"""Fab.com source adapter — public listing search/detail JSON endpoints.

Fab is Epic Games' marketplace for 3D models and game assets.  Its
web app talks to an unauthenticated internal JSON API:

    GET https://www.fab.com/i/listings/search?q=<query>&sort_by=-relevance
    GET https://www.fab.com/i/listings/<uid>

Search is cursor-paginated and returns a fixed 24 listings per page (the
website has no page-size control).  Detail responses do not expose direct
download URLs; downloading a listing requires a Fab account/entitlement, so
``get()`` leaves ``files`` empty and records the available asset formats in
``metadata``.
"""

from __future__ import annotations

import logging
import math
import re
from datetime import datetime
from urllib.parse import urljoin

import httpx

from stlhunt.http_client import HTTPClient
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

SEARCH_URL = "https://www.fab.com/i/listings/search"
LISTING_URL = "https://www.fab.com/i/listings/{uid}"
MODEL_BASE = "https://www.fab.com/listings"

#: Fixed number of listings returned by Fab's search endpoint per request.
NATURAL_PAGE_SIZE = 24

_HEADERS = {
    "Accept": "application/json",
    "Referer": "https://www.fab.com/",
}

_NO_FILES_NOTE = "files require a Fab account/entitlement — download via fab.com"


def _strip_html(value: str | None) -> str | None:
    """Convert Fab's HTML listing description into plain text."""
    if not value:
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"\s+([.,!?;:])", r"\1", text).strip()
    return text or None


def _parse_datetime(value: str | None) -> datetime | None:
    """Parse an ISO 8601 timestamp from the Fab API, returning None on failure."""
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def _named_list(items: object) -> list[str]:
    """Extract unique names from a list of Fab tag objects (or plain strings)."""
    if not isinstance(items, list):
        return []
    names: list[str] = []
    for item in items:
        if isinstance(item, dict):
            name = item.get("name")
        elif isinstance(item, str):
            name = item
        else:
            name = None
        if name:
            text = str(name)
            if text not in names:
                names.append(text)
    return names


def _best_thumbnail(thumbnails: object) -> str | None:
    """Return the URL of the largest image across Fab thumbnail/media entries.

    Fab returns ``thumbnails`` as a list of media groups; each group carries an
    ``images`` array with multiple sizes plus a ``mediaUrl`` fallback.
    """
    entries: list[dict] = []
    if isinstance(thumbnails, dict):
        entries = [thumbnails]
    elif isinstance(thumbnails, list):
        entries = [entry for entry in thumbnails if isinstance(entry, dict)]

    best_url: str | None = None
    best_area = -1
    fallback: str | None = None

    for entry in entries:
        if fallback is None and entry.get("mediaUrl"):
            fallback = str(entry["mediaUrl"])
        images = entry.get("images") or []
        if isinstance(images, dict):
            images = [images]
        if not isinstance(images, list):
            continue
        for image in images:
            if not isinstance(image, dict):
                continue
            url = image.get("url") or image.get("mediaUrl")
            if not url:
                continue
            area = int(image.get("width") or 0) * int(image.get("height") or 0)
            if area > best_area:
                best_area = area
                best_url = str(url)

    return best_url or fallback


def _gallery_images(medias: object) -> list[str]:
    """Extract one (largest) preview image URL per media entry, deduplicated."""
    if not isinstance(medias, list):
        return []
    urls: list[str] = []
    for media in medias:
        if not isinstance(media, dict):
            continue
        url = _best_thumbnail(media)
        if url and url not in urls:
            urls.append(url)
    return urls


def _creator_of(item: dict) -> str | None:
    user = item.get("user")
    if not isinstance(user, dict):
        return None
    for key in ("sellerName", "name", "displayName", "username"):
        value = user.get(key)
        if value:
            return str(value)
    return None


def _license_label(item: dict) -> str | None:
    """Build a human-readable license label from Fab's ``licenses`` array."""
    licenses = item.get("licenses")
    if isinstance(licenses, list):
        names: list[str] = []
        for lic in licenses:
            if not isinstance(lic, dict):
                continue
            name = lic.get("name") or lic.get("type")
            if name and str(name) not in names:
                names.append(str(name))
        if names:
            return ", ".join(names)
    if item.get("isFree") is True:
        return "Free"
    return None


def _likes_of(item: dict) -> int:
    """Fab exposes review counts rather than likes; use ratings.total."""
    ratings = item.get("ratings")
    if not isinstance(ratings, dict):
        return 0
    try:
        return int(ratings.get("total") or 0)
    except (TypeError, ValueError):
        return 0


def _listing_url(uid: str) -> str:
    return f"{MODEL_BASE}/{uid}"


def _normalize_model_id(model_id: str) -> str:
    """Accept a raw uid, ``fab:<uid>`` ref, or fab.com listing URL."""
    value = model_id.strip()
    if value.startswith("fab:"):
        value = value[len("fab:") :]
    if "fab.com/" in value:
        tail = value.split("fab.com/", 1)[1].split("?", 1)[0].strip("/")
        if tail.startswith("listings/"):
            tail = tail[len("listings/") :]
        value = tail.split("/", 1)[0]
    return value


def _asset_formats(item: dict) -> list[dict]:
    """Normalize Fab's assetFormats entries for metadata."""
    formats: list[dict] = []
    for fmt in item.get("assetFormats") or []:
        if not isinstance(fmt, dict):
            continue
        fmt_type = fmt.get("assetFormatType") or {}
        if not isinstance(fmt_type, dict):
            fmt_type = {}
        formats.append(
            {
                "code": fmt_type.get("code"),
                "name": fmt_type.get("name"),
                "group": fmt_type.get("groupName"),
                "extensions": list(fmt_type.get("extensions") or []),
            }
        )
    return formats


def _search_result_from_item(item: dict) -> SearchResult:
    uid = str(item["uid"])
    return SearchResult(
        id=uid,
        source=SourceName.FAB,
        title=item.get("title") or "",
        description=None,
        url=_listing_url(uid),
        thumbnail_url=_best_thumbnail(item.get("thumbnails")),
        creator=_creator_of(item),
        license=_license_label(item),
        likes=_likes_of(item),
        downloads=0,
        created_at=_parse_datetime(item.get("publishedAt")),
        tags=_named_list(item.get("tags")),
    )


class FabSource(Source):
    """Source adapter for Fab.com's public listing search/detail API.

    No authentication is required for search or detail lookups.
    """

    name = SourceName.FAB
    default_page_size = NATURAL_PAGE_SIZE
    max_page_size = NATURAL_PAGE_SIZE

    async def is_available(self) -> bool:
        """Always available — the public listing API needs no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Fab for listings matching *query*, following cursors as needed.

        Fab returns 24 listings per page.  Explicit limits larger than 24 are
        fulfilled by following the ``next`` cursor URL.  Returns an empty list
        on HTTP or parse errors so other sources continue to work.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []

        per_page = self.request_page_size(limit)
        max_pages = max(1, math.ceil(limit / per_page))
        results: list[SearchResult] = []

        url: str | None = SEARCH_URL
        params: dict | None = {"q": query, "sort_by": "-relevance"}
        seen_urls: set[str] = set()
        page = 0

        async with HTTPClient(headers=_HEADERS) as client:
            while url and len(results) < limit and page < max_pages:
                if url in seen_urls:
                    break
                seen_urls.add(url)
                page += 1
                try:
                    data = await client.get(url, params=params)
                except httpx.HTTPError as exc:
                    logger.warning("Fab search failed (HTTP error): %s", exc)
                    break
                except Exception as exc:
                    logger.warning("Fab search failed (unexpected error): %s", exc)
                    break

                if not isinstance(data, dict):
                    logger.warning(
                        "Fab search: unexpected response shape (%s)", type(data).__name__
                    )
                    break

                items = data.get("results")
                if not isinstance(items, list):
                    logger.warning("Fab search: response is missing a results list")
                    break
                if not items:
                    break

                for item in items:
                    if len(results) >= limit:
                        break
                    if not isinstance(item, dict):
                        continue
                    try:
                        results.append(_search_result_from_item(item))
                    except Exception as exc:
                        logger.warning("Fab search: failed to parse listing: %s", exc)

                next_url = data.get("next")
                if not isinstance(next_url, str) or not next_url:
                    break
                url = urljoin(SEARCH_URL, next_url)
                params = None

        return results[:limit]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full listing details by Fab listing uid (or URL/ref).

        Raises ValueError if the listing is not found or the response is
        malformed.  ``files`` is always empty because Fab download URLs require
        an authenticated entitlement.
        """
        uid = _normalize_model_id(model_id)
        if not uid:
            raise ValueError(f"Fab get({model_id!r}): empty model id")

        url = LISTING_URL.format(uid=uid)
        try:
            async with HTTPClient(headers=_HEADERS) as client:
                data = await client.get(url)
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"Fab listing {uid!r} not found") from exc
            raise ValueError(f"Fab get({uid!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Fab get({uid!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Fab get({uid!r}) failed (unexpected): {exc}") from exc

        if not isinstance(data, dict) or not data:
            raise ValueError(f"Fab get({uid!r}): unexpected response shape")

        item_uid = str(data.get("uid") or uid)
        thumbnails = data.get("thumbnails")
        medias = data.get("medias")
        images = _gallery_images(medias)
        thumbnail = _best_thumbnail(thumbnails)
        if not thumbnail and images:
            thumbnail = images[0]
        if not images and thumbnail:
            images = [thumbnail]

        raw_description = data.get("description")
        description = _strip_html(raw_description)
        if description:
            description = f"{description}\n\n({_NO_FILES_NOTE})"
        else:
            description = _NO_FILES_NOTE

        category = data.get("category")
        categories: list[str] = []
        if isinstance(category, dict) and category.get("name"):
            categories.append(str(category["name"]))

        starting_price = data.get("startingPrice")
        price: float | None = None
        is_free = data.get("isFree")
        if isinstance(starting_price, dict):
            try:
                price = float(starting_price.get("price"))
            except (TypeError, ValueError):
                price = None
            if is_free is None and price == 0:
                is_free = True
        ratings = data.get("ratings") if isinstance(data.get("ratings"), dict) else {}
        published_at = data.get("publishedAt") or data.get("firstPublishedAt")

        metadata = {
            "listing_type": data.get("listingType"),
            "product_type": data.get("productType"),
            "is_free": is_free,
            "price": price,
            "average_rating": (
                data.get("averageRating")
                if data.get("averageRating") is not None
                else ratings.get("averageRating")
            ),
            "review_count": ratings.get("total", _likes_of(data)),
            "asset_formats": _asset_formats(data),
            "licenses": _named_list(data.get("licenses")),
            "published_at": published_at,
            "download_requires_account": True,
        }

        return ModelDetail(
            id=item_uid,
            source=SourceName.FAB,
            title=data.get("title") or "",
            description=description,
            url=_listing_url(item_uid),
            thumbnail_url=thumbnail,
            creator=_creator_of(data),
            license=_license_label(data),
            likes=_likes_of(data),
            downloads=0,
            created_at=_parse_datetime(published_at),
            tags=_named_list(data.get("tags")),
            files=[],
            images=images,
            categories=categories,
            metadata=metadata,
        )
