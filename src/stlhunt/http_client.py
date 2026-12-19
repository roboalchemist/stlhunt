"""Async HTTP client with curl_cffi browser impersonation and unified sessions.

Production requests default to ``curl_cffi`` with a Chrome impersonation profile
and share the persistent cookie store in ``~/.config/stlhunt/cookies.json``.  The
``httpx`` backend remains selectable (used by unit tests that mock httpx
transports and as a graceful fallback when curl_cffi is unavailable).
"""

from __future__ import annotations

import asyncio
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from tenacity import (
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential,
)

try:  # pragma: no cover - import exercised by live/default backend tests
    from curl_cffi import requests as curl_requests
except Exception:  # pragma: no cover - fallback when optional dependency absent
    curl_requests = None  # type: ignore[assignment]

_USER_AGENT = "stlhunt/0.1.0"
_DEFAULT_MAX_RETRY_AFTER = 10.0
_DEFAULT_IMPERSONATE = "chrome124"
_BROWSER_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
_CURL_BROWSER_HEADERS = {
    "User-Agent": _BROWSER_UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
}


def _resolve_backend(backend: str | None) -> str:
    """Resolve the HTTP backend: explicit arg > env > curl_cffi default."""
    choice = (backend or os.environ.get("STLHUNT_HTTP_BACKEND") or "").strip().lower()
    if choice in {"http", "httpx"}:
        return "httpx"
    if choice in {"curl", "curl_cffi", "curl-cffi"}:
        return "curl_cffi" if curl_requests is not None else "httpx"
    return "curl_cffi" if curl_requests is not None else "httpx"


class RetryAfterTooLongError(httpx.HTTPStatusError):
    """Raised when a 429 response requests a delay beyond the configured bound."""


def _resolve_max_retry_after(value: float | None) -> float:
    """Resolve the maximum Retry-After delay we are willing to sleep."""
    if value is not None:
        return max(0.0, float(value))
    env_value = os.environ.get("STLHUNT_MAX_RETRY_AFTER")
    if env_value:
        try:
            return max(0.0, float(env_value))
        except ValueError:
            pass
    return _DEFAULT_MAX_RETRY_AFTER


def _should_retry(exc: BaseException) -> bool:
    """Retry on 429 and 5xx HTTP errors."""
    if isinstance(exc, RetryAfterTooLongError):
        return False
    if isinstance(exc, httpx.HTTPStatusError):
        response = exc.response
        status = getattr(response, "status_code", 0)
        return status == 429 or status >= 500
    return False


