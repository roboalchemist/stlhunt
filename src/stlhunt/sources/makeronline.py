"""Makeronline source adapter.

Makeronline (makeronline.com) exposes an unauthenticated JSON search API used
by its Nuxt frontend at ``POST /api/search/model/v2.8`` and a public model
detail endpoint at ``GET /api/mold/detail?id=<mold_id>``.  The website's search
page requests 20 results per page by default and the API hard-caps ``page_size``
at 50.

Search and detail requests are wrapped in try/except so a transient HTTP or
shape error degrades gracefully (search logs a warning and returns an empty
list; detail raises ``ValueError``).  Downloading model files requires a
Makeronline/Anycubic account; ``get`` therefore exposes metadata and image URLs
but leaves ``files`` empty.
"""

from __future__ import annotations

import html
import logging
import re
from datetime import datetime

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://www.makeronline.com"
SEARCH_URL = f"{BASE_URL}/api/search/model/v2.8"
DETAIL_URL = f"{BASE_URL}/api/mold/detail"
MODEL_PAGE = f"{BASE_URL}/model/{{slug}}/{{model_id}}.html"

_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Content-Type": "application/json",
    "Origin": BASE_URL,
    "Referer": f"{BASE_URL}/",
}

_LICENSE_NAMES: dict[int, str] = {
    1: "CC BY",
    2: "CC BY-SA",
    3: "CC BY-NC",
    4: "CC BY-NC-SA",
    5: "CC BY-ND",
    6: "CC BY-NC-ND",
    7: "CC0",
    8: "Standard Digital File License",
}

_NO_FILES_NOTE = "(downloads require a Makeronline account — download via makeronline.com)"


def _slugify(title: str | None) -> str:
    """Create the title slug used in Makeronline model URLs."""
    return re.sub(r"[^A-Za-z0-9]+", "-", (title or "").strip()).strip("-")


def _model_url(model_id: str, title: str | None = None, target_url: str | None = None) -> str:
    """Return the canonical model page URL."""
    if target_url:
        return target_url
    slug = _slugify(title)
    if slug:
        return MODEL_PAGE.format(slug=slug, model_id=model_id)
    return f"{BASE_URL}/model/{model_id}.html"


def _license_name(value: object) -> str | None:
    """Map Makeronline's numeric license id to its display name."""
    if value is None or value == "":
        return None
    try:
        return _LICENSE_NAMES.get(int(value))
    except (TypeError, ValueError):
        text = str(value).strip()
        return text or None


def _strip_html(value: str | None) -> str | None:
    """Convert a small HTML description into readable plain text."""
    if not value:
        return None
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n\n+", "\n\n", text)
    return text.strip() or None


def _normalize_tags(value: object) -> list[str]:
    """Normalize tag values from list[str] or list[dict] shapes."""
    if not isinstance(value, list):
        return []
    tags: list[str] = []
    for item in value:
        if isinstance(item, str):
            tag = item.strip()
        elif isinstance(item, dict):
            tag = str(item.get("name") or item.get("title") or "").strip()
        else:
            tag = ""
        if tag and tag not in tags:
            tags.append(tag)
    return tags


def _parse_datetime(value: object) -> datetime | None:
    """Parse Makeronline timestamps, returning None on unknown formats."""
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        pass
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def _result_to_search_result(item: dict) -> SearchResult:
    """Convert one Makeronline search hit into a SearchResult."""
    model_id = str(item["mold_id"])
    title = item.get("title") or ""
    return SearchResult(
        id=model_id,
        source=SourceName.MAKERONLINE,
        title=title,
        description=None,
        url=_model_url(model_id, title=title, target_url=item.get("target_url")),
        thumbnail_url=item.get("mold_image") or None,
        creator=(
            item.get("user_name")
            or item.get("user_display_name")
            or item.get("show_user_name")
            or None
        ),
        license=_license_name(item.get("license")),
        likes=item.get("like_num") or 0,
        downloads=item.get("download_num") or 0,
        created_at=_parse_datetime(item.get("created_time")),
        tags=_normalize_tags(item.get("tags")),
    )


