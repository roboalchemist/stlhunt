#!/usr/bin/env python3
"""Headless Thingiverse login helper for stlhunt session refresh.

Thingiverse's current website API (``/api/v2``) authenticates requests with a
short-lived JWT stored in browser localStorage (``tv_access_token``) plus the
website session cookies.  This helper launches Camoufox **strictly headlessly**
(never a headed window), logs in with credentials from flags, environment
variables, or a 1Password item, extracts the JWT and Thingiverse-only cookies,
validates them against the live v2 search API, and writes a compact storage
state file atomically with mode 0600.

By default it also imports the validated cookies into stlhunt's unified cookie
store (``~/.config/stlhunt/cookies.json``) and saves the JWT as the
``thingiverse_token`` config value so ``stlhunt search --source thingiverse``
and ``get`` use the refresh session immediately.  Use ``--no-import`` to only
write the state file; import later with
``stlhunt auth import-state thingiverse <state>``.

Credentials can come from --email/--password, environment variables
STLHUNT_THINGIVERSE_EMAIL / STLHUNT_THINGIVERSE_PASSWORD, or a 1Password item
(--op-item <uuid-or-title> --vault <vault>).  Secrets are never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path
from typing import Any

LOGIN_URL = "https://www.thingiverse.com/login"
SEARCH_URL = "https://www.thingiverse.com/search?q=gear&type=things"
V2_SEARCH_URL = "https://www.thingiverse.com/api/v2/search/things"
THINGIVERSE_DOMAIN = "thingiverse.com"


class ThingiverseLoginError(RuntimeError):
    """Actionable Thingiverse login/session refresh failure."""


class ThingiverseStateError(ValueError):
    """Captured browser storage state is missing required Thingiverse auth."""


# ---------------------------------------------------------------------------
# Token / storage-state helpers (testable without a browser)
# ---------------------------------------------------------------------------


def _is_thingiverse_domain(domain: str) -> bool:
    normalized = (domain or "").strip().lower().lstrip(".")
    return normalized == THINGIVERSE_DOMAIN or normalized.endswith("." + THINGIVERSE_DOMAIN)


def parse_tv_token_value(raw: Any) -> str | None:
    """Parse a ``localStorage.tv_access_token`` value into its JWT string."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    value: Any = raw.strip()
    try:
        parsed = json.loads(value)
    except (ValueError, TypeError):
        parsed = None
    if isinstance(parsed, dict):
        value = parsed.get("data")
    if isinstance(value, str) and value.count(".") == 2 and len(value) > 80:
        return value
    return None


def extract_token_from_storage_state(state: Any) -> str | None:
    """Extract the Thingiverse JWT from a storage_state dict's origins."""
    if not isinstance(state, dict):
        return None
    origins = state.get("origins")
    if not isinstance(origins, list):
        return None
    for origin in origins:
        if not isinstance(origin, dict):
            continue
        origin_url = str(origin.get("origin") or "").lower()
        if "thingiverse.com" not in origin_url:
            continue
        for item in origin.get("localStorage") or []:
            if not isinstance(item, dict) or item.get("name") != "tv_access_token":
                continue
            token = parse_tv_token_value(item.get("value"))
            if token:
                return token
    return None


def _is_expired_cookie(cookie: dict[str, Any], now: float) -> bool:
    expires = cookie.get("expires")
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return False
    return expires > 0 and expires <= now


def normalize_storage_state(state: object, *, now: float | None = None) -> dict[str, Any]:
    """Return a Thingiverse-only storage_state dict with no unrelated cookies."""
    if not isinstance(state, dict):
        raise ThingiverseStateError("storage_state must be a JSON object with a 'cookies' list")
    raw_cookies = state.get("cookies")
    if not isinstance(raw_cookies, list):
        raise ThingiverseStateError("storage_state has no 'cookies' list")

    current = time.time() if now is None else now
    normalized: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in raw_cookies:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        domain = str(raw.get("domain") or "").strip()
        value = raw.get("value")
        if not name or value is None or not _is_thingiverse_domain(domain):
            continue
        if _is_expired_cookie(raw, current):
            continue
        entry = dict(raw)
        entry["name"] = name
        entry["value"] = str(value)
        entry["domain"] = domain
        entry["path"] = str(raw.get("path") or "/")
        if "secure" in raw:
            entry["secure"] = bool(raw["secure"])
        expires = raw.get("expires")
        if isinstance(expires, bool) or not isinstance(expires, (int, float)):
            entry.pop("expires", None)
        normalized[(name, entry["path"], domain)] = entry

    origins: list[dict[str, Any]] = []
    raw_origins = state.get("origins")
    if isinstance(raw_origins, list):
        for origin in raw_origins:
            if not isinstance(origin, dict):
                continue
            origin_url = str(origin.get("origin") or "")
            host = urllib.parse.urlsplit(origin_url).hostname or ""
            if not _is_thingiverse_domain(host):
                continue
            storage = []
            for item in origin.get("localStorage") or []:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                value = item.get("value")
                if name in {"tv_access_token", "tv_refresh_token"} and isinstance(value, str):
                    storage.append({"name": name, "value": value})
            origins.append({"origin": origin_url, "localStorage": storage})

    return {"cookies": list(normalized.values()), "origins": origins}


