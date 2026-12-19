"""CNCKing source adapter — public WooCommerce Store API catalog search.

CNCKing (https://cncking.com) is a CNC cutting/engraving shape library and
custom fabrication shop running WordPress + WooCommerce.  Its public
unauthenticated Store API (``/wp-json/wc/store/v1/products``) supports
keyword search, pagination, and per-product lookup, used by the site's own
storefront.  The website renders 9 products per page on ``/buy-online/`` and
the Store API accepts ``per_page`` up to 100 (values above 100 return HTTP
400 ``rest_invalid_param``).

Products are custom CNC-cut shapes, plans, and physical goods; the Store API
does not expose downloadable file URLs, and digital products require purchase
through the site.  :meth:`CNCKingSource.get` therefore returns full metadata
and images with ``files`` left empty.
"""

from __future__ import annotations

import html as html_lib
import logging
import math
import re
import urllib.parse

import httpx

from stlhunt.http_client import make_http_client
from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://cncking.com"
API_URL = f"{BASE_URL}/wp-json/wc/store/v1/products"
PRODUCT_URL = f"{BASE_URL}/buy-online/{{slug}}/"

_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Referer": f"{BASE_URL}/buy-online/",
}

_NO_FILES_NOTE = (
    "(CNCKing sells fabricated parts and plans; files/products must be purchased "
    "or ordered from cncking.com)"
)


def _strip_html(value: str | None) -> str | None:
    """Convert a small HTML description into readable plain text."""
    if not value:
        return None
    text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
    text = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text)
    lines = [re.sub(r"[ \t\r\f\v]+", " ", line).strip() for line in text.splitlines()]
    text = "\n".join(lines)
    text = re.sub(r"\n\n+", "\n\n", text)
    return text.strip() or None


def _clean_text(value: object) -> str:
    """Decode HTML entities from a text field and collapse whitespace."""
    if value is None:
        return ""
    return re.sub(r"\s+", " ", html_lib.unescape(str(value))).strip()


def _first_image(item: dict) -> str | None:
    images = item.get("images") or []
    if not isinstance(images, list):
        return None
    for image in images:
        if isinstance(image, dict):
            url = image.get("thumbnail") or image.get("src")
            if url:
                return str(url)
    return None


def _all_images(item: dict) -> list[str]:
    images = item.get("images") or []
    if not isinstance(images, list):
        return []
    result: list[str] = []
    for image in images:
        if isinstance(image, dict):
            url = image.get("src") or image.get("thumbnail")
        elif isinstance(image, str):
            url = image
        else:
            url = None
        if url and str(url) not in result:
            result.append(str(url))
    return result


def _names(values: object) -> list[str]:
    """Extract unique display names from a WooCommerce name list."""
    if not isinstance(values, list):
        return []
    names: list[str] = []
    for value in values:
        if isinstance(value, dict):
            name = _clean_text(value.get("name"))
        elif isinstance(value, str):
            name = _clean_text(value)
        else:
            name = ""
        if name and name not in names:
            names.append(name)
    return names


def _product_url(item: dict, model_id: str) -> str:
    permalink = item.get("permalink")
    if isinstance(permalink, str) and permalink:
        return permalink
    slug = item.get("slug")
    if slug:
        return PRODUCT_URL.format(slug=urllib.parse.quote(str(slug)))
    return f"{BASE_URL}/buy-online/{model_id}/"


def _format_price(prices: object) -> str | None:
    """Format Store API minor-unit price as '<amount> <currency>'."""
    if not isinstance(prices, dict):
        return None
    raw = prices.get("price")
    if raw in (None, ""):
        return None
    currency = prices.get("currency_code") or ""
    try:
        minor = int(prices.get("currency_minor_unit", 2))
        amount = int(str(raw)) / (10**minor)
    except (TypeError, ValueError):
        return f"{raw} {currency}".strip()
    return f"{amount:.{minor}f} {currency}".strip()


def _result_to_search_result(item: dict) -> SearchResult:
    """Convert one WooCommerce Store API product hit into a SearchResult."""
    if not isinstance(item, dict) or item.get("id") in (None, ""):
        raise ValueError("missing product id")
    model_id = str(item["id"])
    title = _clean_text(item.get("name"))
    if not title:
        raise ValueError("missing product name")
    return SearchResult(
        id=model_id,
        source=SourceName.CNCKING,
        title=title,
        description=_strip_html(item.get("short_description") or item.get("description")),
        url=_product_url(item, model_id),
        thumbnail_url=_first_image(item),
        creator=None,
        license=None,
        likes=0,
        downloads=0,
        created_at=None,
        tags=_names(item.get("tags")),
    )


