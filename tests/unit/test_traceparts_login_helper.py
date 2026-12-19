"""Offline tests for tools/traceparts_login.py helpers (no browser/network)."""

from __future__ import annotations

import builtins
import importlib.util
import json
import os
import stat
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar
from unittest.mock import patch

import pytest

from stlhunt.config import Config
from stlhunt.session_store import CookieStore

HELPER_PATH = Path(__file__).resolve().parents[2] / "tools" / "traceparts_login.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("traceparts_login_helper", HELPER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


helper = _load_helper()


def _state(cookies: list[dict], origins: list[dict] | None = None) -> dict:
    return {"cookies": cookies, "origins": origins or []}


def _cookie(
    name: str,
    value: str,
    domain: str = ".traceparts.com",
    **extra,
) -> dict:
    return {"name": name, "value": value, "domain": domain, "path": "/", **extra}


VALID_STATE = _state(
    [
        _cookie("apollo_auth", "auth-value", expires=-1),
        _cookie("tp_hv", "hv-value"),
        _cookie("aws-waf-token", "waf-value", domain=".www.traceparts.com"),
        _cookie("mtv1", "skip-me", domain="service.mtcaptcha.com"),
    ]
)


def test_helper_imports_without_camoufox() -> None:
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "camoufox" or name.startswith("camoufox."):
            raise ModuleNotFoundError("No module named 'camoufox'")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=guarded):
        module = _load_helper()
        with pytest.raises(module.TracePartsLoginError) as exc_info:
            module._load_camoufox()
    assert "camoufox is required" in str(exc_info.value)
    assert "headless" in str(exc_info.value)


def test_normalize_storage_state_filters_and_dedupes() -> None:
    state = _state(
        [
            _cookie("apollo_auth", "old", expires=500),
            _cookie("apollo_auth", "new", expires=2000),
            _cookie("expired", "x", expires=500),
            _cookie("tp_hv", "hv", expires=2000),
            _cookie("mtv1", "skip", domain="service.mtcaptcha.com"),
            {"name": "", "value": "x", "domain": ".traceparts.com"},
        ],
        origins=[
            {"origin": "https://www.traceparts.com", "localStorage": []},
            {"origin": "https://example.com", "localStorage": []},
        ],
    )
    normalized = helper.normalize_storage_state(state, now=1000)
    names = [c["name"] for c in normalized["cookies"]]
    assert names == ["apollo_auth", "tp_hv"]
    assert normalized["cookies"][0]["value"] == "new"
    assert normalized["origins"] == [{"origin": "https://www.traceparts.com", "localStorage": []}]


def test_normalize_rejects_malformed_state() -> None:
    with pytest.raises(helper.TracePartsStateError):
        helper.normalize_storage_state(["not", "a", "dict"])
    with pytest.raises(helper.TracePartsStateError):
        helper.normalize_storage_state({"origins": []})


def test_validate_storage_state_requires_session_and_waf() -> None:
    validated = helper.validate_storage_state(VALID_STATE)
    assert {c["name"] for c in validated["cookies"]} == {
        "apollo_auth",
        "tp_hv",
        "aws-waf-token",
    }

    no_auth = _state([_cookie("aws-waf-token", "waf")])
    with pytest.raises(helper.TracePartsStateError, match="apollo_auth"):
        helper.validate_storage_state(no_auth)

    no_waf = _state([_cookie("apollo_auth", "auth")])
    with pytest.raises(helper.TracePartsStateError, match="aws-waf-token"):
        helper.validate_storage_state(no_waf)
    # Explicit opt-out still validates the authenticated cookie.
    assert helper.validate_storage_state(no_waf, require_waf=False)["cookies"]

    expired_auth = _state(
        [_cookie("apollo_auth", "auth", expires=10), _cookie("aws-waf-token", "waf")]
    )
    with pytest.raises(helper.TracePartsStateError, match="apollo_auth"):
        helper.validate_storage_state(expired_auth, now=100)


def test_build_cookie_header_prefers_most_specific_domain() -> None:
    cookies = helper.normalize_storage_state(
        _state(
            [
                _cookie("apollo_auth", "auth"),
                _cookie("aws-waf-token", "old", domain=".traceparts.com"),
                _cookie("aws-waf-token", "fresh", domain=".www.traceparts.com"),
                _cookie("tp_hv", "hv"),
            ]
        )
    )["cookies"]
    header = helper.build_cookie_header(cookies)
    assert header == "apollo_auth=auth; aws-waf-token=fresh; tp_hv=hv"