class HTTPClient:
    """Async HTTP client with retry, rate-limit handling and shared cookies."""

    def __init__(
        self,
        base_url: str = "",
        headers: dict | None = None,
        timeout: float = 30.0,
        proxy_url: str | None = None,
        *,
        backend: str | None = None,
        cookie_store: Any | None = None,
        impersonate: str | None = None,
        max_retry_after: float | None = None,
    ) -> None:
        self._proxy_url = proxy_url
        self._timeout = timeout
        self._max_retry_after = _resolve_max_retry_after(max_retry_after)
        self._backend = _resolve_backend(backend)
        self._impersonate = (
            impersonate or os.environ.get("STLHUNT_IMPERSONATE") or _DEFAULT_IMPERSONATE
        )
        if cookie_store is not None:
            self._cookie_store = cookie_store
        else:
            from stlhunt.session_store import CookieStore

            self._cookie_store = CookieStore()
            if self._backend == "curl_cffi":
                try:
                    self._cookie_store.import_config()
                except Exception:
                    pass

        extra_headers = dict(headers or {})
        if self._backend == "httpx":
            merged_headers = {"User-Agent": _USER_AGENT}
            merged_headers.update(extra_headers)
            self._client = self._make_httpx_client(
                base_url=base_url,
                headers=merged_headers,
                timeout=timeout,
            )
        else:
            kwargs: dict[str, Any] = {
                "impersonate": self._impersonate,
                "default_headers": False,
            }
            # Supply a consistent Chrome header set ourselves; curl_cffi's
            # default header set triggered AWS WAF 202 challenges on GrabCAD.
            curl_headers = dict(_CURL_BROWSER_HEADERS)
            for k, v in extra_headers.items():
                lk = k.lower()
                if lk == "cookie":
                    continue  # cookies come from the unified store/jar
                if lk == "user-agent":
                    if not isinstance(v, str) or "Mozilla" not in v:
                        continue
                curl_headers[k] = v
            kwargs["headers"] = curl_headers
            if self._proxy_url:
                kwargs["proxy"] = self._proxy_url
            self._client = curl_requests.AsyncSession(**kwargs)
            self._sync_store_to_curl()

    def _make_httpx_client(
        self,
        base_url: str,
        headers: dict,
        timeout: float,
    ) -> httpx.AsyncClient:
        """Create httpx.AsyncClient, optionally configured with a proxy."""
        kwargs: dict = {
            "base_url": base_url,
            "headers": headers,
            "timeout": timeout,
            "follow_redirects": True,
        }
        if self._proxy_url:
            kwargs["proxy"] = self._proxy_url
        return httpx.AsyncClient(**kwargs)

    @property
    def cookie_store(self) -> Any:
        """The shared persistent cookie store used by this client."""
        return self._cookie_store

    # ------------------------------------------------------------------
    # Unified cookie store helpers
    # ------------------------------------------------------------------

    def _sync_store_to_curl(self) -> None:
        """Load persisted store cookies into the curl_cffi session jar."""
        if self._backend != "curl_cffi":
            return
        try:
            self._client.cookies.clear()
            for cookie in self._cookie_store.cookies():
                if cookie.expires is not None and cookie.expires <= 0:
                    continue
                self._client.cookies.set(
                    cookie.name,
                    cookie.value,
                    domain=cookie.domain,
                    path=cookie.path or "/",
                    secure=bool(cookie.secure),
                )
        except Exception:
            pass

    def _httpx_request_headers(self, url: str, headers: dict | None) -> dict | None:
        """Attach stored cookies for httpx requests unless explicitly overridden."""
        lowered = {k.lower() for k in (headers or {})}
        base_lower = {k.lower() for k in getattr(self._client, "headers", {})}
        if "cookie" in lowered or "cookie" in base_lower:
            return headers
        cookie_header = self._cookie_store.header_for_url(url)
        if not cookie_header:
            return headers
        merged = dict(headers or {})
        merged["Cookie"] = cookie_header
        return merged

    def _check_retry_after(self, response: Any, url: str, method: str) -> float:
        """Parse a 429 Retry-After delay and enforce the configured bound.

        Returns the delay to sleep (0 when absent/unparseable). Raises
        :class:`RetryAfterTooLongError` when the requested delay exceeds
        :attr:`_max_retry_after` so callers fail fast instead of hanging.
        """
        headers = getattr(response, "headers", None)
        retry_after = headers.get("Retry-After") if headers is not None else None
        if not retry_after:
            return 0.0
        try:
            delay = float(retry_after)
        except (TypeError, ValueError):
            return 0.0
        if delay > self._max_retry_after:
            request = getattr(response, "request", None)
            if not isinstance(request, httpx.Request):
                request = httpx.Request(method.upper(), url)
            raise RetryAfterTooLongError(
                f"HTTP 429 rate limited for url {url}: Retry-After {delay:g}s "
                f"exceeds limit {self._max_retry_after:g}s; try again later",
                request=request,
                response=response,
            )
        return delay if delay > 0 else 0.0

    async def _handle_429(self, response: Any, url: str, method: str) -> None:
        """Sleep for a bounded Retry-After delay (fail fast if too long)."""
        delay = self._check_retry_after(response, url, method)
        if delay:
            await asyncio.sleep(delay)

    # ------------------------------------------------------------------
    # Core request with retry
    # ------------------------------------------------------------------

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict | None = None,
        json: dict | None = None,
        headers: dict | None = None,
        data: Any | None = None,
        timeout: float | None = None,
        retry_request: bool = True,
    ) -> Any:
        """Perform an HTTP request and return the underlying response object."""

        async def _attempt() -> Any:
            if self._backend == "httpx":
                req_headers = self._httpx_request_headers(url, headers)
                response = await self._client.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers=req_headers,
                    data=data,
                )
                self._cookie_store.sync_from_set_cookie_headers(
                    str(getattr(response, "url", url)), response.headers
                )
                if response.status_code == 429:
                    await self._handle_429(response, url, method)
                response.raise_for_status()
                return response

            self._sync_store_to_curl()
            req_headers = headers
            if req_headers and self._cookie_store.header_for_url(url):
                req_headers = {
                    k: v for k, v in req_headers.items() if k.lower() != "cookie"
                } or None
            try:
                response = await self._client.request(
                    method.upper(),
                    url,
                    params=params,
                    json=json,
                    headers=req_headers,
                    data=data,
                    timeout=timeout if timeout is not None else self._timeout,
                )
            except Exception as exc:
                if isinstance(exc, httpx.HTTPError):
                    raise
                raise httpx.HTTPError(f"{type(exc).__name__}: {exc}") from exc
            self._cookie_store.sync_from_curl_cookies(self._client.cookies)
            if response.status_code == 429:
                await self._handle_429(response, url, method)
            if response.status_code >= 400:
                raise httpx.HTTPStatusError(
                    f"HTTP {response.status_code} for url {url}",
                    request=httpx.Request(method.upper(), url),
                    response=response,
                )
            return response

        if not retry_request:
            return await _attempt()

        @retry(
            retry=retry_if_exception(_should_retry),
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=2, max=8),
            reraise=True,
        )
        async def _do() -> Any:
            return await _attempt()

        return await _do()

    async def get(self, url: str, params: dict | None = None) -> dict:
        """GET with retry on 429/5xx. Returns parsed JSON."""
        response = await self.request("GET", url, params=params)
        return response.json()

    async def post(
        self,
        url: str,
        json: dict | None = None,
        headers: dict | None = None,
    ) -> dict:
        """POST with retry on 429/5xx. Returns parsed JSON."""
        response = await self.request("POST", url, json=json, headers=headers)
        return response.json()

    async def get_response(
        self,
        url: str,
        params: dict | None = None,
        headers: dict | None = None,
        timeout: float | None = None,
        retry_request: bool = True,
    ) -> Any:
        """GET returning the full response object (status/text/content/json)."""
        return await self.request(
            "GET",
            url,
            params=params,
            headers=headers,
            timeout=timeout,
            retry_request=retry_request,
        )

    async def download_file(
        self,
        url: str,
        dest_path: Path,
        progress: Callable[[int], None] | None = None,
    ) -> Path:
        """Stream/write a download to *dest_path* with optional progress callback."""
        dest_path = Path(dest_path)
        dest_path.parent.mkdir(parents=True, exist_ok=True)

        if self._backend == "httpx":
            async with self._client.stream("GET", url) as response:
                response.raise_for_status()
                self._cookie_store.sync_from_set_cookie_headers(
                    str(getattr(response, "url", url)), response.headers
                )
                with dest_path.open("wb") as fh:
                    async for chunk in response.aiter_bytes(chunk_size=8192):
                        fh.write(chunk)
                        if progress is not None:
                            progress(len(chunk))
            return dest_path

        response = await self.request("GET", url, timeout=self._timeout)
        content = response.content
        with dest_path.open("wb") as fh:
            for start in range(0, len(content), 8192):
                chunk = content[start : start + 8192]
                fh.write(chunk)
                if progress is not None:
                    progress(len(chunk))
        return dest_path

    async def close(self) -> None:
        if self._backend == "httpx":
            await self._client.aclose()
        else:
            await self._client.close()

    async def __aenter__(self) -> HTTPClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.close()


def make_http_client(
    base_url: str = "",
    headers: dict | None = None,
    timeout: float = 30.0,
    use_proxy: bool = False,
    source: str | None = None,
    **kwargs: Any,
) -> HTTPClient:
    """Create an HTTPClient, optionally routing requests through the configured proxy.

    Args:
        base_url: Optional base URL prefix for all requests.
        headers: Extra request headers merged with the default User-Agent.
        timeout: Request timeout in seconds.
        use_proxy: When True, the proxy URL is read from Config (via
            ``get_proxy_url(source=...)``).  When False (default) no proxy is used.
        source: Source name for per-source proxy selection (``use_proxy_for``).

    Returns:
        A configured :class:`HTTPClient` instance.
    """
    proxy_url: str | None = None
    if use_proxy:
        from stlhunt.config import get_config

        proxy_url = get_config().get_proxy_url(for_source=source)
    return HTTPClient(
        base_url=base_url,
        headers=headers,
        timeout=timeout,
        proxy_url=proxy_url,
        **kwargs,
    )