class MakeronlineSource(Source):
    """Source adapter for makeronline.com."""

    name = SourceName.MAKERONLINE
    default_page_size = 20
    max_page_size = 50

    async def is_available(self) -> bool:
        """Always available — Makeronline search requires no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Makeronline for models matching *query*.

        Returns an empty list on HTTP or response-shape errors so multi-source
        searches keep working.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []

        page_size = self.request_page_size(limit)
        payload = {
            "keyword": query,
            "page": 1,
            "page_size": page_size,
            "print_type": 0,
        }
        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=True,
                source=SourceName.MAKERONLINE.value,
            ) as client:
                data = await client.post(SEARCH_URL, json=payload)
        except httpx.HTTPError as exc:
            logger.warning("Makeronline search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Makeronline search failed (unexpected error): %s", exc)
            return []

        if not isinstance(data, dict) or data.get("code") != 0:
            message = data.get("message") if isinstance(data, dict) else type(data).__name__
            logger.warning("Makeronline search returned an error: %s", message)
            return []

        body = data.get("data")
        raw_hits = body.get("data") if isinstance(body, dict) else None
        if not isinstance(raw_hits, list) or not raw_hits:
            return []

        results: list[SearchResult] = []
        for hit in raw_hits:
            if not isinstance(hit, dict):
                continue
            try:
                results.append(_result_to_search_result(hit))
            except Exception as exc:
                logger.warning(
                    "Makeronline search: failed to parse hit %s: %s",
                    hit.get("mold_id"),
                    exc,
                )
            if len(results) >= min(limit, page_size):
                break
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch model details from Makeronline.

        Raises:
            ValueError: If the model is missing, deleted, or the response is
                malformed or an HTTP error occurs.
        """
        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=True,
                source=SourceName.MAKERONLINE.value,
            ) as client:
                data = await client.get(DETAIL_URL, params={"id": model_id})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"Makeronline model {model_id!r} not found") from exc
            raise ValueError(f"Makeronline get({model_id!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Makeronline get({model_id!r}) failed: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Makeronline get({model_id!r}): unexpected response shape")
        if data.get("code") != 0:
            message = data.get("message") or "not found"
            raise ValueError(f"Makeronline model {model_id!r} unavailable: {message}")

        detail = data.get("data")
        if not isinstance(detail, dict) or detail.get("id") in (None, ""):
            raise ValueError(f"Makeronline get({model_id!r}): missing model data")

        resolved_id = str(detail["id"])
        title = detail.get("title") or ""

        images: list[str] = []
        main_image: str | None = None
        for image in detail.get("images") or []:
            if isinstance(image, dict):
                url = image.get("url") or image.get("thumbnail_url")
                if image.get("is_main") and url:
                    main_image = url
            elif isinstance(image, str):
                url = image
            else:
                url = None
            if url and url not in images:
                images.append(url)
        if main_image is None and images:
            main_image = images[0]

        categories = [
            str(cat.get("name"))
            for cat in detail.get("categories") or []
            if isinstance(cat, dict) and cat.get("name")
        ]
        if not categories and detail.get("category_nav"):
            categories = [
                part.strip() for part in str(detail["category_nav"]).split("/") if part.strip()
            ]

        raw_desc = _strip_html(detail.get("desc"))
        description = f"{raw_desc}\n\n{_NO_FILES_NOTE}" if raw_desc else _NO_FILES_NOTE

        creator = (
            detail.get("user_name")
            or detail.get("user_display_name")
            or detail.get("show_user_name")
            or None
        )

        metadata: dict = {
            "print_type": detail.get("print_type"),
            "print_types": detail.get("print_types") or [],
            "view_num": detail.get("view_num") or 0,
            "collect_num": detail.get("collect_num") or 0,
            "license_id": detail.get("license"),
            "print_profiles": len(detail.get("print_profiles") or []),
            "requires_account_for_downloads": True,
        }

        return ModelDetail(
            id=resolved_id,
            source=SourceName.MAKERONLINE,
            title=title,
            description=description,
            url=_model_url(resolved_id, title=title),
            thumbnail_url=main_image,
            creator=creator,
            license=_license_name(detail.get("license")),
            likes=detail.get("like_num") or 0,
            downloads=detail.get("download_num") or 0,
            created_at=_parse_datetime(detail.get("created_time") or detail.get("publish_time")),
            tags=_normalize_tags(detail.get("tags")),
            files=[],
            images=images,
            categories=categories,
            softwares=[],
            comments=[],
            related_models=[],
            metadata=metadata,
        )