def test_save_storage_state_atomic_validates_and_sets_mode(tmp_path: Path) -> None:
    out = tmp_path / "state" / "traceparts_state.json"
    saved = helper.save_storage_state_atomic(VALID_STATE, out)
    assert saved == out
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert stat.S_IMODE(out.parent.stat().st_mode) == 0o700
    payload = json.loads(out.read_text())
    names = {c["name"] for c in payload["cookies"]}
    assert names == {"apollo_auth", "tp_hv", "aws-waf-token"}
    assert not list(out.parent.glob("*.tmp"))
    assert not list(out.parent.glob(".*.tmp"))


def test_save_storage_state_atomic_failure_keeps_existing_file(tmp_path: Path) -> None:
    out = tmp_path / "traceparts_state.json"
    out.write_text('{"old": true}\n')
    out.chmod(0o600)
    with pytest.raises(helper.TracePartsStateError):
        helper.save_storage_state_atomic(_state([_cookie("tp_hv", "only")]), out)
    assert out.read_text() == '{"old": true}\n'
    assert not [p for p in tmp_path.iterdir() if p != out]


def test_import_traceparts_state_updates_store_and_config(tmp_path: Path) -> None:
    store = CookieStore()
    store.add("apollo_auth", "stale", ".traceparts.com")
    store.add("stale-extra", "old", ".traceparts.com")
    store.add("sid", "keep", ".example.com")
    store.save()

    state_path = tmp_path / "traceparts_state.json"
    helper.save_storage_state_atomic(VALID_STATE, state_path)
    count = helper.import_traceparts_state(state_path)
    assert count == 3

    reloaded = CookieStore()
    header = reloaded.header_for_url(helper.SEARCH_URL)
    assert "apollo_auth=auth-value" in header
    assert "tp_hv=hv-value" in header
    assert "aws-waf-token=waf-value" in header
    assert "stale-extra" not in header
    assert "sid=keep" in reloaded.header_for_url("https://api.example.com/")
    assert stat.S_IMODE(reloaded.path.stat().st_mode) == 0o600

    cfg = Config.load()
    assert cfg.traceparts_session_cookie == helper.build_cookie_header(
        helper.validate_storage_state(VALID_STATE)["cookies"]
    )


def test_wait_out_challenge_polls_until_cleared() -> None:
    class ChallengePage:
        url = "https://www.traceparts.com/en/sign-in"

        def __init__(self) -> None:
            self.title_calls = 0
            self.waits: list[float] = []

        def title(self) -> str:
            self.title_calls += 1
            return "CheckPoint" if self.title_calls <= 2 else "TraceParts"

        def content(self) -> str:
            return ""

        def wait_for_timeout(self, ms: float) -> None:
            self.waits.append(ms)

    page = ChallengePage()
    helper.wait_out_challenge(page, timeout=5, poll_ms=25)
    assert page.waits == [25, 25]


def test_wait_out_challenge_timeout_is_actionable() -> None:
    class AlwaysChallenge:
        url = "https://www.traceparts.com/en/sign-in"

        def title(self) -> str:
            return "CheckPoint"

        def wait_for_timeout(self, ms: float) -> None:
            pass

    with pytest.raises(helper.TracePartsLoginError) as exc_info:
        helper.wait_out_challenge(AlwaysChallenge(), timeout=0)
    message = str(exc_info.value)
    assert "headless" in message
    assert "stlhunt auth import-state traceparts" in message


def test_wait_for_settled_page_waits_network_idle_and_settle() -> None:
    class SettledPage:
        url = "https://www.traceparts.com/en/search"

        def __init__(self, fail_idle: bool = False) -> None:
            self.events: list[tuple] = []
            self.fail_idle = fail_idle

        def title(self) -> str:
            return "TraceParts"

        def content(self) -> str:
            return ""

        def wait_for_load_state(self, state: str, timeout: float) -> None:
            self.events.append(("load_state", state, timeout))
            if self.fail_idle:
                raise TimeoutError("never idle")

        def wait_for_timeout(self, ms: float) -> None:
            self.events.append(("wait", ms))

    page = SettledPage()
    helper.wait_for_settled_page(
        page, challenge_timeout=1, network_idle_timeout_ms=4321, settle_ms=250
    )
    assert ("load_state", "networkidle", 4321) in page.events
    assert ("wait", 250) in page.events

    failing = SettledPage(fail_idle=True)
    helper.wait_for_settled_page(
        failing, challenge_timeout=1, network_idle_timeout_ms=10, settle_ms=0
    )
    assert ("load_state", "networkidle", 10) in failing.events


