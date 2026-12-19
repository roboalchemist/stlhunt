"""Config management: env vars > gopass > ~/.config/stlhunt/config.json"""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Env var name mapping: field name -> env var
# ---------------------------------------------------------------------------

_KEY_ENV_VARS: dict[str, str] = {
    "mmf_api_key": "STLHUNT_MMF_API_KEY",
    "mmf_session_cookie": "STLHUNT_MMF_SESSION_COOKIE",
    "cults3d_api_key": "STLHUNT_CULTS3D_API_KEY",  # gitleaks:allow
    "cults3d_username": "STLHUNT_CULTS3D_USERNAME",
    "thingiverse_token": "STLHUNT_THINGIVERSE_TOKEN",
    "cgtrader_api_token": "STLHUNT_CGTRADER_API_TOKEN",
    "grabcad_session_cookie": "STLHUNT_GRABCAD_SESSION_COOKIE",
    "smithsonian_api_key": "STLHUNT_SMITHSONIAN_API_KEY",
    "printables_token": "STLHUNT_PRINTABLES_TOKEN",
    "printables_session_cookie": "STLHUNT_PRINTABLES_SESSION_COOKIE",
    "makerworld_session_cookie": "STLHUNT_MAKERWORLD_SESSION_COOKIE",
    "traceparts_session_cookie": "STLHUNT_TRACEPARTS_SESSION_COOKIE",
    "traceparts_email": "STLHUNT_TRACEPARTS_EMAIL",
    "traceparts_password": "STLHUNT_TRACEPARTS_PASSWORD",
    "traceparts_format": "STLHUNT_TRACEPARTS_FORMAT",
    "proxy_url": "STLHUNT_PROXY_URL",
    "webshare_api_key": "STLHUNT_WEBSHARE_API_KEY",
}

# Well-known alternative env var names checked when the primary is missing.
_ENV_VAR_ALIASES: dict[str, list[str]] = {
    # The fleet shell loader exports WEBSHARE_API_KEY; accept it too.
    "webshare_api_key": ["WEBSHARE_API_KEY"],
}

# Fields that hold sensitive API keys/cookies and should be masked in output
# proxy_url may contain credentials (user:pass) so mask it too.
# webshare_proxy_address is an IP:port (not secret) so it is NOT masked.
_SENSITIVE_FIELDS = frozenset(_KEY_ENV_VARS.keys()) - {"webshare_proxy_address"}


def _mask_value(value: str | None) -> str:
    """Return a masked display string for an API key value."""
    if not value:
        return "(not set)"
    if len(value) <= 4:
        return "****"
    return value[:4] + "****"


