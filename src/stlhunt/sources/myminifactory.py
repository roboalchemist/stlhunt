"""MyMiniFactory source adapter for stlhunt.

Primary mode uses the official REST v2 API when an API key is configured.
When only a website login session is available (``mmf_session_cookie`` from
``tools/myminifactory_login.py`` / ``auth import-state mmf``), the adapter uses
MyMiniFactory's public website endpoints (``/api/search``, ``/object/<id>``,
and ``/download/<id>``); session cookies are attached automatically by the
shared ``HTTPClient`` cookie store.
"""

from __future__ import annotations

import html as html_lib
import json
import re
import urllib.parse

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName
from stlhunt.sources.base import Source

BASE_URL = "https://www.myminifactory.com/api/v2"
WEB_BASE_URL = "https://www.myminifactory.com"
WEB_SEARCH_URL = f"{WEB_BASE_URL}/api/search"


def _detect_format(filename: str) -> FileFormat:
    """Detect file format from filename extension."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return {
        "stl": FileFormat.STL,
        "obj": FileFormat.OBJ,
        "step": FileFormat.STEP,
        "stp": FileFormat.STEP,
        "3mf": FileFormat.THREE_MF,
        "ply": FileFormat.PLY,
    }.get(ext, FileFormat.OTHER)


def _clean_text(value: object) -> str | None:
    """Strip HTML tags/entities and collapse whitespace (None when empty)."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"<[^>]+>", " ", value)
    text = html_lib.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text or None


def _price_metadata(raw_price: object) -> tuple[float | None, str | None, bool | None]:
    """Parse a website price object ``{value, currency}`` into metadata."""
    if not isinstance(raw_price, dict):
        return None, None, None
    value = raw_price.get("value")
    try:
        price = float(value) if value is not None and str(value).strip() != "" else None
    except (TypeError, ValueError):
        price = None
    currency = raw_price.get("currency")
    currency_value = str(currency) if isinstance(currency, str) and currency else None
    is_free = (price == 0) if price is not None else None
    return price, currency_value, is_free


def _parse_web_object_page(html_text: str, model_id: str) -> dict:
    """Extract model metadata, image URLs, and file names from an object page."""
    data: dict = {
        "title": None,
        "description": None,
        "url": f"{WEB_BASE_URL}/object/3d-print-{model_id}",
        "images": [],
        "files": [],
        "creator": None,
    }
    if not isinstance(html_text, str) or not html_text:
        return data

    ld_match = re.search(
        r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>\s*(\{.*?\})\s*</script>',
        html_text,
        re.S,
    )
    if ld_match:
        try:
            ld = json.loads(ld_match.group(1))
        except (ValueError, TypeError):
            ld = {}
        if isinstance(ld, dict):
            if isinstance(ld.get("name"), str):
                data["title"] = ld["name"].strip()
            data["description"] = _clean_text(ld.get("description"))
            if isinstance(ld.get("url"), str) and ld["url"]:
                data["url"] = ld["url"]
            raw_images = ld.get("image")
            if isinstance(raw_images, str):
                raw_images = [raw_images]
            if isinstance(raw_images, list):
                data["images"] = [str(img) for img in raw_images if isinstance(img, str) and img]

    if not data["title"]:
        title_match = re.search(
            r'<h1[^>]*class=["\'][^"\']*obj-title[^"\']*["\'][^>]*>(.*?)</h1>',
            html_text,
            re.S | re.I,
        )
        if title_match:
            data["title"] = _clean_text(title_match.group(1))
    if not data["title"]:
        meta_title = re.search(r"<title[^>]*>(.*?)</title>", html_text, re.S | re.I)
        if meta_title:
            data["title"] = _clean_text(meta_title.group(1))
    if not data["url"]:
        canonical = re.search(
            r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
            html_text,
            re.I,
        )
        if canonical:
            data["url"] = canonical.group(1)
    if not data["description"]:
        meta_desc = re.search(
            r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)["\']',
            html_text,
            re.I,
        )
        if meta_desc:
            data["description"] = _clean_text(meta_desc.group(1))
    if not data["images"]:
        og_image = re.search(
            r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
            html_text,
            re.I,
        )
        if og_image:
            data["images"] = [og_image.group(1)]

    # File names embedded in the page state (IDs are not needed: the download
    # endpoint returns a ZIP containing all files).
    for name_match in re.finditer(
        r'state\.filesInfo\[\d+\]\s*=\s*\{\s*"name"\s*:\s*"((?:[^"\\]|\\.)*)"',
        html_text,
    ):
        try:
            name = json.loads(f'"{name_match.group(1)}"')
        except (ValueError, TypeError):
            name = name_match.group(1)
        if isinstance(name, str) and name and name not in data["files"]:
            data["files"].append(name)

    # Creator: author byline link (avoid navigation/current-user links).
    creator_match = re.search(
        r'href=["\']/users/([^"\'/?#]+)["\'][^>]*class=["\'][^"\']*under-hover',
        html_text,
    ) or re.search(
        r'href=["\']/users/([^"\'/?#]+)["\'][^>]*class=["\'][^"\']*profileimg',
        html_text,
    )
    if creator_match:
        data["creator"] = urllib.parse.unquote(creator_match.group(1))
    return data


