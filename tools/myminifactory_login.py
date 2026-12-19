#!/usr/bin/env python3
"""Headless MyMiniFactory login helper for stlhunt website-session access.

MyMiniFactory API v2 accepts either a legacy API key or OAuth credentials; its
website also exposes a search/detail/download API that works with a logged-in
session cookie.  This helper launches Camoufox **strictly headlessly**, logs in
with email/username + password from flags, environment variables, or a
1Password item, validates the session against the website, writes a compact
storage state atomically with mode 0600, and imports the cookies into stlhunt's
unified cookie store (``~/.config/stlhunt/cookies.json``) plus the
``mmf_session_cookie`` config slot so ``stlhunt search --source mmf`` uses the
website fallback.

Credentials can come from --email/--password (or --username/--password),
STLHUNT_MMF_EMAIL / STLHUNT_MMF_PASSWORD, or --op-item/--vault. Secrets are
never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

LOGIN_URL = "https://www.myminifactory.com/login"
PROFILE_URL = "https://www.myminifactory.com/settings/profile"
SEARCH_URL = "https://www.myminifactory.com/api/search"
MMF_DOMAIN = "myminifactory.com"


class MyMiniFactoryLoginError(RuntimeError):
    """Actionable MyMiniFactory login/session refresh failure."""


class MyMiniFactoryStateError(ValueError):
    """Captured storage state is missing required MyMiniFactory cookies."""


def _is_mmf_domain(domain: str) -> bool:
    normalized = (domain or "").strip().lower().lstrip(".")
    return normalized == MMF_DOMAIN or normalized.endswith("." + MMF_DOMAIN)


def _is_expired_cookie(cookie: dict[str, Any], now: float) -> bool:
    expires = cookie.get("expires")
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return False
    return expires > 0 and expires <= now


def normalize_storage_state(state: object, *, now: float | None = None) -> dict[str, Any]:
    """Return a MyMiniFactory-only storage_state dict with deduped cookies."""
    if not isinstance(state, dict):
        raise MyMiniFactoryStateError("storage_state must be a JSON object with a 'cookies' list")
    raw_cookies = state.get("cookies")
    if not isinstance(raw_cookies, list):
        raise MyMiniFactoryStateError("storage_state has no 'cookies' list")
    current = time.time() if now is None else now
    normalized: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in raw_cookies:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        domain = str(raw.get("domain") or "").strip()
        value = raw.get("value")
        if not name or value is None or not _is_mmf_domain(domain):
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
    return {"cookies": list(normalized.values()), "origins": []}


def _cookie_header(cookies: list[dict[str, Any]]) -> str:
    chosen: dict[str, tuple[int, str]] = {}
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "").strip()
        if not name:
            continue
        specificity = len(str(cookie.get("domain") or "").lstrip(".")) + len(
            str(cookie.get("path") or "/")
        )
        value = str(cookie.get("value") or "")
        if name not in chosen or specificity >= chosen[name][0]:
            chosen[name] = (specificity, value)
    return "; ".join(f"{name}={value}" for name, (_, value) in chosen.items())


def _atomic_write_state(path: Path, state: dict[str, Any]) -> None:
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
        raise MyMiniFactoryLoginError(
            "1Password CLI (`op`) is not installed. Provide --email/--password "
            "or set STLHUNT_MMF_EMAIL / STLHUNT_MMF_PASSWORD."
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise MyMiniFactoryLoginError("Timed out reading 1Password MyMiniFactory item") from exc
    except subprocess.CalledProcessError as exc:
        raise MyMiniFactoryLoginError(
            f"Failed to read 1Password item {op_item!r} (exit code {exc.returncode})"
        ) from exc
    try:
        item = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise MyMiniFactoryLoginError(
            "1Password returned invalid JSON for MyMiniFactory item"
        ) from exc
    fields = item.get("fields", []) if isinstance(item, dict) else []
    email = next(
        (
            f.get("value")
            for f in fields
            if isinstance(f, dict)
            and (str(f.get("label") or "").lower() == "email" or f.get("id") == "username")
            and isinstance(f.get("value"), str)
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
    return email or "", password or ""


def _credentials(args: argparse.Namespace) -> tuple[str, str]:
    email = (
        args.email
        or getattr(args, "username", None)
        or os.environ.get("STLHUNT_MMF_EMAIL")
        or os.environ.get("STLHUNT_MMF_USERNAME")
        or ""
    )
    password = args.password or os.environ.get("STLHUNT_MMF_PASSWORD") or ""
    if args.op_item and (not email or not password):
        op_email, op_password = _read_op_credentials(args.op_item, args.vault)
        email = email or op_email
        password = password or op_password
    if not email or not password:
        raise MyMiniFactoryLoginError(
            "Provide --email/--password, set STLHUNT_MMF_EMAIL/PASSWORD, "
            "or pass --op-item <uuid-or-title> --vault <vault>"
        )
    return email, password


def _validate_state(state: dict[str, Any]) -> None:
    import asyncio

    from stlhunt.http_client import HTTPClient
    from stlhunt.session_store import CookieStore

    cookies = state.get("cookies") or []
    if not cookies:
        raise MyMiniFactoryStateError("Captured MyMiniFactory state has no cookies")
    with tempfile.TemporaryDirectory(prefix="stlhunt-mmf-validate-") as tmp:
        state_path = Path(tmp) / "state.json"
        _atomic_write_state(state_path, state)
        store = CookieStore(Path(tmp) / "cookies.json")
        store.import_storage_state(
            state_path, persist=True, replace_domains=True, domains=(MMF_DOMAIN,)
        )

        async def _check() -> None:
            async with HTTPClient(cookie_store=store) as client:
                profile = await client.get_response(PROFILE_URL)
                if profile.status_code != 200 or "Account Settings" not in profile.text:
                    raise MyMiniFactoryLoginError(
                        "MyMiniFactory session validation failed (login not accepted)"
                    )
                search = await client.get_response(
                    SEARCH_URL,
                    params={"object": 1, "query": "gear", "sortBy": "relevance", "page": 1},
                )
                body = search.json()
                if not isinstance(body, dict) or not isinstance(body.get("objectResults"), list):
                    raise MyMiniFactoryLoginError(
                        "MyMiniFactory session validation returned an unexpected search response"
                    )

        try:
            asyncio.run(_check())
        except MyMiniFactoryLoginError:
            raise
        except Exception as exc:
            raise MyMiniFactoryLoginError(
                f"MyMiniFactory session validation failed: {type(exc).__name__}: {exc}"
            ) from exc


def _do_login(email: str, password: str, *, camoufox_cls: Any | None = None) -> dict[str, Any]:
    if camoufox_cls is None:
        try:
            from camoufox.sync_api import Camoufox

            camoufox_cls = Camoufox
        except ImportError as exc:  # pragma: no cover - optional dependency
            raise MyMiniFactoryLoginError(
                'camoufox is required for headless login. Install with: pip install -e ".[browser]"'
            ) from exc
    with camoufox_cls(headless=True, humanize=True) as browser:
        ctx = browser.new_context() if hasattr(browser, "new_context") else browser
        page = ctx.new_page()
        page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(1800)
        toggle = page.get_by_text("Login with Password", exact=False)
        if toggle.count():
            toggle.first.click(force=True, timeout=10000)
            page.wait_for_timeout(700)
        page.locator("input[name=username]:visible").first.fill(email)
        page.locator("input[name=password]:visible").first.fill(password)
        submit = page.locator("form:has(input[name=password]) button[type=submit]")
        if submit.count():
            submit.first.click(timeout=10000)
        else:
            page.locator("input[name=password]:visible").first.press("Enter")
        page.wait_for_timeout(7000)
        if "/login" in page.url:
            raise MyMiniFactoryLoginError(
                "MyMiniFactory login did not complete (check email/password or bot challenge)"
            )
        raw_state = ctx.storage_state()
    state = normalize_storage_state(raw_state)
    if not any(c["name"] in {"REMEMBERME", "PHPSESSID"} for c in state["cookies"]):
        raise MyMiniFactoryStateError("Captured MyMiniFactory state is missing session cookies")
    return state


def run_login(args: argparse.Namespace, *, camoufox_cls: Any | None = None) -> int:
    email, password = _credentials(args)
    state = _do_login(email, password, camoufox_cls=camoufox_cls)
    _validate_state(state)
    out_path = Path(args.out).expanduser()
    _atomic_write_state(out_path, state)
    if not args.no_import:
        from stlhunt.config import get_config
        from stlhunt.session_store import CookieStore

        store = CookieStore()
        count = store.import_storage_state(
            out_path, persist=True, replace_domains=True, domains=(MMF_DOMAIN,)
        )
        header = _cookie_header(state["cookies"])
        cfg = get_config()
        cfg.set("mmf_session_cookie", header)
        cfg.save()
        print(f"Saved validated MyMiniFactory session state to {out_path} (mode 0600).")
        print(
            f"Imported {count} MyMiniFactory cookies into ~/.config/stlhunt/cookies.json "
            "and updated mmf_session_cookie."
        )
    else:
        print(f"Saved validated MyMiniFactory session state to {out_path} (mode 0600).")
        print(f"Now run: stlhunt auth import-state mmf {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(Path.home() / ".config" / "stlhunt" / "myminifactory_state.json"),
        help="Output storage_state JSON path (written atomically, mode 0600)",
    )
    parser.add_argument("--email", "--username", dest="email", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument(
        "--op-item",
        default=None,
        help="1Password item UUID/name holding MyMiniFactory login",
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
    except (MyMiniFactoryLoginError, MyMiniFactoryStateError) as exc:
        print(f"MyMiniFactory login failed: {exc}", file=sys.stderr)
        return 1
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - browser/runtime failure path
        print(
            f"MyMiniFactory login failed: {type(exc).__name__}: {exc}. "
            "Ensure Camoufox headless dependencies are installed and retry.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
