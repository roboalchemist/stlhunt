"""Creality Cloud source adapter.

Creality Cloud (crealitycloud.com) is a Nuxt single-page app backed by a
public JSON API on ``admin.crealitycloud.com``.  The website search page uses
``POST /api/cxy/smart_search/v1/model`` with a natural page size of 20
(infinite scroll) and model pages call
``POST /api/cxy/v3/model/modelGroupDetail``.  Both endpoints are accessible
without credentials, although they require the site's ``__CXY_*`` client
headers (the app version/client id values below).

Model downloads are gated behind a logged-in Creality Cloud account: the
download endpoints return ``{"code": 4, "msg": "Invalid Token"}`` for
anonymous requests and the raw model files are stored encrypted (``.cxbin``).
``get()`` therefore returns details and metadata without downloadable file
URLs, and notes this in the description.
"""

from __future__ import annotations

import html
import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

API_BASE = "https://admin.crealitycloud.com"
SEARCH_URL = f"{API_BASE}/api/cxy/smart_search/v1/model"
DETAIL_URL = f"{API_BASE}/api/cxy/v3/model/modelGroupDetail"
MODEL_BASE = "https://www.crealitycloud.com/model-detail"

DEFAULT_SITE_CODE = "US"
NO_FILES_NOTE = (
    "(downloads require a Creality Cloud account — open the model page on crealitycloud.com)"
)


def _request_headers() -> dict[str, str]:
    """Return the site's public client headers expected by the cxy API."""
    return {
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://www.crealitycloud.com",
        "Referer": "https://www.crealitycloud.com/",
        "language": "en",
        "__CXY_OS_VER_": "not set",
        "__CXY_PLATFORM_": "2",
        "__CXY_BRAND_": "creality",
        "__CXY_APP_CH_": "nuxt_proxy_pc",
        "__CXY_DUID_": "not set",
        "__CXY_APP_ID_": "cxy-gen2",
        "__CXY_APP_VER_": "7.3.28",
        "__CXY_OS_LANG_": "0",
        "__CXY_TOKEN_": "",
        "__CXY_UID_": "",
        "__CXY_TIMEZONE_": "-28800",
        "__CXY_REQUESTID_": uuid.uuid4().hex,
    }


def _as_int(value: Any) -> int:
    """Convert an API numeric field to int, defaulting to 0."""
    if isinstance(value, bool):
        return int(value)
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _created_at(value: Any) -> datetime | None:
    """Parse a Unix seconds timestamp into an aware UTC datetime."""
    if value in (None, "", 0):
        return None
    try:
        return datetime.fromtimestamp(float(value), tz=UTC)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _clean_url(url: Any) -> str | None:
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.startswith("//"):
        cleaned = f"https:{cleaned}"
    return cleaned


def _cover_url(cover: Any) -> str | None:
    """Pick a usable image URL from a Creality cover object."""
    if not isinstance(cover, dict):
        return None
    return _clean_url(cover.get("url")) or _clean_url(cover.get("originUrl"))


def _thumbnail_from_covers(covers: Any) -> str | None:
    if not isinstance(covers, list):
        return None
    for cover in covers:
        url = _cover_url(cover)
        if url:
            return url
    return None


def _image_urls(covers: Any) -> list[str]:
    if not isinstance(covers, list):
        return []
    urls: list[str] = []
    for cover in covers:
        url = _cover_url(cover)
        if url and url not in urls:
            urls.append(url)
    return urls


def _parse_tags(raw_tags: Any) -> list[str]:
    if not isinstance(raw_tags, list):
        return []
    tags: list[str] = []
    for tag in raw_tags:
        if isinstance(tag, str):
            name = tag
        elif isinstance(tag, dict):
            name = tag.get("name") or tag.get("alias") or ""
        else:
            continue
        name = str(name).strip()
        if name and name not in tags:
            tags.append(name)
    return tags