class _FakeLocator:
    def __init__(self, page: _FakePage, selector: str) -> None:
        self.page = page
        self.selector = selector

    def count(self) -> int:
        if self.selector in ("#Email", "#Password", "#signin-btn"):
            return 1
        if self.selector == "#signin-link":
            return 1 if not self.page.signed_in else 0
        return 0

    def is_visible(self) -> bool:
        if self.selector == "#Email":
            return not self.page.signed_in
        if self.selector == "#signin-link":
            return not self.page.signed_in
        return False

    def click(self, timeout: int = 0) -> None:
        if self.selector == "#signin-btn":
            self.page.signed_in = True


class _FakePage:
    def __init__(self, signed_in: bool = False) -> None:
        self.signed_in = signed_in
        self.url = helper.SIGN_IN_URL
        self.gotos: list[str] = []

    def goto(self, url: str, wait_until: str, timeout: int) -> None:
        self.url = url
        self.gotos.append(url)

    def title(self) -> str:
        return "TraceParts"

    def content(self) -> str:
        return ""

    def locator(self, selector: str) -> _FakeLocator:
        return _FakeLocator(self, selector)

    def fill(self, selector: str, value: str) -> None:
        pass

    def click(self, selector: str, timeout: int = 0) -> None:
        if selector == "#signin-btn":
            self.signed_in = True

    def evaluate(self, script: str) -> None:
        pass

    def wait_for_timeout(self, ms: float) -> None:
        pass

    def wait_for_load_state(self, state: str, timeout: float) -> None:
        pass


class _FakeContext:
    def __init__(self, state: dict | None) -> None:
        self.page = _FakePage()
        self._state = state

    def new_page(self) -> _FakePage:
        return self.page

    def storage_state(self) -> dict:
        assert self._state is not None
        return self._state


class _FakeBrowser:
    instances: ClassVar[list[_FakeBrowser]] = []

    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs
        self.ctx = _FakeContext(VALID_STATE)
        _FakeBrowser.instances.append(self)

    def __enter__(self) -> _FakeBrowser:
        return self

    def __exit__(self, *args) -> None:
        return None

    def new_context(self) -> _FakeContext:
        return self.ctx


def _args(out: Path, *, no_import: bool = True) -> SimpleNamespace:
    return SimpleNamespace(
        out=str(out),
        email="user@example.com",
        password="secret",
        op_item=None,
        vault="Private",
        challenge_timeout=1.0,
        login_timeout=1.0,
        settle_ms=0,
        no_import=no_import,
    )


def test_run_login_is_headless_and_writes_only_validated_state(tmp_path: Path) -> None:
    _FakeBrowser.instances.clear()
    out = tmp_path / "state" / "traceparts_state.json"
    with patch.dict(os.environ, {}, clear=False):
        assert helper.run_login(_args(out), camoufox_cls=_FakeBrowser) == 0

    browser = _FakeBrowser.instances[-1]
    assert browser.kwargs["headless"] is True
    assert browser.kwargs["humanize"] is True
    assert browser.ctx.page.gotos == [helper.SIGN_IN_URL, helper.SEARCH_URL]
    assert out.exists()
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    payload = json.loads(out.read_text())
    assert "mtv1" not in {c["name"] for c in payload["cookies"]}
    # --no-import leaves stlhunt config/cookie store untouched.
    assert not (tmp_path / ".config" / "stlhunt" / "config.json").exists()
    assert not (tmp_path / ".config" / "stlhunt" / "cookies.json").exists()


def test_run_login_failure_does_not_overwrite_existing_state(tmp_path: Path) -> None:
    _FakeBrowser.instances.clear()
    out = tmp_path / "traceparts_state.json"
    out.write_text('{"old": true}\n')
    browser_cls = _FakeBrowser

    def make_browser(**kwargs):
        browser = browser_cls(**kwargs)
        browser.ctx = _FakeContext(_state([_cookie("apollo_auth", "auth-only")]))
        return browser

    with pytest.raises(helper.TracePartsLoginError, match="aws-waf-token"):
        helper.run_login(_args(out), camoufox_cls=make_browser)
    assert browser_cls.instances[-1].kwargs["headless"] is True
    assert out.read_text() == '{"old": true}\n'
