"""TraceParts source adapter — authenticated web catalog (per-model, on demand).

TraceParts (https://www.traceparts.com) hosts millions of supplier CAD models
behind a login and an MTCaptcha/AWS-WAF bot gate.  The official API Gateway
requires a separately approved API key; this adapter uses the logged-in web
session instead, matching the portal's own internal flow:

1. ``GET /en/search?Keywords=...`` — server-rendered HTML product cards.
2. ``GET /en/product/<slug>?CatalogPath=...&Product=...&PartNumber=...`` —
   product page; parse the ``new Product({...})`` config and CAD format list.
3. ``POST /en/api/cad/request-cad-file`` — request a CAD file (poll while
   ``state == 0``; ``state == 1`` returns a temporary download URL).
4. ``POST /en/api/cad/download-cad-file`` — resolve the signed ZIP URL.
5. ``GET <signed URL>`` — download and safely extract the CAD file(s).

Authentication uses browser session cookies (``apollo_auth``, ``tp_hv``,
``aws-waf-token``, etc.).  Refresh them headlessly with the login helper, which
waits for the AWS WAF/MTCaptcha checkpoint to settle, validates the captured
state, and imports it into the unified cookie store
(``~/.config/stlhunt/cookies.json``) plus config by default::

    python tools/traceparts_login.py --out ~/.config/stlhunt/traceparts_state.json

Or import an already-captured storage_state manually::

    stlhunt auth import-state traceparts /tmp/traceparts_state.json

TraceParts is proprietary/on-demand only: do not bulk-scrape, cache, or
redistribute downloaded CAD files.
"""

from __future__ import annotations

import asyncio
import base64
import html as html_lib
import json
import logging
import os
import re
import shutil
import tempfile
import urllib.parse
import zipfile
from pathlib import Path

import httpx

from stlhunt.config import get_config
from stlhunt.http_client import HTTPClient
from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources.base import Source

logger = logging.getLogger(__name__)

BASE_URL = "https://www.traceparts.com"
SEARCH_URL = f"{BASE_URL}/en/search"
REQUEST_CAD_URL = f"{BASE_URL}/en/api/cad/request-cad-file"
DOWNLOAD_CAD_URL = f"{BASE_URL}/en/api/cad/download-cad-file"

BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)