def _atomic_write_state(path: Path, state: dict[str, Any]) -> None:
    """Atomically write JSON state with mode 0600, cleaning temp files on error."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        path.parent.chmod(0o700)
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        try:
            os.fchmod(fd, 0o600)
        except (AttributeError, OSError):
            pass
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _read_op_credentials(op_item: str, vault: str) -> tuple[str, str]:
    """Read Thingiverse email/username and password from a 1Password item."""
    try:
        proc = subprocess.run(
            [
                "op",
                "item",
                "get",
                op_item,
                "--vault",
                vault,
                "--format",
                "json",
                "--reveal",
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
    except FileNotFoundError as exc:
        raise ThingiverseLoginError(
            "1Password CLI (`op`) is not installed. Provide --email/--password "
            "or set STLHUNT_THINGIVERSE_EMAIL / STLHUNT_THINGIVERSE_PASSWORD."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ThingiverseLoginError("Timed out reading 1Password Thingiverse item") from exc
    except subprocess.CalledProcessError as exc:
        raise ThingiverseLoginError(
            f"Failed to read 1Password item {op_item!r} (exit code {exc.returncode})"
        ) from exc
    try:
        item = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise ThingiverseLoginError("1Password returned invalid JSON for Thingiverse item") from exc
    fields = item.get("fields", []) if isinstance(item, dict) else []
    email = next(
        (
            f.get("value")
            for f in fields
            if isinstance(f, dict)
            and (str(f.get("label") or "").lower() == "email")
            and isinstance(f.get("value"), str)
        ),
        None,
    )
    username = next(
        (
            f.get("value")
            for f in fields
            if isinstance(f, dict) and f.get("id") == "username" and isinstance(f.get("value"), str)
        ),
        None,
    )
    password = next(
        (
            f.get("value")
            for f in fields
            if isinstance(f, dict)
            and (f.get("id") == "password" or str(f.get("label") or "").lower() == "password")
            and isinstance(f.get("value"), str)
        ),
        None,
    )
    return email or username or "", password or ""


def _credentials(args: argparse.Namespace) -> tuple[str, str]:
    email = args.email or os.environ.get("STLHUNT_THINGIVERSE_EMAIL") or ""
    password = args.password or os.environ.get("STLHUNT_THINGIVERSE_PASSWORD") or ""
    if args.op_item and (not email or not password):
        op_email, op_password = _read_op_credentials(args.op_item, args.vault)
        email = email or op_email
        password = password or op_password
    if not email or not password:
        raise ThingiverseLoginError(
            "Provide --email/--password, set STLHUNT_THINGIVERSE_EMAIL/PASSWORD, "
            "or pass --op-item <uuid-or-title> --vault <vault>"
        )
    return email, password


def _validate_state(state: dict[str, Any], token: str) -> None:
    """Validate cookies + JWT against the live Thingiverse v2 API."""
    import asyncio

    from stlhunt.http_client import HTTPClient
    from stlhunt.session_store import CookieStore

    with tempfile.TemporaryDirectory(prefix="stlhunt-thingiverse-validate-") as tmp:
        state_path = Path(tmp) / "state.json"
        _atomic_write_state(state_path, state)
        store = CookieStore(Path(tmp) / "cookies.json")
        store.import_storage_state(
            state_path, persist=True, replace_domains=True, domains=(THINGIVERSE_DOMAIN,)
        )

        async def _check() -> int:
            headers = {
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Referer": "https://www.thingiverse.com/",
            }
            async with HTTPClient(cookie_store=store, headers=headers) as client:
                response = await client.get_response(
                    V2_SEARCH_URL,
                    params={"term": "gear", "page": 1, "per_page": 1, "sort": "relevant"},
                )
                body = response.json()
                if not isinstance(body, dict) or not isinstance(body.get("hits"), list):
                    raise ThingiverseLoginError(
                        "Thingiverse session validation returned an unexpected response"
                    )
                return len(body["hits"])

        try:
            asyncio.run(_check())
        except ThingiverseLoginError:
            raise
        except Exception as exc:
            raise ThingiverseLoginError(
                f"Thingiverse session validation failed: {type(exc).__name__}: {exc}"
            ) from exc


def _build_state_from_context(ctx: Any, page: Any) -> dict[str, Any]:
    """Capture cookies + Thingiverse localStorage entries from the browser."""
    raw = ctx.storage_state()
    if not isinstance(raw, dict):
        raw = {"cookies": [], "origins": []}
    access_raw = page.evaluate("() => localStorage.getItem('tv_access_token')")
    refresh_raw = page.evaluate("() => localStorage.getItem('tv_refresh_token')")
    if not isinstance(access_raw, str) or not access_raw:
        raise ThingiverseLoginError(
            "Login did not yield a Thingiverse session token (tv_access_token missing)"
        )
    origins = [o for o in raw.get("origins", []) if isinstance(o, dict)]
    target = "https://www.thingiverse.com"
    existing = next((o for o in origins if o.get("origin") == target), None)
    local_items = [
        {"name": "tv_access_token", "value": access_raw},
    ]
    if isinstance(refresh_raw, str) and refresh_raw:
        local_items.append({"name": "tv_refresh_token", "value": refresh_raw})
    if existing is None:
        origins.append({"origin": target, "localStorage": local_items})
    else:
        existing["localStorage"] = local_items
    raw["origins"] = origins
    return raw


def _do_login(email: str, password: str, *, camoufox_cls: Any | None = None) -> dict[str, Any]:
    """Run strictly headless Thingiverse login and return normalized state."""
    if camoufox_cls is None:
        try:
            from camoufox.sync_api import Camoufox

            camoufox_cls = Camoufox
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise ThingiverseLoginError(
                'camoufox is required for headless login. Install with: pip install -e ".[browser]"'
            ) from exc
    with camoufox_cls(headless=True, humanize=True) as browser:
        ctx = browser.new_context() if hasattr(browser, "new_context") else browser
        page = ctx.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1000)
        toggle = page.get_by_text("Use email & password", exact=False)
        if toggle.count():
            toggle.first.click(force=True, timeout=10000)
        page.wait_for_timeout(700)
        page.locator("input[name=username]").fill(email)
        page.locator("input[name=current-password]").fill(password)
        login_btn = page.get_by_role("button", name="Log in")
        if login_btn.count():
            login_btn.first.click(timeout=10000)
        else:
            page.locator("input[name=current-password]").press("Enter")
        page.wait_for_timeout(5000)
        if "membership" in page.url:
            skip = page.get_by_text("Skip", exact=True)
            if skip.count():
                skip.first.click(timeout=5000)
                page.wait_for_timeout(1500)
        page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_function(
                "() => localStorage.getItem('tv_access_token') !== null",
                timeout=20000,
            )
        except Exception as exc:
            raise ThingiverseLoginError(
                "Thingiverse login did not complete or session token did not appear"
            ) from exc
        page.wait_for_timeout(1500)
        raw_state = _build_state_from_context(ctx, page)
    state = normalize_storage_state(raw_state)
    token = extract_token_from_storage_state(state)
    if not token:
        raise ThingiverseStateError(
            "Captured Thingiverse state is missing a valid tv_access_token JWT"
        )
    return state


def run_login(args: argparse.Namespace, *, camoufox_cls: Any | None = None) -> int:
    """Run headless login, validate, save atomically, and optionally import."""
    email, password = _credentials(args)
    state = _do_login(email, password, camoufox_cls=camoufox_cls)
    token = extract_token_from_storage_state(state)
    if not token:
        raise ThingiverseLoginError("Thingiverse session token missing after login")
    _validate_state(state, token)
    out_path = Path(args.out).expanduser()
    _atomic_write_state(out_path, state)

    if not args.no_import:
        from stlhunt.config import get_config
        from stlhunt.session_store import CookieStore

        store = CookieStore()
        count = store.import_storage_state(
            out_path, persist=True, replace_domains=True, domains=(THINGIVERSE_DOMAIN,)
        )
        cfg = get_config()
        cfg.set("thingiverse_token", token)
        cfg.save()
        print(f"Saved validated Thingiverse session state to {out_path} (mode 0600).")
        print(
            f"Imported {count} Thingiverse cookies into ~/.config/stlhunt/cookies.json "
            "and updated thingiverse_token."
        )
    else:
        print(f"Saved validated Thingiverse session state to {out_path} (mode 0600).")
        print(f"Now run: stlhunt auth import-state thingiverse {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(Path.home() / ".config" / "stlhunt" / "thingiverse_state.json"),
        help="Output storage_state JSON path (written atomically, mode 0600)",
    )
    parser.add_argument("--email", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument(
        "--op-item",
        default=None,
        help="1Password item UUID/name holding Thingiverse login",
    )
    parser.add_argument("--vault", default=os.environ.get("STLHUNT_OP_VAULT", "Private"))
    parser.add_argument(
        "--no-import",
        action="store_true",
        help="Only write the validated state file; do not update config/cookie store",
    )
    parser.add_argument("--headless", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    try:
        return run_login(args)
    except (ThingiverseLoginError, ThingiverseStateError) as exc:
        print(f"Thingiverse login failed: {exc}", file=sys.stderr)
        return 1
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - browser/runtime failure path
        print(
            f"Thingiverse login failed: {type(exc).__name__}: {exc}. "
            "Ensure Camoufox headless dependencies are installed and retry.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