def _item_to_detail(item: dict, fallback_id: str) -> ModelDetail:
    """Convert a Store API product object into a ModelDetail."""
    if not isinstance(item, dict) or (item.get("id") in (None, "") and not item.get("name")):
        raise ValueError("missing product data")
    model_id = str(item.get("id") or fallback_id)
    title = _clean_text(item.get("name"))
    if not title:
        raise ValueError(f"CNCKing product {model_id!r} missing title")

    raw_desc = _strip_html(item.get("description") or item.get("short_description"))
    description = f"{raw_desc}\n\n{_NO_FILES_NOTE}" if raw_desc else _NO_FILES_NOTE

    thumbnail = _first_image(item)
    images = _all_images(item)
    if not thumbnail and images:
        thumbnail = images[0]

    prices = item.get("prices") if isinstance(item.get("prices"), dict) else {}
    metadata: dict = {
        "slug": item.get("slug"),
        "sku": item.get("sku") or None,
        "price": _format_price(prices),
        "price_minor": prices.get("price"),
        "regular_price_minor": prices.get("regular_price"),
        "sale_price_minor": prices.get("sale_price"),
        "currency_code": prices.get("currency_code"),
        "price_html": _strip_html(item.get("price_html")),
        "on_sale": bool(item.get("on_sale")),
        "is_purchasable": item.get("is_purchasable"),
        "is_in_stock": item.get("is_in_stock"),
        "average_rating": item.get("average_rating"),
        "review_count": item.get("review_count") or 0,
        "requires_purchase_for_downloads": True,
    }

    return ModelDetail(
        id=model_id,
        source=SourceName.CNCKING,
        title=title,
        description=description,
        url=_product_url(item, model_id),
        thumbnail_url=thumbnail,
        creator=None,
        license=None,
        likes=0,
        downloads=0,
        created_at=None,
        tags=_names(item.get("tags")),
        files=[],
        images=images,
        categories=_names(item.get("categories")),
        softwares=[],
        comments=[],
        related_models=[],
        metadata=metadata,
    )


def _normalize_model_id(model_id: str) -> str:
    """Accept a numeric product id, slug, product URL, or 'cncking:<id>'."""
    value = str(model_id).strip()
    if value.startswith("cncking:"):
        value = value.split(":", 1)[1].strip()
    if "cncking.com" in value:
        parsed = urllib.parse.urlparse(value)
        query = urllib.parse.parse_qs(parsed.query)
        if query.get("p") and query["p"][0].strip():
            return query["p"][0].strip()
        match = re.search(r"/(?:buy-online|product)/([^/?#]+)", parsed.path)
        if match:
            value = match.group(1)
        value = urllib.parse.unquote(value)
    value = value.strip("/")
    if not value:
        raise ValueError(f"Invalid CNCKing product id: {model_id!r}")
    return value


class CNCKingSource(Source):
    """Source adapter for cncking.com using the public WooCommerce Store API."""

    name = SourceName.CNCKING
    default_page_size = 9
    max_page_size = 100

    async def is_available(self) -> bool:
        """The public store catalog requires no credentials."""
        return True

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search CNCKing products matching *query*.

        Returns an empty list (or partial results) on HTTP/parse errors so
        multi-source searches keep working.
        """
        resolved = self.resolve_limit(limit)
        if resolved <= 0:
            return []
        per_page = self.request_page_size(resolved)
        max_pages = max(1, math.ceil(resolved / per_page))

        results: list[SearchResult] = []
        async with make_http_client(
            headers=_HEADERS,
            use_proxy=False,
            source=SourceName.CNCKING.value,
        ) as client:
            for page in range(1, max_pages + 1):
                params = {
                    "search": query,
                    "per_page": per_page,
                    "page": page,
                    "orderby": "title",
                    "order": "asc",
                }
                try:
                    data = await client.get(API_URL, params=params)
                except httpx.HTTPError as exc:
                    logger.warning("CNCKing search failed (HTTP error, page %s): %s", page, exc)
                    break
                except Exception as exc:
                    logger.warning("CNCKing search failed (page %s): %s", page, exc)
                    break

                if not isinstance(data, list):
                    message = data.get("message") if isinstance(data, dict) else type(data).__name__
                    logger.warning("CNCKing search returned an unexpected shape: %s", message)
                    break
                if not data:
                    break

                for item in data:
                    try:
                        results.append(_result_to_search_result(item))
                    except Exception as exc:
                        logger.warning("CNCKing search: skipping malformed product: %s", exc)
                    if len(results) >= resolved:
                        break
                if len(results) >= resolved or len(data) < per_page:
                    break

        return results[:resolved]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch full details for a CNCKing product by id, slug, or URL.

        Raises:
            ValueError: If the product is missing or the response is malformed.
        """
        key = _normalize_model_id(model_id)
        try:
            async with make_http_client(
                headers=_HEADERS,
                use_proxy=False,
                source=SourceName.CNCKING.value,
            ) as client:
                if key.isdigit():
                    data = await client.get(f"{API_URL}/{key}")
                    item = data
                else:
                    data = await client.get(API_URL, params={"slug": key})
                    if not isinstance(data, list) or not data:
                        raise ValueError(f"CNCKing product {model_id!r} not found")
                    item = data[0]
        except ValueError:
            raise
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                raise ValueError(f"CNCKing product {model_id!r} not found") from exc
            raise ValueError(f"CNCKing get({model_id!r}) failed: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ValueError(f"CNCKing get({model_id!r}) failed: {exc}") from exc
        except Exception as exc:
            raise ValueError(f"CNCKing get({model_id!r}) failed (unexpected): {exc}") from exc

        try:
            return _item_to_detail(item, key)
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError(f"CNCKing get({model_id!r}) parse failed: {exc}") from exc