@dataclass
class Config:
    """stlhunt configuration.

    Load priority (highest first):
      1. Environment variable (STLHUNT_* plus well-known aliases)
      2. gopass secret (env/STLHUNT_*)
      3. Config file value (~/.config/stlhunt/config.json)
      4. Dataclass default

    Usage::

        from stlhunt.config import get_config
        cfg = get_config()          # returns cached singleton
        key = cfg.mmf_api_key       # already resolved
    """

    # API keys — None means "not configured"
    mmf_api_key: str | None = None
    mmf_session_cookie: str | None = None  # website session cookie (fallback)
    cults3d_api_key: str | None = None
    cults3d_username: str | None = None
    thingiverse_token: str | None = None
    cgtrader_api_token: str | None = None
    grabcad_session_cookie: str | None = None  # optional; enables archive_url in get()
    smithsonian_api_key: str | None = None  # optional; uses DEMO_KEY when None

    # Printables (Prusa) auth — JWT access token from a logged-in session
    # (cookie `auth.access_token`, or a developer token). Optional: the
    # GraphQL API works anonymously, auth raises rate limits and unlocks
    # collections/likes. Short-lived (~1h); prefer the session cookie below
    # when available.
    printables_token: str | None = None

    # Printables auth.* cookies as a Cookie header — longer-lived than the
    # access token (carries auth.refresh_token). Preferred over the bearer
    # token when both are set.
    printables_session_cookie: str | None = None

    # Makerworld auth — raw Cookie header string for makerworld.com requests
    # (e.g. "name1=value1; name2=value2"). Optional: unlocks keyword search
    # behind Cloudflare and account-scoped results.
    makerworld_session_cookie: str | None = None

    # TraceParts auth — browser session cookies for traceparts.com (apollo_auth,
    # tp_hv, aws-waf-token, etc.) as a Cookie header string. Obtained via the
    # headless `tools/traceparts_login.py` helper (auto-imports into the unified
    # cookie store) or `stlhunt auth import-state traceparts <state>`.
    # Email/password are optional metadata for the login helper (never used for
    # raw HTTP login because TraceParts gates sign-in with MTCaptcha).
    traceparts_session_cookie: str | None = None
    traceparts_email: str | None = None
    traceparts_password: str | None = None
    traceparts_format: str = "stl"  # preferred CAD format (stl, step, iges, ...)

    # Proxy configuration
    proxy_url: str | None = None  # e.g. "http://user:pass@host:port"
    webshare_api_key: str | None = None  # auto-fetch proxy from Webshare if set
    webshare_proxy_address: str | None = None  # pin a specific proxy IP, e.g. "203.0.113.10"
    use_proxy_for: list[str] = field(
        default_factory=list
    )  # sources that use proxy; ["all"] or empty = every source

    # Preferences
    default_format: str = "table"
    default_limit: int = 10
    download_dir: str = "~/Downloads/stlhunt"
    render_size: int = 512
    render_angles: int = 3

    # -----------------------------------------------------------------------
    # Class-level helpers
    # -----------------------------------------------------------------------

    @staticmethod
    def config_path() -> Path:
        """Return the canonical config file path."""
        return Path.home() / ".config" / "stlhunt" / "config.json"

    # -----------------------------------------------------------------------
    # Load
    # -----------------------------------------------------------------------

    @classmethod
    def load(cls) -> Config:
        """Load config from file, then apply env var overrides for API keys."""
        cfg = cls()

        # 1. Read persisted config file if it exists
        path = cls.config_path()
        if path.exists():
            try:
                raw: dict[str, Any] = json.loads(path.read_text())
                for key, val in raw.items():
                    if hasattr(cfg, key):
                        setattr(cfg, key, val)
            except (json.JSONDecodeError, OSError):
                pass  # Corrupt or unreadable file — use defaults

        # 2. Resolve API keys through the priority chain
        for field_name in _KEY_ENV_VARS:
            resolved = cfg.load_key(field_name)
            setattr(cfg, field_name, resolved)

        return cfg

    # -----------------------------------------------------------------------
    # Key resolution
    # -----------------------------------------------------------------------

    def load_key(self, name: str) -> str | None:
        """Load an API key through the priority chain.

        Priority:
          1. Env var  (e.g. STLHUNT_MMF_API_KEY, plus well-known aliases)
          2. gopass   (e.g. gopass show -o env/STLHUNT_MMF_API_KEY)
          3. Config file value already stored on self
          4. None
        """
        env_var = _KEY_ENV_VARS.get(name)
        if env_var is None:
            # Not a key field — just return the current attribute value
            return getattr(self, name, None)  # type: ignore[return-value]

        # 1. Environment variable (primary, then aliases)
        env_val = os.environ.get(env_var)
        if not env_val:
            for alias in _ENV_VAR_ALIASES.get(name, []):
                env_val = os.environ.get(alias)
                if env_val:
                    break
        if env_val:
            return env_val

        # 2. gopass (primary name and aliases)
        for var in [env_var, *_ENV_VAR_ALIASES.get(name, [])]:
            gopass_val = _try_gopass(var)
            if gopass_val:
                return gopass_val

        # 3. Config file value (already on self from load())
        file_val = getattr(self, name, None)
        return file_val  # type: ignore[return-value]

    # -----------------------------------------------------------------------
    # Save
    # -----------------------------------------------------------------------

    def save(self) -> None:
        """Persist the current config to ~/.config/stlhunt/config.json (mode 0600)."""
        path = self.config_path()
        config_dir = path.parent

        # Create directory with 0700 permissions
        config_dir.mkdir(parents=True, exist_ok=True)
        config_dir.chmod(0o700)

        # Serialise — convert Path objects, skip None values for cleanliness
        data: dict[str, Any] = {}
        for k, v in asdict(self).items():
            if isinstance(v, Path):
                data[k] = str(v)
            else:
                data[k] = v

        path.write_text(json.dumps(data, indent=2) + "\n")
        # Restrict to owner read/write
        path.chmod(0o600)

    # -----------------------------------------------------------------------
    # Generic get/set
    # -----------------------------------------------------------------------

    def get(self, key: str) -> Any:
        """Return the current value for a config key, or None."""
        return getattr(self, key, None)

    def set(self, key: str, value: str) -> None:
        """Set a config key, coercing to the field's declared type where possible."""
        if not hasattr(self, key):
            raise KeyError(f"Unknown config key: {key!r}")

        current = getattr(self, key)
        if isinstance(current, int):
            setattr(self, key, int(value))
        elif isinstance(current, list):
            # Accept JSON list or comma-separated string
            try:
                parsed = json.loads(value)
                setattr(
                    self,
                    key,
                    parsed
                    if isinstance(parsed, list)
                    else [s.strip() for s in value.split(",") if s.strip()],
                )
            except (json.JSONDecodeError, TypeError):
                setattr(self, key, [s.strip() for s in value.split(",") if s.strip()])
        else:
            setattr(self, key, value)

    # -----------------------------------------------------------------------
    # Proxy helpers
    # -----------------------------------------------------------------------

    def get_proxy_url(self, for_source: str | None = None) -> str | None:
        """Return proxy URL for *for_source*, auto-fetching from Webshare if configured.

        Semantics of ``use_proxy_for``:
          - empty list or ``["all"]``  → proxy applies to every source
          - otherwise                  → proxy applies only to listed sources
        """
        if not self._proxy_applies(for_source):
            return None
        if self.proxy_url:
            return self.proxy_url
        if self.webshare_api_key:
            return self._fetch_webshare_proxy()
        return None

    def _proxy_applies(self, for_source: str | None) -> bool:
        if not self.use_proxy_for or "all" in self.use_proxy_for:
            return True
        return for_source is not None and for_source in self.use_proxy_for

    # Webshare proxy cache TTL (instance attr `_ws_cache` = (epoch, url))
    _WEBSHARE_CACHE_TTL_S = 600

    def _fetch_webshare_proxy(self, use_cache: bool = True) -> str | None:
        """Fetch a proxy from Webshare API (instance-cached 10 min).

        Honours ``webshare_proxy_address`` to pin a specific proxy IP (useful
        when a service ties sessions to one IP, e.g. CF clearance).
        Pass ``use_cache=False`` to force a fresh fetch.
        """
        now = time.time()
        cache = getattr(self, "_ws_cache", None)
        if use_cache and cache is not None:
            ts, url = cache
            if now - ts < self._WEBSHARE_CACHE_TTL_S:
                return url

        url = self._webshare_fetch_uncached()
        self._ws_cache = (now, url)
        return url

    def _resolve_webshare_plan_id(self) -> str | None:
        """Find the active Webshare ISP (static residential) plan id, if any.

        Mirrors the captcha-lib WebshareProvider logic: Webshare's default
        (datacenter) plan IPs are widely bot-flagged; the ISP plan is the
        residential path.
        """
        if getattr(self, "_ws_plan_id", None):
            return self._ws_plan_id
        try:
            req = urllib.request.Request(
                "https://proxy.webshare.io/api/v2/subscription/plan/",
                headers={"Authorization": f"Token {self.webshare_api_key}"},
            )
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read())
            for plan in data.get("results", []):
                if plan.get("status") == "active" and plan.get("proxy_subtype") == "isp":
                    self._ws_plan_id = str(plan["id"])
                    return self._ws_plan_id
        except Exception:
            pass
        return None

    def _webshare_fetch_uncached(self) -> str | None:
        import urllib.request

        proxies: list[dict] = []
        try:
            plan_id = self._resolve_webshare_plan_id()
            page = 1
            while True:
                url = (
                    "https://proxy.webshare.io/api/v2/proxy/list/"
                    f"?mode=direct&page_size=100&page={page}"
                )
                if plan_id:
                    url += f"&plan_id={plan_id}"
                req = urllib.request.Request(
                    url,
                    headers={"Authorization": f"Token {self.webshare_api_key}"},
                )
                with urllib.request.urlopen(req, timeout=15) as resp:
                    data = json.loads(resp.read())
                proxies.extend(p for p in data.get("results", []) if p.get("valid", True))
                if not data.get("next"):
                    break
                page += 1

            if self.webshare_proxy_address:
                proxies = [
                    p for p in proxies if p.get("proxy_address") == self.webshare_proxy_address
                ]
            if proxies:
                p = proxies[0]
                return f"http://{p['username']}:{p['password']}@{p['proxy_address']}:{p['port']}"
        except Exception:
            pass
        return None

    # -----------------------------------------------------------------------
    # Display helpers
    # -----------------------------------------------------------------------

    def as_display_dict(self) -> dict[str, str]:
        """Return a dict mapping key -> display value (API keys masked)."""
        out: dict[str, str] = {}
        for k, v in asdict(self).items():
            if k in _SENSITIVE_FIELDS:
                out[k] = _mask_value(v)
            else:
                out[k] = str(v) if v is not None else "(not set)"
        return out


# ---------------------------------------------------------------------------
# gopass helper
# ---------------------------------------------------------------------------


def _try_gopass(secret_name: str) -> str | None:
    """Try to read a secret from gopass. Returns None on any failure."""
    try:
        result = subprocess.run(
            ["gopass", "show", "-o", f"env/{secret_name}"],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode == 0:
            val = result.stdout.strip()
            return val if val else None
        return None
    except FileNotFoundError:
        # gopass not installed — silently skip
        return None
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        return None


# ---------------------------------------------------------------------------
# Singleton
# ---------------------------------------------------------------------------

_config_instance: Config | None = None


def get_config(*, reload: bool = False) -> Config:
    """Return the global singleton Config instance.

    Args:
        reload: Force a fresh load from disk and env (useful in tests).
    """
    global _config_instance
    if _config_instance is None or reload:
        _config_instance = Config.load()
    return _config_instance
