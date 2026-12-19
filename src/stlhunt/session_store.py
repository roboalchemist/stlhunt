"""Unified persistent cookie/session store for stlhunt.

All source adapters and HTTP requests share one cookie store stored under the
stlhunt config directory (``~/.config/stlhunt/cookies.json``), alongside the
config file and existing session-state files.  Cookies imported through
``stlhunt auth`` or refreshed by server responses are merged and persisted so
subsequent searches look like the same logged-in browser session.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import urllib.parse
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

try:  # pragma: no cover - platform dependent
    import fcntl
except ImportError:  # pragma: no cover - non-POSIX fallback
    fcntl = None  # type: ignore[assignment]

CookieKey = tuple[str, str, str]

_PATH_LOCKS: dict[str, threading.RLock] = {}
_PATH_LOCKS_GUARD = threading.Lock()


def _thread_lock_for(path: Path) -> threading.RLock:
    """Return a process-wide re-entrant lock keyed by the resolved path."""
    try:
        key = str(path.resolve())
    except OSError:
        key = os.path.abspath(str(path))
    with _PATH_LOCKS_GUARD:
        lock = _PATH_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _PATH_LOCKS[key] = lock
        return lock


@contextmanager
def _file_lock(path: Path) -> Iterator[None]:
    """Serialize cookie-store writes across threads and processes.

    Uses an in-process per-path re-entrant lock plus an advisory ``flock`` on a
    sibling ``.lock`` file when available.  Falls back to the in-process lock
    alone if the platform or filesystem does not support ``fcntl``.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    with _thread_lock_for(path):
        fd: int | None = None
        if fcntl is not None:
            lock_path = path.with_name(f"{path.name}.lock")
            try:
                fd = os.open(str(lock_path), os.O_CREAT | os.O_RDWR, 0o600)
                try:
                    os.fchmod(fd, 0o600)
                except OSError:
                    pass
                fcntl.flock(fd, fcntl.LOCK_EX)
            except OSError:
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    fd = None
        try:
            yield
        finally:
            if fd is not None:
                try:
                    fcntl.flock(fd, fcntl.LOCK_UN)
                except OSError:
                    pass
                try:
                    os.close(fd)
                except OSError:
                    pass


def _read_cookies_file(path: Path) -> dict[CookieKey, StoredCookie]:
    """Parse a cookie store file, ignoring missing or malformed files."""
    cookies: dict[CookieKey, StoredCookie] = {}
    if not path.exists():
        return cookies
    try:
        raw: Any = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return cookies
    items = raw.get("cookies", []) if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return cookies
    for item in items:
        if not isinstance(item, dict):
            continue
        try:
            name = str(item["name"])
            value = str(item["value"])
            domain = str(item.get("domain") or "")
        except KeyError:
            continue
        expires = item.get("expires")
        expires_val = float(expires) if isinstance(expires, (int, float)) and expires > 0 else None
        cookie = StoredCookie(
            name=name,
            value=value,
            domain=domain,
            path=str(item.get("path") or "/"),
            secure=bool(item.get("secure")),
            expires=expires_val,
        )
        cookies[(name, cookie.path, cookie.domain)] = cookie
    return cookies