_BASE_HEADERS = {
    "User-Agent": BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

_FMT_MAP: dict[str, FileFormat] = {
    "stl": FileFormat.STL,
    "obj": FileFormat.OBJ,
    "step": FileFormat.STEP,
    "stp": FileFormat.STEP,
    "3mf": FileFormat.THREE_MF,
    "ply": FileFormat.PLY,
}

_VERIFY_HINT = (
    "TraceParts asked for human verification (MTCaptcha/WAF) or the session "
    "expired. Refresh headlessly with `python tools/traceparts_login.py` "
    "(waits for the checkpoint to settle, validates the authenticated session, "
    "and imports it into ~/.config/stlhunt/cookies.json); alternatively run "
    "`stlhunt auth import-state traceparts <state.json>` with a fresh "
    "storage_state. The helper never opens a headed browser window."
)


class TracePartsVerificationError(RuntimeError):
    """TraceParts presented an MTCaptcha or WAF challenge."""


def encode_model_id(relative_url: str) -> str:
    """Encode a product-relative URL into a compact stlhunt model id."""
    token = base64.urlsafe_b64encode(relative_url.encode("utf-8")).decode("ascii")
    return token.rstrip("=")


def decode_model_id(model_id: str) -> str:
    """Resolve a model id to a TraceParts URL/path.

    Accepts:
    - full http(s) product URLs (returned unchanged),
    - relative product paths starting with ``/``,
    - base64url ids emitted by :func:`encode_model_id`,
    - a bare product slug (treated as ``/en/product/<slug>``).
    """
    value = model_id.strip()
    if value.startswith(("http://", "https://")):
        return value
    if value.startswith("/"):
        return BASE_URL + value
    padded = value + "=" * (-len(value) % 4)
    try:
        decoded = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
        if decoded.startswith(("/en/product/", "http")):
            return BASE_URL + decoded if decoded.startswith("/") else decoded
    except Exception:  # not base64, fall through to slug
        pass
    return f"{BASE_URL}/en/product/{urllib.parse.quote(urllib.parse.unquote(value))}"


def _parse_cookie_header(cookie_header: str | None) -> dict[str, str]:
    """Parse a raw Cookie header string into a cookie dict."""
    cookies: dict[str, str] = {}
    for part in (cookie_header or "").split(";"):
        name, sep, value = part.strip().partition("=")
        if sep and name:
            cookies[name] = value.strip()
    return cookies


def _looks_like_challenge(response: httpx.Response) -> bool:
    text = response.text if hasattr(response, "text") else ""
    final_url = str(getattr(response, "url", ""))
    if "/AreYouHuman" in final_url or "CheckPoint" in text[:4000]:
        return True
    if "Please correctly complete the captcha" in text[:4000]:
        return True
    if response.status_code == 202 and ("awsWafCookie" in text or "challenge" in text.lower()):
        return True
    return False


def _raise_for_access(response: httpx.Response) -> None:
    """Raise a useful error for TraceParts auth/verification/HTTP failures."""
    if _looks_like_challenge(response):
        raise TracePartsVerificationError(_VERIFY_HINT)
    if response.status_code in (401, 403):
        raise TracePartsVerificationError(
            "TraceParts session is missing or expired. " + _VERIFY_HINT
        )
    response.raise_for_status()


def _detect_format(filename: str) -> FileFormat:
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return _FMT_MAP.get(ext, FileFormat.OTHER)


def _strip_tags(value: str) -> str:
    return html_lib.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def _parse_search_results(html_text: str, limit: int) -> list[SearchResult]:
    """Parse server-rendered TraceParts search result cards."""
    results: list[SearchResult] = []
    chunks = html_text.split('<div class="card mb-3 pb-3">')[1:]
    for chunk in chunks:
        if len(results) >= limit:
            break
        href_match = re.search(r'<a class="row g-0"\s+href="([^"]+)"', chunk)
        if not href_match:
            continue
        rel_url = html_lib.unescape(href_match.group(1))
        if not rel_url.startswith("/"):
            continue

        title_match = re.search(r'<h5 class="card-title[^"]*"[^>]*title="([^"]*)"', chunk)
        part_match = re.search(r'<span class="partnumber">([^<]+)</span>', chunk)
        supplier_match = re.search(r'<p class="sr-supplier-name[^"]*"[^>]*title="([^"]*)"', chunk)
        img_match = re.search(r'<img src="([^"]+)"[^>]*class="card-img', chunk)

        part_number = _strip_tags(part_match.group(1)) if part_match else ""
        title = _strip_tags(title_match.group(1)) if title_match else part_number
        if not title:
            slug = rel_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
            title = slug.replace("-", " ")

        supplier_title = html_lib.unescape(supplier_match.group(1)) if supplier_match else ""
        supplier, _, supplier_desc = supplier_title.partition(" - ")
        supplier = supplier.strip() or None
        description = supplier_desc.strip() or supplier_title.strip() or None

        absolute_url = rel_url if rel_url.startswith("http") else BASE_URL + rel_url
        thumbnail = html_lib.unescape(img_match.group(1)) if img_match else None
        tags = [t for t in ("traceparts", part_number) if t]

        results.append(
            SearchResult(
                id=encode_model_id(rel_url),
                source=SourceName.TRACEPARTS,
                title=title,
                description=description,
                url=absolute_url,
                thumbnail_url=thumbnail,
                creator=supplier,
                license="TraceParts proprietary — design-use only",
                tags=tags,
            )
        )
    return results


def _parse_product_page(html_text: str, product_url: str) -> dict:
    """Parse the Product page config, CAD formats, and session tokens."""
    cfg_match = re.search(r"new Product\(\{(.*?)\n\s*\}\);", html_text, re.S)
    cfg_text = cfg_match.group(1) if cfg_match else html_text

    def _str_field(name: str) -> str | None:
        m = re.search(rf'{name}:\s*"([^"]*)"', cfg_text)
        return html_lib.unescape(m.group(1)) if m else None

    def _int_field(name: str, default: int = 0) -> int:
        m = re.search(rf"{name}:\s*(-?\d+)", cfg_text)
        return int(m.group(1)) if m else default

    part_family_id = _str_field("partFamilyId")
    selection_path = _str_field("productSelectionPath")
    classification_code = _str_field("classificationCode")
    if not part_family_id or not selection_path or not classification_code:
        raise ValueError(f"TraceParts product page could not be parsed: {product_url}")

    formats: list[tuple[int, str]] = []
    seen_ids: set[int] = set()
    for m in re.finditer(
        r'<div class="dropdown-item[^"]*"[^>]*data-value="(-?\d+)"[^>]*>\s*(.*?)\s*</div>',
        html_text,
        re.S,
    ):
        fmt_id = int(m.group(1))
        fmt_name = _strip_tags(m.group(2))
        if fmt_id >= 0 and fmt_name and fmt_id not in seen_ids:
            seen_ids.add(fmt_id)
            formats.append((fmt_id, fmt_name))

    token_match = re.search(r'token:"([^"]+)"', html_text)
    key_match = re.search(r'key:"([0-9a-fA-F]+)"', html_text)
    canonical_match = re.search(r'<link rel="canonical" href="([^"]+)"', html_text)
    canonical = html_lib.unescape(canonical_match.group(1)) if canonical_match else product_url
    meta_desc_match = re.search(r'<meta name="description" content="([^"]*)"', html_text)
    meta_description = html_lib.unescape(meta_desc_match.group(1)) if meta_desc_match else None
    thumb_match = re.search(
        r'https://cdn-product-content\.traceparts\.com/[^"\']*?/Pictures/[^"\']*?L\.gif',
        html_text,
    )
    thumbnail = html_lib.unescape(thumb_match.group(0)) if thumb_match else None

    slug = canonical.split("?")[0].rstrip("/").rsplit("/", 1)[-1] or "product"
    part_number = _str_field("initialPartNumber") or ""
    product_name = _str_field("partNumberDescription") or part_number
    supplier = _str_field("productSupplierName") or ""
    product_in_edition = _str_field("productInEdition") or "False"

    return {
        "slug": slug,
        "url": canonical,
        "part_family_id": part_family_id,
        "part_family_version": _str_field("partFamilyVersion") or "",
        "selection_path": selection_path,
        "product_in_edition": product_in_edition,
        "classification_code": classification_code,
        "supplier": supplier,
        "product_name": product_name,
        "part_number": part_number,
        "cad_detail_level": _int_field("cadDetailLevel", 0),
        "service_type": _int_field("serviceType", 1),
        "formats": formats,
        "token": token_match.group(1) if token_match else None,
        "key": key_match.group(1) if key_match else None,
        "description": meta_description,
        "thumbnail": thumbnail,
    }


def _select_format(formats: list[tuple[int, str]], preferred: str) -> tuple[int, str]:
    """Pick a CAD format id/name matching *preferred* (default STL)."""
    if not formats:
        raise ValueError("TraceParts product page lists no CAD formats")
    pref = (preferred or "stl").strip().lower()
    if pref.lstrip("-").isdigit():
        wanted_id = int(pref)
        for fmt_id, name in formats:
            if fmt_id == wanted_id:
                return fmt_id, name

    exact = [(i, n) for i, n in formats if n.strip().lower() == pref]
    if exact:
        return exact[0]

    alias_groups = {
        "stp": ("step",),
        "step": ("step",),
        "step ap203": ("step",),
        "step ap214": ("step",),
        "step ap242": ("step",),
        "igs": ("iges",),
        "iges": ("iges",),
        "3mf": ("3mf",),
        "stl": ("stl",),
        "obj": ("obj",),
        "solidworks": ("solidworks",),
        "inventor": ("inventor",),
    }
    prefixes = alias_groups.get(pref, (pref,))
    for prefix in prefixes:
        for fmt_id, name in formats:
            if name.strip().lower().startswith(prefix):
                return fmt_id, name
    # Fallback order: printable mesh, then neutral CAD formats.
    for fallback in ("stl", "step", "iges", "3mf", "obj"):
        for fmt_id, name in formats:
            if name.strip().lower().startswith(fallback):
                return fmt_id, name
    return formats[0]


def _safe_extract_zip(zip_path: Path, dest_dir: Path) -> list[Path]:
    """Extract a Zip archive safely, rejecting path traversal."""
    dest_dir = dest_dir.resolve()
    dest_dir.mkdir(parents=True, exist_ok=True)
    extracted: list[Path] = []
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            name = info.filename.replace("\\", "/")
            if name.startswith("/") or ".." in Path(name).parts:
                raise ValueError(f"Unsafe path in TraceParts archive: {info.filename!r}")
            target = (dest_dir / name).resolve()
            if not target.is_relative_to(dest_dir):
                raise ValueError(f"Unsafe path in TraceParts archive: {info.filename!r}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            extracted.append(target)
    return extracted


class TracePartsSource(Source):
    """Source adapter for TraceParts using a logged-in browser session.

    Requires ``traceparts_session_cookie`` (set with ``stlhunt auth set
    traceparts "<cookie>"`` or ``stlhunt auth import-state traceparts
    state.json``).  Searches and downloads are per-model/on-demand only.
    """

    name = SourceName.TRACEPARTS
    default_page_size = 40
    max_page_size = 40

    def __init__(self) -> None:
        cfg = get_config()
        config_header = cfg.traceparts_session_cookie
        stored_header = self._read_unified_cookie_header()
        env_header = os.environ.get("STLHUNT_TRACEPARTS_SESSION_COOKIE")
        config_cookies = _parse_cookie_header(config_header)
        stored_cookies = _parse_cookie_header(stored_header)
        # A unified-store session that contains the authenticated cookie is
        # authoritative over legacy/stale config values; otherwise merge the
        # store's rotated cookies on top of config. Explicit env var wins.
        if stored_cookies.get("apollo_auth"):
            cookies: dict[str, str] = dict(stored_cookies)
        else:
            cookies = dict(config_cookies)
            cookies.update(stored_cookies)
        if env_header:
            cookies.update(_parse_cookie_header(env_header))
        self._cookies: dict[str, str] = cookies
        self.session_cookie: str | None = (
            "; ".join(f"{k}={v}" for k, v in cookies.items()) if cookies else None
        )
        self.preferred_format: str = os.environ.get(
            "STLHUNT_TRACEPARTS_FORMAT", cfg.traceparts_format or "stl"
        )
        self._product_cache: dict[str, dict] = {}

    @staticmethod
    def _read_unified_cookie_header() -> str:
        """Return persisted traceparts.com cookies from the unified store."""
        try:
            from stlhunt.session_store import CookieStore

            return CookieStore().header_for_url(SEARCH_URL)
        except Exception:
            return ""

    def _persist_rotated_cookies(self, header: str) -> None:
        """Persist rotated TraceParts cookies to the cookie store + config."""
        try:
            from stlhunt.session_store import CookieStore

            store = CookieStore()
            if store.header_for_url(SEARCH_URL) != header:
                store.replace_cookie_header(".traceparts.com", header, persist=True)
        except Exception:
            pass
        try:
            from stlhunt.config import get_config

            cfg = get_config()
            if getattr(cfg, "traceparts_session_cookie", None) != header:
                cfg.traceparts_session_cookie = header
                cfg.save()
        except Exception:
            pass

    def _snapshot_cookies(self, client: HTTPClient) -> None:
        """Preserve cookies refreshed/rotated by the TraceParts response."""
        try:
            store = getattr(client, "cookie_store", None)
            header = store.header_for_url(SEARCH_URL) if store is not None else ""
            if not header:
                return
            updated = _parse_cookie_header(header)
            if not updated:
                return
            previous = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
            self._cookies.update(updated)
            new_header = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
            self.session_cookie = new_header
            if new_header != previous:
                self._persist_rotated_cookies(new_header)
        except Exception:
            pass

    async def is_available(self) -> bool:
        """Available only when a TraceParts browser session cookie is set."""
        return bool(self.session_cookie)

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        headers = dict(_BASE_HEADERS)
        if extra:
            headers.update(extra)
        return headers

    def _client(self, extra_headers: dict[str, str] | None = None) -> HTTPClient:
        if not self.session_cookie:
            raise TracePartsVerificationError(
                "TraceParts session cookie not configured. " + _VERIFY_HINT
            )
        if not self._cookies:
            self._cookies = _parse_cookie_header(self.session_cookie)
        headers = self._headers(extra_headers)
        if self._cookies and "Cookie" not in headers:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in self._cookies.items())
        return HTTPClient(headers=headers, timeout=30.0)

    async def _get_html(self, url: str, params: dict | None = None) -> str:
        async with self._client() as client:
            response = await client.get_response(url, params=params)
            self._snapshot_cookies(client)
        _raise_for_access(response)
        return response.text

    async def search(self, query: str, limit: int | None = None) -> list[SearchResult]:
        """Search TraceParts catalog for models matching *query*."""
        limit = self.resolve_limit(limit)
        if limit <= 0:
            return []
        html_text = await self._get_html(SEARCH_URL, params={"Keywords": query})
        results = _parse_search_results(html_text, limit)
        if len(results) < limit and len(results) >= 40:
            # More results exist beyond the first server-rendered page.
            page = 2
            while len(results) < limit and page <= 5:
                try:
                    more = await self._get_html(
                        SEARCH_URL, params={"Keywords": query, "PageNumber": page}
                    )
                except TracePartsVerificationError:
                    break
                page_results = _parse_search_results(more, limit - len(results))
                if not page_results:
                    break
                results.extend(page_results)
                page += 1
        return results[:limit]

    async def get(self, model_id: str) -> ModelDetail:
        """Fetch product metadata and available CAD formats for a model."""
        product_url = decode_model_id(model_id)
        slug_hint = product_url.split("?")[0].rstrip("/").rsplit("/", 1)[-1]
        meta = (
            self._product_cache.get(product_url)
            or self._product_cache.get(slug_hint)
            or self._product_cache.get(slug_hint.replace("%20", " "))
        )
        if meta is None:
            html_text = await self._get_html(product_url)
            meta = _parse_product_page(html_text, product_url)
            self._product_cache[meta["slug"]] = meta
            self._product_cache[meta["url"]] = meta
            self._product_cache[product_url] = meta

        slug = meta["slug"]
        thumbnail = meta.get("thumbnail")
        images = [thumbnail] if thumbnail else []
        tags = [
            t
            for t in (
                meta.get("part_number"),
                meta.get("product_name"),
                meta.get("supplier"),
            )
            if t
        ]
        description = meta.get("description") or (
            f"{meta.get('product_name') or slug} from {meta.get('supplier') or 'TraceParts'}"
        )
        return ModelDetail(
            id=slug,
            source=SourceName.TRACEPARTS,
            title=meta.get("product_name") or meta.get("part_number") or slug,
            description=description,
            url=meta["url"],
            thumbnail_url=thumbnail,
            creator=meta.get("supplier") or None,
            license="TraceParts proprietary — design-use only",
            tags=tags,
            files=[],
            images=images,
        )

    async def _get_product_meta(self, model: ModelDetail) -> dict:
        meta = self._product_cache.get(model.id) or self._product_cache.get(model.url)
        if meta is not None:
            return meta
        html_text = await self._get_html(model.url)
        meta = _parse_product_page(html_text, model.url)
        self._product_cache[meta["slug"]] = meta
        self._product_cache[meta["url"]] = meta
        return meta

    def _api_headers(self, meta: dict) -> dict[str, str]:
        headers = {
            "Accept": "application/json, text/plain, */*",
            "Content-Type": "application/json; charset=utf-8",
            "Origin": BASE_URL,
            "Referer": meta["url"],
            "X-Requested-With": "XMLHttpRequest",
        }
        if meta.get("key") and meta.get("token"):
            headers[f"x-token-{meta['key']}"] = meta["token"]
        return headers

    async def download_files(
        self,
        model: ModelDetail,
        dest_dir: Path,
        format_name: str | None = None,
    ) -> list[Path]:
        """Request the selected CAD format and extract the downloaded ZIP.

        Defaults to STL; override with ``STLHUNT_TRACEPARTS_FORMAT`` or the
        ``traceparts_format`` config key (e.g. ``step``, ``iges``, ``3mf``) or
        pass ``format_name`` directly.
        """
        meta = await self._get_product_meta(model)
        preferred = format_name or self.preferred_format or "stl"
        fmt_id, fmt_name = _select_format(meta["formats"], preferred)
        fmt_ext = fmt_name.split()[0].lower().replace("/", "-")
        if fmt_ext in ("solidworks", "autocad"):
            fmt_ext = "zip"

        payload = {
            "id": None,
            "productFamilyId": meta["part_family_id"],
            "productFamilyVersion": meta["part_family_version"],
            "productPartNumberSelectionPath": meta["selection_path"],
            "productInEdition": meta["product_in_edition"],
            "productClassificationCode": meta["classification_code"],
            "productSupplierName": meta["supplier"],
            "productName": meta["product_name"],
            "productPartNumber": meta["part_number"],
            "cadDetailLevelId": str(meta.get("cad_detail_level", 0)),
            "cadFormatId": fmt_id,
            "cadFormatName": fmt_name,
            "retryCount": 118,
            "jobId": -1,
            "state": -1,
            "action": 1,
            "url": None,
            "rfqUrl": None,
            "captchaToken": None,
            "type": meta.get("service_type", 1),
        }
        api_headers = self._api_headers(meta)
        poll_seconds = float(os.environ.get("STLHUNT_TRACEPARTS_POLL_SECONDS", "2"))

        async with self._client(api_headers) as client:
            response = await client.request("POST", REQUEST_CAD_URL, json=payload)
            _raise_for_access(response)
            try:
                data = response.json()
            except ValueError as exc:
                raise RuntimeError("TraceParts CAD request returned invalid JSON") from exc

            attempts = 0
            while isinstance(data, dict) and data.get("state") == 0:
                attempts += 1
                if attempts > 30:
                    raise RuntimeError("Timed out waiting for TraceParts CAD generation")
                await asyncio.sleep(poll_seconds)
                payload = data
                response = await client.request("POST", REQUEST_CAD_URL, json=payload)
                _raise_for_access(response)
                data = response.json()

            if not isinstance(data, dict) or data.get("state") != 1:
                state = data.get("state") if isinstance(data, dict) else None
                raise RuntimeError(f"TraceParts CAD request failed (state={state!r})")

            response = await client.request("POST", DOWNLOAD_CAD_URL, json=data)
            _raise_for_access(response)
            download_url = response.text.strip()
            if download_url.startswith("{"):
                try:
                    parsed = json.loads(download_url)
                    if isinstance(parsed, str):
                        download_url = parsed
                    elif isinstance(parsed, dict):
                        download_url = str(parsed.get("url") or "")
                except ValueError:
                    pass
            download_url = download_url.strip().strip('"')
            if not download_url:
                download_url = str(data.get("url") or "")
            if not download_url:
                raise RuntimeError("TraceParts returned no CAD download URL")
            self._snapshot_cookies(client)

        dest_dir = Path(dest_dir)
        dest_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir = Path(tempfile.mkdtemp(prefix="stlhunt-traceparts-"))
        zip_path = tmp_dir / f"{meta['slug'] or 'model'}-{fmt_ext}.zip"
        try:
            async with HTTPClient(headers={"User-Agent": BROWSER_UA}, timeout=120.0) as dl_client:
                await dl_client.download_file(download_url, zip_path)
            return _safe_extract_zip(zip_path, dest_dir)
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)
