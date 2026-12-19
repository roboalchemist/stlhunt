#!/usr/bin/env python3
"""Headless TraceParts login helper for stlhunt session refresh.

TraceParts gates login and catalog pages with AWS WAF + MTCaptcha.  This
helper launches Camoufox in **headless-only** mode (never a headed window),
waits for WAF/MTCaptcha checkpoints and network activity to settle, verifies
that the resulting storage state contains an authenticated TraceParts session
(``apollo_auth``) and AWS WAF token (``aws-waf-token``), then writes the state
atomically with mode 0600.

By default it also imports the validated state into stlhunt's unified cookie
store (``~/.config/stlhunt/cookies.json``) and the ``traceparts_session_cookie``
config slot, so a refreshed session survives cookie rotation without a second
manual step.  Use ``--no-import`` to only write the state file and print the
``stlhunt auth import-state traceparts <state>`` command.

Credentials can come from --email/--password, environment variables
STLHUNT_TRACEPARTS_EMAIL / STLHUNT_TRACEPARTS_PASSWORD, or a 1Password item
(--op-item <uuid> --vault <vault>). Secrets are never printed.

If a TraceParts MTCaptcha challenge cannot settle headlessly, the helper exits
with an error and leaves any existing state file untouched.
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

SIGN_IN_URL = "https://www.traceparts.com/en/sign-in"
HOME_URL = "https://www.traceparts.com/en"
SEARCH_URL = f"{HOME_URL}/search?Keywords=thrust+washer"
TRACEPARTS_DOMAIN = "traceparts.com"
AUTH_COOKIE_NAME = "apollo_auth"
WAF_COOKIE_NAME = "aws-waf-token"


class TracePartsLoginError(RuntimeError):
    """Actionable TraceParts login/session refresh failure."""


class TracePartsStateError(ValueError):
    """Captured browser storage state is missing required TraceParts cookies."""


# ---------------------------------------------------------------------------
# Storage-state validation / normalization / atomic persistence
# ---------------------------------------------------------------------------


def _is_traceparts_domain(domain: str) -> bool:
    normalized = (domain or "").strip().lower().lstrip(".")
    return normalized == TRACEPARTS_DOMAIN or normalized.endswith("." + TRACEPARTS_DOMAIN)


def _is_expired_cookie(cookie: dict[str, Any], now: float) -> bool:
    expires = cookie.get("expires")
    if isinstance(expires, bool) or not isinstance(expires, (int, float)):
        return False
    return expires > 0 and expires <= now


def normalize_storage_state(state: object, *, now: float | None = None) -> dict[str, Any]:
    """Return a TraceParts-only, deterministic storage_state dict.

    Unrelated-domain and expired cookies are dropped so the saved state file
    contains only the cookies stlhunt needs (never third-party secrets).
    """
    if not isinstance(state, dict):
        raise TracePartsStateError("storage_state must be a JSON object with a 'cookies' list")
    raw_cookies = state.get("cookies")
    if not isinstance(raw_cookies, list):
        raise TracePartsStateError("storage_state has no 'cookies' list")

    current = time.time() if now is None else now
    normalized: dict[tuple[str, str, str], dict[str, Any]] = {}
    for raw in raw_cookies:
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip()
        domain = str(raw.get("domain") or "").strip()
        value = raw.get("value")
        if not name or value is None or not _is_traceparts_domain(domain):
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
            if _is_traceparts_domain(host):
                origins.append(origin)

    return {"cookies": list(normalized.values()), "origins": origins}


def validate_storage_state(
    state: object,
    *,
    require_waf: bool = True,
    now: float | None = None,
) -> dict[str, Any]:
    """Validate that *state* represents an authenticated TraceParts session.

    Returns the normalized state dict. Raises :class:`TracePartsStateError`
    with safe, actionable messages (no cookie values) when the login did not
    complete or the WAF/MTCaptcha checkpoint never settled.
    """
    normalized = normalize_storage_state(state, now=now)
    cookies = normalized["cookies"]
    issues: list[str] = []
    if not cookies:
        issues.append("no non-expired traceparts.com cookies were captured")
    values_by_name = {c["name"]: c["value"] for c in cookies if c.get("value")}
    if not values_by_name.get(AUTH_COOKIE_NAME):
        issues.append(
            f"authenticated session cookie {AUTH_COOKIE_NAME!r} is missing or expired "
            "(login did not complete)"
        )
    if require_waf and not values_by_name.get(WAF_COOKIE_NAME):
        issues.append(
            f"AWS WAF cookie {WAF_COOKIE_NAME!r} is missing or expired "
            "(WAF/MTCaptcha checkpoint may not have settled)"
        )
    if issues:
        raise TracePartsStateError("; ".join(issues))
    return normalized


def build_cookie_header(cookies: list[dict[str, Any]]) -> str:
    """Build a deduplicated Cookie header from normalized cookie entries.

    When the same cookie name appears on multiple TraceParts domains, the most
    specific domain (for example ``www.traceparts.com`` over ``.traceparts.com``)
    wins while preserving first-seen ordering.
    """
    chosen: dict[str, tuple[int, str]] = {}
    for cookie in cookies:
        name = str(cookie.get("name") or "").strip()
        if not name:
            continue
        value = str(cookie.get("value") or "")
        domain = str(cookie.get("domain") or "").lstrip(".").lower()
        path = str(cookie.get("path") or "/")
        specificity = len(domain) + len(path)
        if name not in chosen or specificity >= chosen[name][0]:
            chosen[name] = (specificity, value)
    return "; ".join(f"{name}={value}" for name, (_, value) in chosen.items())


def save_storage_state_atomic(
    state: object,
    out_path: Path | str,
    *,
    require_waf: bool = True,
    now: float | None = None,
) -> Path:
    """Validate *state* then atomically write it to *out_path* with mode 0600.

    The old file is only replaced after the temp file has been fully written
    and fsynced; validation or write failures leave any existing file intact.
    """
    normalized = validate_storage_state(state, require_waf=require_waf, now=now)
    path = Path(out_path).expanduser()
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:
        parent.chmod(0o700)
    except OSError:
        pass

    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            fd = -1
            json.dump(normalized, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        try:
            path.chmod(0o600)
        except OSError:
            pass
    except BaseException:
        if fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass
        tmp_path.unlink(missing_ok=True)
        raise
    return path


def import_traceparts_state(state_path: Path | str) -> int:
    """Import a validated TraceParts state file into stlhunt's unified store.

    Updates ``~/.config/stlhunt/cookies.json`` (replacing stale TraceParts
    domain cookies so rotated WAF/session cookies cannot linger) and the
    ``traceparts_session_cookie`` config slot. Returns the cookie count.
    """
    _ensure_stlhunt_importable()
    from stlhunt.config import Config
    from stlhunt.session_store import CookieStore

    path = Path(state_path).expanduser()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise TracePartsLoginError(f"Cannot read TraceParts state file at {path}: {exc}") from exc
    normalized = validate_storage_state(raw)
    header = build_cookie_header(normalized["cookies"])
    store = CookieStore()
    count = store.import_storage_state(
        path,
        persist=True,
        replace_domains=True,
        domains=(TRACEPARTS_DOMAIN,),
    )
    if count <= 0:
        raise TracePartsLoginError("State file contained no TraceParts cookies to import")
    cfg = Config.load()
    cfg.traceparts_session_cookie = header
    cfg.save()
    return count


def _ensure_stlhunt_importable() -> None:
    """Allow running this script from a repo checkout without installing stlhunt."""
    try:
        import stlhunt  # noqa: F401
    except ModuleNotFoundError:
        repo_src = Path(__file__).resolve().parent.parent / "src"
        if (repo_src / "stlhunt").is_dir():
            sys.path.insert(0, str(repo_src))
        else:
            raise TracePartsLoginError(
                "stlhunt is not importable. Install it with `pip install -e .` or "
                "run `stlhunt auth import-state traceparts <state>` manually."
            ) from None


# ---------------------------------------------------------------------------
# Wait / challenge helpers (mock-friendly, strictly headless)
# ---------------------------------------------------------------------------


def _pause(page: Any, milliseconds: float, sleep: Any = time.sleep) -> None:
    try:
        waiter = getattr(page, "wait_for_timeout", None)
        if callable(waiter):
            waiter(milliseconds)
            return
    except Exception:
        pass
    sleep(milliseconds / 1000.0)


def _is_challenge(page: Any) -> bool:
    """Return True when the page is an AWS WAF/MTCaptcha checkpoint."""
    try:
        title = str(page.title() or "").strip()
        url = str(getattr(page, "url", "") or "")
    except Exception:
        return True
    if title == "CheckPoint" or "AreYouHuman" in url or "/checkpoint" in url.lower():
        return True
    try:
        content = str(page.content() or "")[:4000]
    except Exception:
        content = ""
    if "Please correctly complete the captcha" in content:
        return True
    return "<title>CheckPoint</title>" in content


# Backwards-compatible private alias.
_is_challenge_page = _is_challenge


def wait_out_challenge(
    page: Any,
    timeout: float = 120.0,
    poll_ms: float = 1500.0,
    *,
    clock: Any = time.monotonic,
    sleep: Any = time.sleep,
) -> None:
    """Wait for a WAF/MTCaptcha checkpoint to clear (never opens a window)."""
    if not _is_challenge(page):
        return
    print(
        "TraceParts MTCaptcha/AWS-WAF checkpoint detected; waiting headlessly "
        f"up to {int(timeout)}s for it to clear...",
        file=sys.stderr,
        flush=True,
    )
    deadline = clock() + max(0.0, timeout)
    if timeout <= 0:
        raise TracePartsLoginError(
            "TraceParts presented an MTCaptcha/AWS-WAF checkpoint that did not clear "
            "in headless mode. Wait a few minutes and retry from a clean session/IP, "
            "or import a fresh storage_state with "
            "`stlhunt auth import-state traceparts <state.json>`."
        )
    while clock() < deadline:
        _pause(page, poll_ms, sleep)
        if not _is_challenge(page):
            return
    raise TracePartsLoginError(
        "TraceParts MTCaptcha/AWS-WAF checkpoint did not clear headlessly within "
        f"{int(timeout)}s. This helper is headless-only and will not open a browser "
        "window; wait and retry from a clean session/IP, or import a fresh "
        "storage_state with `stlhunt auth import-state traceparts <state.json>`."
    )


def wait_for_settled_page(
    page: Any,
    *,
    challenge_timeout: float = 120.0,
    network_idle_timeout_ms: float = 15000.0,
    settle_ms: float = 1500.0,
    poll_ms: float = 1500.0,
) -> None:
    """Wait for checkpoints to clear, network idle, and a short cookie settle."""
    wait_out_challenge(page, timeout=challenge_timeout, poll_ms=poll_ms)
    try:
        page.wait_for_load_state("networkidle", timeout=network_idle_timeout_ms)
    except Exception:
        # Long-polling/analytics requests can prevent networkidle; re-check the
        # checkpoint below and still allow cookies a short settle window.
        pass
    wait_out_challenge(page, timeout=challenge_timeout, poll_ms=poll_ms)
    if settle_ms > 0:
        _pause(page, settle_ms)
    wait_out_challenge(page, timeout=challenge_timeout, poll_ms=poll_ms)


# Backwards-compatible private alias.
_wait_out_challenge = wait_out_challenge


def _is_signed_out(page: Any) -> bool:
    """Detect the sign-in form or visible sign-in link on a TraceParts page."""
    try:
        for selector in ("#signin-link", "#Email"):
            locator = page.locator(selector)
            if locator.count() and locator.is_visible():
                return True
    except Exception:
        return True
    return False


def wait_for_login_complete(
    page: Any,
    *,
    timeout: float = 45.0,
    poll_ms: float = 1000.0,
    clock: Any = time.monotonic,
    sleep: Any = time.sleep,
) -> None:
    """Wait until the sign-in form/link disappears and no challenge remains."""
    wait_out_challenge(page, timeout=timeout, poll_ms=poll_ms, clock=clock, sleep=sleep)
    deadline = clock() + max(0.0, timeout)
    while clock() < deadline:
        if _is_signed_out(page):
            _pause(page, poll_ms, sleep)
            continue
        if _is_challenge(page):
            wait_out_challenge(
                page,
                timeout=max(0.1, deadline - clock()),
                poll_ms=poll_ms,
                clock=clock,
                sleep=sleep,
            )
            continue
        return
    if _is_challenge(page):
        wait_out_challenge(page, timeout=0, clock=clock, sleep=sleep)
    raise TracePartsLoginError(
        "TraceParts login did not complete (still signed out). Check credentials "
        "and network access; if a MTCaptcha/WAF checkpoint persists, wait and retry "
        "headlessly from a clean session/IP."
    )


def collect_storage_state(ctx: Any) -> dict[str, Any]:
    """Read in-memory storage_state from a browser context without writing."""
    state = ctx.storage_state()
    if isinstance(state, dict):
        return state
    if isinstance(state, str):
        try:
            parsed = json.loads(state)
        except json.JSONDecodeError as exc:
            raise TracePartsLoginError("Browser returned an invalid storage_state string") from exc
        if isinstance(parsed, dict):
            return parsed
    raise TracePartsLoginError("Browser context did not return a storage_state dict")


def _dismiss_consent(page: Any) -> None:
    """Dismiss the Didomi cookie-consent overlay that blocks the sign-in form."""
    try:
        agree = page.locator("#didomi-notice-agree-button")
        if agree.count() and agree.is_visible():
            agree.click(timeout=5000)
            page.wait_for_timeout(500)
    except Exception:
        pass
    try:
        page.evaluate(
            """() => {
                const host = document.querySelector('#didomi-host');
                if (host) host.remove();
                document.body.style.overflow = '';
            }"""
        )
    except Exception:
        pass


def _load_camoufox() -> Any:
    """Lazily import Camoufox so helper utilities are testable offline."""
    try:
        from camoufox.sync_api import Camoufox
    except ImportError as exc:
        raise TracePartsLoginError(
            "camoufox is required for browser login: pip install camoufox "
            "(this helper is strictly headless and never opens a headed window)"
        ) from exc
    return Camoufox


def _credentials(args: argparse.Namespace) -> tuple[str, str]:
    email = args.email or os.environ.get("STLHUNT_TRACEPARTS_EMAIL")
    password = args.password or os.environ.get("STLHUNT_TRACEPARTS_PASSWORD")
    if args.op_item and (not email or not password):
        try:
            proc = subprocess.run(
                [
                    "op",
                    "item",
                    "get",
                    args.op_item,
                    "--vault",
                    args.vault,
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
            raise TracePartsLoginError(
                "1Password CLI (`op`) is not installed. Provide --email/--password "
                "or set STLHUNT_TRACEPARTS_EMAIL / STLHUNT_TRACEPARTS_PASSWORD."
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise TracePartsLoginError("Timed out reading 1Password item for TraceParts") from exc
        except subprocess.CalledProcessError as exc:
            raise TracePartsLoginError(
                f"Failed to read 1Password item {args.op_item!r} (exit code {exc.returncode})"
            ) from exc
        try:
            item = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise TracePartsLoginError(
                "1Password returned invalid JSON for TraceParts item"
            ) from exc
        fields = item.get("fields", []) if isinstance(item, dict) else []
        email = email or next(
            (f.get("value") for f in fields if isinstance(f, dict) and f.get("id") == "username"),
            None,
        )
        password = password or next(
            (f.get("value") for f in fields if isinstance(f, dict) and f.get("id") == "password"),
            None,
        )
    if not email or not password:
        raise TracePartsLoginError(
            "Provide --email/--password, set STLHUNT_TRACEPARTS_EMAIL/PASSWORD, "
            "or pass --op-item <uuid> --vault <vault>"
        )
    return email, password


def run_login(args: argparse.Namespace, *, camoufox_cls: Any | None = None) -> int:
    """Run the strictly headless login/refresh flow (raises on failure)."""
    email, password = _credentials(args)
    out_path = Path(args.out).expanduser()
    browser_cls = camoufox_cls or _load_camoufox()

    with browser_cls(headless=True, humanize=True) as browser:
        ctx = browser.new_context() if hasattr(browser, "new_context") else browser
        page = ctx.new_page()

        page.goto(SIGN_IN_URL, wait_until="domcontentloaded", timeout=60000)
        wait_for_settled_page(
            page,
            challenge_timeout=args.challenge_timeout,
            settle_ms=min(1000, args.settle_ms),
        )
        _dismiss_consent(page)

        try:
            has_signin_form = bool(page.locator("#Email").count())
        except Exception:
            has_signin_form = False
        if has_signin_form:
            page.fill("#Email", email)
            page.fill("#Password", password)
            _dismiss_consent(page)
            try:
                page.click("#signin-btn", timeout=15000)
            except Exception:
                page.evaluate("() => document.querySelector('#signin-btn')?.click()")
            wait_for_login_complete(page, timeout=args.login_timeout)

        wait_for_settled_page(
            page,
            challenge_timeout=args.challenge_timeout,
            settle_ms=args.settle_ms,
        )
        _dismiss_consent(page)
        if _is_signed_out(page):
            raise TracePartsLoginError(
                "TraceParts login did not complete (still signed out). Check credentials "
                "and retry; the helper is headless-only and will not open a browser window."
            )

        # Visit the catalog search to pick up the WAF/session cookies
        # (aws-waf-token and friends) that raw HTTP searches require.
        page.goto(SEARCH_URL, wait_until="domcontentloaded", timeout=60000)
        wait_for_settled_page(
            page,
            challenge_timeout=args.challenge_timeout,
            settle_ms=args.settle_ms,
        )
        _dismiss_consent(page)
        if _is_signed_out(page):
            raise TracePartsLoginError(
                "Authenticated TraceParts session was not retained on the catalog search "
                "page (signed out / checkpoint). No state file was written."
            )

        state = collect_storage_state(ctx)

    try:
        saved_path = save_storage_state_atomic(state, out_path)
    except TracePartsStateError as exc:
        raise TracePartsLoginError(
            f"Captured TraceParts session is not ready: {exc}. "
            "No state file was written; retry after the WAF/MTCaptcha checkpoint settles."
        ) from exc

    print(f"Saved validated TraceParts session state to {saved_path} (mode 0600).")
    if args.no_import:
        print(f"Now run: stlhunt auth import-state traceparts {saved_path}")
    else:
        count = import_traceparts_state(saved_path)
        print(
            f"Imported {count} TraceParts cookies into "
            "~/.config/stlhunt/cookies.json and traceparts_session_cookie."
        )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--out",
        default=str(Path.home() / ".config" / "stlhunt" / "traceparts_state.json"),
        help="Output storage_state JSON path (written atomically, mode 0600)",
    )
    parser.add_argument("--email", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument(
        "--op-item",
        default=None,
        help="1Password item UUID/name holding TraceParts login",
    )
    parser.add_argument("--vault", default=os.environ.get("STLHUNT_OP_VAULT", "Private"))
    parser.add_argument(
        "--no-import",
        action="store_true",
        help="Only write the validated state file; do not update stlhunt config/cookie store",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help=argparse.SUPPRESS,  # accepted for backwards compatibility; always headless
    )
    parser.add_argument(
        "--challenge-timeout",
        type=float,
        default=120.0,
        help="Seconds to wait headlessly for a WAF/MTCaptcha checkpoint to clear",
    )
    parser.add_argument(
        "--login-timeout",
        type=float,
        default=45.0,
        help="Seconds to wait for the post-login redirect to finish",
    )
    parser.add_argument(
        "--settle-ms",
        type=int,
        default=1500,
        help="Extra settle time after network idle for WAF/session cookies",
    )
    args = parser.parse_args(argv)
    try:
        return run_login(args)
    except TracePartsLoginError as exc:
        print(f"TraceParts login failed: {exc}", file=sys.stderr)
        return 1
    except SystemExit:
        raise
    except Exception as exc:  # pragma: no cover - browser/runtime failure path
        print(
            f"TraceParts login failed: {type(exc).__name__}: {exc}. "
            "Ensure Camoufox headless dependencies are installed and retry.",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