def _clean_description(raw: Any) -> str | None:
    """Strip HTML from Creality's editor HTML description, keeping line breaks."""
    if not isinstance(raw, str):
        return None
    text = re.sub(r"(?i)<br\s*/?>", "\n", raw)
    text = re.sub(r"(?i)</p\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned or None


def _model_url(model_id: str, alias: str | None = None) -> str:
    """Build the canonical Creality Cloud model page URL."""
    identifier = alias if alias else model_id
    return f"{MODEL_BASE}/{quote(str(identifier), safe='')}"


def _creator_name(item: dict[str, Any]) -> str | None:
    user = item.get("userInfo")
    if isinstance(user, dict):
        name = user.get("nickName") or user.get("userAlias")
        if name:
            return str(name)
    return None


class CrealityCloudSource(Source):
    """Source adapter for Creality Cloud (crealitycloud.com)."""

    name = SourceName.CREALITYCLOUD
    default_page_size = 20
    max_page_size = 1000

    async def is_available(self) -> bool:
        """Creality Cloud's public search/detail API needs no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search Creality Cloud for models matching *query*.

        Returns an empty list on HTTP, API, or response-shape errors so a
        single failing source cannot abort a multi-source search.
        """
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        page_size = self.request_page_size(limit)
        payload: dict[str, Any] = {
            "page": 1,
            "pageSize": page_size,
            "keyword": query,
            "sortType": 1,
            "printers": [],
            "promoType": 0,
            "isVip": 0,
            "trendType": 1,
            "multiMark": 0,
            "isPay": 0,
            "mallAdVersion": 2,
            "siteCode": DEFAULT_SITE_CODE,
        }
        try:
            async with make_http_client(
                headers=_request_headers(),
                use_proxy=True,
                source=SourceName.CREALITYCLOUD.value,
            ) as client:
                data = await client.post(SEARCH_URL, json=payload)
        except httpx.HTTPError as exc:
            logger.warning("Creality Cloud search failed (HTTP error): %s", exc)
            return []
        except Exception as exc:
            logger.warning("Creality Cloud search failed (unexpected error): %s", exc)
            return []

        if not isinstance(data, dict):
            logger.warning("Creality Cloud search: unexpected response type")
            return []
        if data.get("code") not in (0, "0"):
            logger.warning(
                "Creality Cloud search returned API error code=%s msg=%s",
                data.get("code"),
                data.get("msg"),
            )
            return []
        result = data.get("result")
        if not isinstance(result, dict):
            logger.warning("Creality Cloud search: missing result object")
            return []
        items = result.get("list")
        if not isinstance(items, list):
            logger.warning("Creality Cloud search: missing result.list")
            return []

        results: list[SearchResult] = []
        for item in items:
            if len(results) >= limit:
                break
            if not isinstance(item, dict):
                continue
            # Mall ads are occasionally merged into the search list.
            if item.get("isProductAd") or item.get("isActivityAd") or item.get("isAdv"):
                continue
            if item.get("isAd"):
                continue
            try:
                raw_id = item.get("id")
                if not raw_id:
                    continue
                model_id = str(raw_id)
                alias_raw = item.get("urlAlias") or item.get("alias")
                alias = str(alias_raw) if alias_raw else None
                cover = _thumbnail_from_covers(item.get("covers"))
                if cover is None:
                    cover = _thumbnail_from_covers(item.get("editCovers"))
                description = _clean_description(
                    item.get("groupDesc") or item.get("originalGroupDesc")
                )
                results.append(
                    SearchResult(
                        id=model_id,
                        source=SourceName.CREALITYCLOUD,
                        title=item.get("groupName") or item.get("title") or "",
                        description=description,
                        url=_model_url(model_id, alias),
                        thumbnail_url=cover,
                        creator=_creator_name(item),
                        license=item.get("license") or None,
                        likes=_as_int(item.get("likeCount")),
                        downloads=_as_int(item.get("downloadCount")),
                        created_at=_created_at(item.get("createTime")),
                        tags=_parse_tags(item.get("tags")),
                    )
                )
            except Exception as exc:
                logger.warning(
                    "Creality Cloud search: failed to parse item %s: %s",
                    item.get("id"),
                    exc,
                )

        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a Creality Cloud model group.

        *model_id* may be the 24-character group ID returned in search results
        or the URL alias used on crealitycloud.com/model-detail/<alias>.

        Raises:
            ValueError: If the model is missing/deleted or the response is
                malformed.
        """
        payload = {"id": str(model_id)}
        try:
            async with make_http_client(
                headers=_request_headers(),
                use_proxy=True,
                source=SourceName.CREALITYCLOUD.value,
            ) as client:
                data = await client.post(DETAIL_URL, json=payload)
        except httpx.HTTPStatusError as exc:
            status = getattr(exc.response, "status_code", None)
            if status == 404:
                raise ValueError(f"Creality Cloud model {model_id!r} not found") from exc
            raise ValueError(f"Creality Cloud get({model_id!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"Creality Cloud get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"Creality Cloud get({model_id!r}) failed: {exc}") from exc

        if not isinstance(data, dict):
            raise ValueError(f"Creality Cloud get({model_id!r}): unexpected response shape")
        code = data.get("code")
        if code not in (0, "0"):
            msg = data.get("msg") or "unknown error"
            msg_lower = str(msg).lower()
            if code in (512, "512") or "deleted" in msg_lower or "not exist" in msg_lower:
                raise ValueError(f"Creality Cloud model {model_id!r} not found: {msg}") from None
            raise ValueError(
                f"Creality Cloud get({model_id!r}) failed: API error {code}: {msg}"
            ) from None

        result = data.get("result")
        if not isinstance(result, dict):
            raise ValueError(f"Creality Cloud get({model_id!r}): missing result object")
        group = result.get("groupItem")
        if not isinstance(group, dict):
            raise ValueError(f"Creality Cloud get({model_id!r}): missing groupItem")

        gid = str(group.get("id") or model_id)
        alias_raw = group.get("urlAlias") or group.get("alias")
        alias = str(alias_raw) if alias_raw else None
        covers = group.get("covers") or group.get("editCovers")
        images = _image_urls(covers)
        thumbnail = images[0] if images else None

        model3mf_list = group.get("model3mfList")
        if thumbnail is None and isinstance(model3mf_list, list):
            for entry in model3mf_list:
                if not isinstance(entry, dict):
                    continue
                thumb = _clean_url(entry.get("thumbnail"))
                if thumb is None:
                    thumb = _thumbnail_from_covers(entry.get("covers"))
                if thumb:
                    thumbnail = thumb
                    if thumb not in images:
                        images.insert(0, thumb)
                    break

        description = _clean_description(group.get("groupDesc") or group.get("originalGroupDesc"))
        if description:
            description = f"{description}\n\n{NO_FILES_NOTE}"
        else:
            description = NO_FILES_NOTE

        categories: list[str] = []
        category_name = group.get("categoryName")
        if isinstance(category_name, str) and category_name.strip():
            categories.append(category_name.strip())
        raw_categories = group.get("categories")
        if isinstance(raw_categories, list):
            for cat in raw_categories:
                if not isinstance(cat, dict):
                    continue
                name = cat.get("enName") or cat.get("name")
                if isinstance(name, str) and name.strip() and name.strip() not in categories:
                    categories.append(name.strip())

        related_models: list[dict[str, Any]] = []
        second_models = result.get("secondModelList")
        if isinstance(second_models, list):
            for rel in second_models[:10]:
                if not isinstance(rel, dict) or not rel.get("id"):
                    continue
                rel_id = str(rel["id"])
                rel_alias = rel.get("urlAlias") or rel.get("alias")
                related_models.append(
                    {
                        "id": rel_id,
                        "title": rel.get("groupName") or "",
                        "url": _model_url(rel_id, str(rel_alias) if rel_alias else None),
                    }
                )

        metadata: dict[str, Any] = {}
        for key, field in (
            ("model3mf_count", "model3mfCount"),
            ("model_count", "modelCount"),
            ("print_count", "printCountTotal"),
            ("pv", "pv"),
            ("share_id", "shareId"),
        ):
            if field in group:
                metadata[key] = group.get(field)
        if "isPay" in group:
            metadata["is_paid"] = bool(group.get("isPay"))

        return ModelDetail(
            id=gid,
            source=SourceName.CREALITYCLOUD,
            title=group.get("groupName") or "",
            description=description,
            url=_model_url(gid, alias),
            thumbnail_url=thumbnail,
            creator=_creator_name(group),
            license=group.get("license") or None,
            likes=_as_int(group.get("likeCount")),
            downloads=_as_int(group.get("downloadCount")),
            created_at=_created_at(group.get("createTime")),
            tags=_parse_tags(group.get("tags")),
            files=[],
            images=images,
            categories=categories,
            related_models=related_models,
            metadata=metadata,
        )