def _atomic_write_text(path: Path, text: str) -> None:
    """Atomically write *text* to *path* via a unique 0600 temp file + replace."""
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:
        parent.chmod(0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    fd_owned = False
    try:
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
        fh = os.fdopen(fd, "w", encoding="utf-8")
        fd_owned = True
        with fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if not fd_owned:
            try:
                os.close(fd)
            except OSError:
                pass
        try:
            tmp_path.unlink()
        except OSError:
            pass
        raise
    # Best-effort directory fsync so the rename survives a crash.
    try:
        dir_fd = os.open(str(parent), os.O_RDONLY)
    except OSError:
        return
    try:
        try:
            os.fsync(dir_fd)
        except OSError:
            pass
    finally:
        os.close(dir_fd)


def _domains_related(first: str, second: str) -> bool:
    """Return True when two cookie domains are equal or parent/child scoped."""
    a = (first or "").strip().lower().lstrip(".")
    b = (second or "").strip().lower().lstrip(".")
    if not a or not b:
        return a == b
    return a == b or a.endswith("." + b) or b.endswith("." + a)


def _domain_matches(domain: str, allowed: str) -> bool:
    """Return True when *domain* equals or is a subdomain of *allowed*."""
    candidate = (domain or "").strip().lower().lstrip(".")
    base = (allowed or "").strip().lower().lstrip(".")
    return bool(candidate and base) and (candidate == base or candidate.endswith("." + base))


@dataclass
class StoredCookie:
    """One persisted browser cookie."""

    name: str
    value: str
    domain: str
    path: str = "/"
    secure: bool = False
    expires: float | None = None


class CookieStore:
    """JSON-backed unified cookie jar shared across all sources."""

    def __init__(self, path: Path | None = None) -> None:
        if path is None:
            from stlhunt.config import Config

            path = Config.config_path().parent / "cookies.json"
        self.path = Path(path)
        self._lock = threading.RLock()
        self._cookies: dict[tuple[str, str, str], StoredCookie] = {}
        self._dirty: set[tuple[str, str, str]] = set()
        self._removed: set[tuple[str, str, str]] = set()
        self.load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def load(self) -> None:
        """Load persisted cookies from disk (ignoring malformed files)."""
        with self._lock:
            self._cookies = _read_cookies_file(self.path)
            self._dirty.clear()
            self._removed.clear()

    def save(self) -> None:
        """Persist cookies to the unified store with user-only permissions.

        Writes are atomic and serialized across threads/processes.  Before
        writing, the on-disk store is re-read and this instance's pending
        additions/replacements/removals are merged into it so concurrent
        writers do not clobber each other's cookies.
        """
        with self._lock, _file_lock(self.path):
            merged = _read_cookies_file(self.path)
            for key in self._removed:
                merged.pop(key, None)
            for key in self._dirty:
                cookie = self._cookies.get(key)
                if cookie is None:
                    merged.pop(key, None)
                else:
                    merged[key] = cookie
            payload = {"version": 1, "cookies": [asdict(c) for c in merged.values()]}
            text = json.dumps(payload, indent=2) + "\n"
            _atomic_write_text(self.path, text)
            self._cookies = merged
            self._dirty.clear()
            self._removed.clear()

    # ------------------------------------------------------------------
    # Mutations / imports
    # ------------------------------------------------------------------

    def add(
        self,
        name: str,
        value: str,
        domain: str,
        *,
        path: str = "/",
        secure: bool = False,
        expires: float | None = None,
        persist: bool = False,
        replace_related: bool = False,
    ) -> None:
        """Add or replace a cookie; expired cookies are removed.

        When *replace_related* is true, older cookies with the same name on a
        parent/child domain (for example ``.traceparts.com`` when a new
        ``.www.traceparts.com`` cookie rotates in) are dropped so duplicate
        stale values are never sent alongside the refreshed cookie.
        """
        with self._lock:
            key = (name, path or "/", domain)
            if replace_related:
                for existing in list(self._cookies):
                    if existing == key:
                        continue
                    if (
                        existing[0] == name
                        and existing[1] == (path or "/")
                        and _domains_related(existing[2], domain)
                    ):
                        self._cookies.pop(existing, None)
                        self._dirty.discard(existing)
                        self._removed.add(existing)
            if expires is not None and expires > 0 and expires <= time.time():
                if self._cookies.pop(key, None) is not None:
                    self._dirty.discard(key)
                    self._removed.add(key)
                if persist:
                    self.save()
                return
            expires_val = float(expires) if expires is not None and expires > 0 else None
            self._cookies[key] = StoredCookie(
                name=name,
                value=value,
                domain=domain,
                path=path or "/",
                secure=secure,
                expires=expires_val,
            )
            self._removed.discard(key)
            self._dirty.add(key)
            if persist:
                self.save()

    def merge_cookie_header(
        self,
        domain: str,
        cookie_header: str | None,
        *,
        persist: bool = False,
        overwrite: bool = True,
    ) -> int:
        """Merge a ``name=value; ...`` Cookie header string into the store."""
        if not cookie_header:
            return 0
        with self._lock:
            count = 0
            for part in cookie_header.split(";"):
                name, sep, value = part.strip().partition("=")
                if not sep or not name:
                    continue
                clean_name = name.strip()
                if not overwrite and (
                    (clean_name, "/", domain) in self._cookies
                    or any(
                        key[0] == clean_name and _domains_related(key[2], domain)
                        for key in self._cookies
                    )
                ):
                    continue
                self.add(clean_name, value.strip(), domain, path="/")
                count += 1
            if persist and count:
                self.save()
            return count

    def remove_domain(self, domain: str) -> int:
        """Drop all cookies matching *domain* or its subdomains."""
        with self._lock:
            removed = 0
            for key in list(self._cookies):
                if _domain_matches(key[2], domain):
                    if self._cookies.pop(key, None) is not None:
                        self._dirty.discard(key)
                        self._removed.add(key)
                        removed += 1
            return removed

    def replace_cookie_header(
        self,
        domain: str,
        cookie_header: str | None,
        *,
        persist: bool = False,
    ) -> int:
        """Replace every cookie under *domain* with cookies from a header string.

        If *cookie_header* contains no parseable ``name=value`` pairs, existing
        cookies are left untouched.
        """
        if not cookie_header:
            return 0
        has_pair = any(
            "=" in part and part.split("=", 1)[0].strip() for part in cookie_header.split(";")
        )
        if not has_pair:
            return 0
        self.remove_domain(domain)
        count = self.merge_cookie_header(domain, cookie_header, persist=False)
        if persist:
            self.save()
        return count

    def import_storage_state(
        self,
        state_path: Path,
        *,
        persist: bool = False,
        overwrite: bool = True,
        replace_domains: bool = False,
        domains: Iterable[str] | None = None,
    ) -> int:
        """Import cookies from a Playwright/camoufox storage_state JSON file.

        When *replace_domains* is true, existing cookies under the domains
        present in the state file are dropped first so stale/duplicate cookies
        from an older session (for example a previous WAF token on a parent
        domain) cannot linger alongside the refreshed ones.

        Pass *domains* (for example ``("traceparts.com",)``) to import only
        cookies for those domains and avoid persisting unrelated third-party
        cookies from a browser state file.
        """
        try:
            raw = json.loads(Path(state_path).read_text())
        except (OSError, json.JSONDecodeError):
            return 0
        cookies = raw.get("cookies", []) if isinstance(raw, dict) else []
        with self._lock:
            if domains is not None:
                allowed = tuple(str(d) for d in domains)
                cookies = [
                    c
                    for c in cookies
                    if isinstance(c, dict)
                    and any(_domain_matches(str(c.get("domain") or ""), d) for d in allowed)
                ]
            if replace_domains:
                incoming_domains = {
                    str(c.get("domain") or "").lstrip(".").lower()
                    for c in cookies
                    if isinstance(c, dict) and c.get("domain")
                }
                if incoming_domains:
                    for key in list(self._cookies.keys()):
                        existing = key[2].lstrip(".").lower()
                        if any(
                            existing == dom
                            or existing.endswith("." + dom)
                            or dom.endswith("." + existing)
                            for dom in incoming_domains
                        ):
                            if self._cookies.pop(key, None) is not None:
                                self._dirty.discard(key)
                                self._removed.add(key)
            # Add broader domains first so a same-name cookie on a more specific
            # subdomain (for example .www.traceparts.com over .traceparts.com)
            # supersedes the stale broader entry.
            ordered = sorted(
                (c for c in cookies if isinstance(c, dict) and c.get("name")),
                key=lambda c: len(str(c.get("domain") or "").lstrip(".")),
            )
            count = 0
            for c in ordered:
                expires = c.get("expires")
                expires_val = (
                    float(expires)
                    if isinstance(expires, (int, float)) and expires not in (-1, 0) and expires > 0
                    else None
                )
                name = str(c["name"])
                domain = str(c.get("domain") or "")
                path = str(c.get("path") or "/")
                if not overwrite and (name, path, domain) in self._cookies:
                    continue
                self.add(
                    name,
                    str(c.get("value") or ""),
                    domain,
                    path=path,
                    secure=bool(c.get("secure")),
                    expires=expires_val,
                    replace_related=True,
                )
                count += 1
            if persist and count:
                self.save()
            return count

    def import_config(self, cfg: Any | None = None, *, persist: bool = False) -> int:
        """Seed the store from legacy config cookie fields and session files."""
        if cfg is None:
            try:
                from stlhunt.config import get_config

                cfg = get_config()
            except Exception:
                cfg = None
        with self._lock:
            count = 0
            if cfg is not None:
                headers = [
                    (".printables.com", getattr(cfg, "printables_session_cookie", None)),
                    (".makerworld.com", getattr(cfg, "makerworld_session_cookie", None)),
                    (".traceparts.com", getattr(cfg, "traceparts_session_cookie", None)),
                ]
                for domain, header in headers:
                    if isinstance(header, str) and header:
                        count += self.merge_cookie_header(domain, header, overwrite=False)
                grabcad = getattr(cfg, "grabcad_session_cookie", None)
                if isinstance(grabcad, str) and grabcad:
                    key = ("_grabcad_session", "/", ".grabcad.com")
                    if key not in self._cookies:
                        self.add("_grabcad_session", grabcad, ".grabcad.com")
                        count += 1

            # Merge persisted Playwright/camoufox session-state files that live
            # beside the unified cookie store.
            config_dir = self.path.parent
            for pattern in ("*-session.json",):
                for state_path in config_dir.glob(pattern):
                    count += self.import_storage_state(state_path, overwrite=False)
            if persist and count:
                self.save()
            return count

    # ------------------------------------------------------------------
    # Lookup / export
    # ------------------------------------------------------------------

    def header_for_url(self, url: str) -> str:
        """Build a Cookie header for *url* from matching stored cookies."""
        parsed = urllib.parse.urlsplit(url)
        host = (parsed.hostname or "").lower()
        request_path = parsed.path or "/"
        now = time.time()
        with self._lock:
            matched: list[StoredCookie] = []
            for cookie in self._cookies.values():
                if cookie.expires is not None and cookie.expires <= now:
                    continue
                domain = cookie.domain.lstrip(".").lower()
                if not domain:
                    continue
                if host != domain and not host.endswith("." + domain):
                    continue
                if request_path.startswith(cookie.path):
                    matched.append(cookie)
            matched.sort(key=lambda c: len(c.path), reverse=True)
            return "; ".join(f"{c.name}={c.value}" for c in matched)

    def cookies(self) -> list[StoredCookie]:
        """Return a copy of all stored cookies."""
        with self._lock:
            return list(self._cookies.values())

    def sync_from_curl_cookies(self, cookies: Any) -> int:
        """Merge cookies from a ``curl_cffi.requests.Cookies`` jar."""
        jar = getattr(cookies, "jar", None)
        if jar is None:
            return 0
        with self._lock:
            count = 0
            for cookie in jar:
                expires = getattr(cookie, "expires", None)
                expires_val = (
                    float(expires) if isinstance(expires, (int, float)) and expires > 0 else None
                )
                self.add(
                    str(cookie.name),
                    str(cookie.value or ""),
                    str(cookie.domain or ""),
                    path=str(cookie.path or "/"),
                    secure=bool(getattr(cookie, "secure", False)),
                    expires=expires_val,
                    replace_related=True,
                )
                count += 1
            if count:
                self.save()
            return count

    def sync_from_set_cookie_headers(self, url: str, headers: Any) -> int:
        """Merge Set-Cookie response headers (httpx-compatible) for *url*."""
        parsed = urllib.parse.urlsplit(url)
        default_domain = (parsed.hostname or "").lower()
        raw_headers: list[str] = []
        if hasattr(headers, "get_list"):
            try:
                raw_headers = list(headers.get_list("set-cookie"))
            except Exception:
                raw_headers = []
        if not raw_headers and hasattr(headers, "get"):
            single = headers.get("set-cookie")
            if single:
                raw_headers = [single]
        with self._lock:
            count = 0
            for header in raw_headers:
                parts = [p.strip() for p in str(header).split(";")]
                if not parts or "=" not in parts[0]:
                    continue
                name, _, value = parts[0].partition("=")
                domain = default_domain
                path = "/"
                secure = False
                expires: float | None = None
                max_age: float | None = None
                for attr in parts[1:]:
                    key, sep, val = attr.partition("=")
                    k = key.strip().lower()
                    v = val.strip()
                    if k == "domain" and sep:
                        domain = v
                    elif k == "path" and sep:
                        path = v
                    elif k == "secure":
                        secure = True
                    elif k == "max-age" and sep:
                        try:
                            max_age = time.time() + float(v)
                        except ValueError:
                            pass
                    elif k == "expires" and sep:
                        try:
                            from email.utils import parsedate_to_datetime

                            expires = parsedate_to_datetime(v).timestamp()
                        except Exception:
                            pass
                self.add(
                    name.strip(),
                    value.strip(),
                    domain,
                    path=path,
                    secure=secure,
                    expires=max_age if max_age is not None else expires,
                    replace_related=True,
                )
                count += 1
            if count:
                self.save()
            return count