class MyMiniFactorySource(Source):
    """Source adapter for MyMiniFactory (official API key or website session)."""

    name = SourceName.MYMINIFACTORY
    default_page_size = 100
    max_page_size = 100

    def __init__(self) -> None:
        cfg = get_config()
        self.api_key = cfg.mmf_api_key
        self.session_cookie = getattr(cfg, "mmf_session_cookie", None)

    def _require_key(self) -> str:
        """Return the API key or raise a helpful error."""
        if self.api_key is None:
            raise ValueError(
                "STLHUNT_MMF_API_KEY not configured. Run: stlhunt config set mmf_api_key YOUR_KEY "
                "(or use website session auth: python tools/myminifactory_login.py)"
            )
        return self.api_key

    async def is_available(self) -> bool:
        """Return True when an API key or website session cookie is configured."""
        return bool(self.api_key or self.session_cookie)

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search MyMiniFactory for models matching *query*.

        Uses the official v2 API when ``mmf_api_key`` is set, otherwise the
        website internal search API with the configured session cookies.
        """
        if not self.api_key and self.session_cookie:
            return await self._search_web(query, limit)
        key = self._require_key()
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        params = {
            "q": query,
            "key": key,
            "per_page": str(self.request_page_size(limit)),
            "page": "1",
        }
        async with HTTPClient() as client:
            data = await client.get(f"{BASE_URL}/search", params=params)

        results: list[SearchResult] = []
        for item in data.get("items", []):
            thumbnail_url: str | None = None
            images = item.get("images") or []
            if images:
                thumbnail_url = (images[0].get("thumbnail") or {}).get("url")

            tags = [t.get("name", "") for t in (item.get("tags") or []) if t.get("name")]
            creator = (item.get("creator") or {}).get("username")

            results.append(
                SearchResult(
                    id=str(item.get("id", "")),
                    source=SourceName.MYMINIFACTORY,
                    title=item.get("name", ""),
                    description=item.get("description"),
                    url=item.get("url", ""),
                    thumbnail_url=thumbnail_url,
                    creator=creator,
                    likes=item.get("likes_count", 0),
                    downloads=item.get("views_count", 0),
                    tags=tags,
                )
            )
        return results

    async def _search_web(self, query: str, limit: int | None) -> list[SearchResult]:
        resolved = self.resolve_limit(limit)
        if resolved <= 0:
            return []
        params = {
            "object": 1,
            "query": query,
            "sortBy": "relevance",
            "page": 1,
        }
        async with HTTPClient() as client:
            data = await client.get(WEB_SEARCH_URL, params=params)
        items = data.get("objectResults", []) if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        results: list[SearchResult] = []
        for item in items[:resolved]:
            if not isinstance(item, dict):
                continue
            price, currency, is_free = _price_metadata(item.get("price"))
            categories = item.get("category_name") or []
            tags = [str(c) for c in categories if c] if isinstance(categories, list) else []
            results.append(
                SearchResult(
                    id=str(item.get("id", "")),
                    source=SourceName.MYMINIFACTORY,
                    title=str(item.get("name") or ""),
                    description=_clean_text(item.get("description")),
                    url=str(
                        item.get("absolute_url") or f"{WEB_BASE_URL}/object/{item.get('id', '')}"
                    ),
                    thumbnail_url=item.get("obj_img") or item.get("obj_original_img") or None,
                    creator=item.get("user_username") or item.get("user_name") or None,
                    likes=int(item.get("likes") or 0),
                    downloads=int(item.get("visits") or 0),
                    tags=tags,
                    price=price,
                    currency=currency,
                    is_free=is_free,
                    open_priced=False,
                )
            )
        return results

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full model details by numeric MMF object ID.

        Uses the official v2 API when an API key is configured; otherwise
        parses the public object page and exposes the ZIP download endpoint.
        """
        if not self.api_key and self.session_cookie:
            return await self._get_web(model_id)
        key = self._require_key()
        params = {"key": key}
        async with HTTPClient() as client:
            item = await client.get(f"{BASE_URL}/objects/{model_id}", params=params)

        thumbnail_url: str | None = None
        images_raw = item.get("images") or []
        if images_raw:
            thumbnail_url = (images_raw[0].get("thumbnail") or {}).get("url")

        image_urls = [
            (img.get("thumbnail") or {}).get("url")
            for img in images_raw
            if (img.get("thumbnail") or {}).get("url")
        ]

        tags = [t.get("name", "") for t in (item.get("tags") or []) if t.get("name")]
        creator = (item.get("creator") or {}).get("username")

        files: list[SourceFile] = []
        for f in item.get("files") or []:
            filename = f.get("filename", "")
            files.append(
                SourceFile(
                    name=filename,
                    url=f.get("download_url", ""),
                    size_bytes=f.get("size"),
                    format=_detect_format(filename),
                )
            )

        return ModelDetail(
            id=str(item.get("id", model_id)),
            source=SourceName.MYMINIFACTORY,
            title=item.get("name", ""),
            description=item.get("description"),
            url=item.get("url", ""),
            thumbnail_url=thumbnail_url,
            creator=creator,
            likes=item.get("likes_count", 0),
            downloads=item.get("views_count", 0),
            tags=tags,
            files=files,
            images=image_urls,
        )

    async def _get_web(self, model_id: str) -> ModelDetail:
        safe_id = urllib.parse.quote(str(model_id), safe="")
        async with HTTPClient() as client:
            response = await client.get_response(f"{WEB_BASE_URL}/object/{safe_id}")
        parsed = _parse_web_object_page(response.text, str(model_id))
        files: list[SourceFile] = []
        if parsed["files"] or f"/download/{model_id}" in response.text:
            archive_name = f"mmf_{model_id}.zip"
            files.append(
                SourceFile(
                    name=archive_name,
                    url=f"{WEB_BASE_URL}/download/{model_id}",
                    size_bytes=None,
                    format=_detect_format(archive_name),
                )
            )
        images = list(parsed["images"])
        return ModelDetail(
            id=str(model_id),
            source=SourceName.MYMINIFACTORY,
            title=parsed["title"] or f"MyMiniFactory {model_id}",
            description=parsed["description"],
            url=parsed["url"] or f"{WEB_BASE_URL}/object/{model_id}",
            thumbnail_url=images[0] if images else None,
            creator=parsed["creator"],
            tags=[],
            files=files,
            images=images,
            metadata={"included_files": parsed["files"]},
        )
