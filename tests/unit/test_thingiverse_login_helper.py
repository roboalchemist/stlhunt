"""Offline tests for tools/thingiverse_login.py helpers (no browser/network)."""

from __future__ import annotations

import builtins
import importlib.util
import json
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

HELPER_PATH = Path(__file__).resolve().parents[2] / "tools" / "thingiverse_login.py"
FAKE_TOKEN = "eyJ" + "a" * 60 + "." + "b" * 110 + "." + "c" * 45


def _load_helper():
    spec = importlib.util.spec_from_file_location("thingiverse_login_helper", HELPER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


helper = _load_helper()


def _cookie(name: str, value: str, domain: str = ".thingiverse.com", **extra):
    return {"name": name, "value": value, "domain": domain, "path": "/", **extra}


def _state():
    raw = json.dumps({"data": FAKE_TOKEN, "expires": "2026-12-19T00:00:00Z"})
    return {
        "cookies": [
            _cookie("PHPSESSID", "sid", expires=1900000000),
            _cookie("cf_clearance", "cf", domain=".thingiverse.com", secure=True),
            _cookie("expired", "old", expires=500),
            _cookie("other", "drop", domain=".example.com"),
        ],
        "origins": [
            {
                "origin": "https://www.thingiverse.com",
                "localStorage": [
                    {"name": "tv_access_token", "value": raw},
                    {"name": "tv_refresh_token", "value": '{"data":"refresh"}'},
                    {"name": "tv_user_data", "value": "private-user-data"},
                ],
            },
            {
                "origin": "https://example.com",
                "localStorage": [{"name": "tv_access_token", "value": raw}],
            },
        ],
    }


def test_helper_imports_without_camoufox() -> None:
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "camoufox" or name.startswith("camoufox."):
            raise ModuleNotFoundError("No module named 'camoufox'")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=guarded):
        module = _load_helper()
        assert module.parse_tv_token_value(json.dumps({"data": FAKE_TOKEN})) == FAKE_TOKEN


def test_parse_tv_token_value_accepts_json_and_raw_and_rejects_bad() -> None:
    raw = json.dumps({"data": FAKE_TOKEN, "expires": "2026-12-19T00:00:00Z"})
    assert helper.parse_tv_token_value(raw) == FAKE_TOKEN
    assert helper.parse_tv_token_value(FAKE_TOKEN) == FAKE_TOKEN
    assert helper.parse_tv_token_value(json.dumps({"data": "short"})) is None
    assert helper.parse_tv_token_value("not-a-jwt") is None
    assert helper.parse_tv_token_value(None) is None


def test_extract_token_from_storage_state_skips_unrelated_origins() -> None:
    state = _state()
    assert helper.extract_token_from_storage_state(state) == FAKE_TOKEN
    assert helper.extract_token_from_storage_state({"origins": []}) is None
    assert helper.extract_token_from_storage_state(None) is None


def test_normalize_storage_state_filters_cookies_and_origins() -> None:
    normalized = helper.normalize_storage_state(_state(), now=1000)
    assert [c["name"] for c in normalized["cookies"]] == ["PHPSESSID", "cf_clearance"]
    assert normalized["origins"] == [
        {
            "origin": "https://www.thingiverse.com",
            "localStorage": [
                {
                    "name": "tv_access_token",
                    "value": json.dumps({"data": FAKE_TOKEN, "expires": "2026-12-19T00:00:00Z"}),
                },
                {"name": "tv_refresh_token", "value": '{"data":"refresh"}'},
            ],
        }
    ]


def test_normalize_rejects_malformed_state() -> None:
    with pytest.raises(helper.ThingiverseStateError):
        helper.normalize_storage_state([])
    with pytest.raises(helper.ThingiverseStateError):
        helper.normalize_storage_state({"origins": []})


def test_atomic_write_state_mode_and_cleanup(tmp_path: Path) -> None:
    path = tmp_path / "config" / "thingiverse_state.json"
    state = {"cookies": [_cookie("PHPSESSID", "sid")], "origins": []}
    helper._atomic_write_state(path, state)
    assert json.loads(path.read_text()) == state
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in path.parent.iterdir() if p.name.endswith(".tmp")] == []

    def fail_replace(src, dst):
        raise OSError("replace failed")

    with patch.object(helper.os, "replace", side_effect=fail_replace):
        with pytest.raises(OSError):
            helper._atomic_write_state(path, {"cookies": [], "origins": []})
    # Existing state preserved and temp cleaned up.
    assert json.loads(path.read_text()) == state
    assert [p.name for p in path.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_read_op_credentials_maps_fields_and_errors(monkeypatch) -> None:
    payload = {
        "fields": [
            {"id": "username", "label": "username", "value": "ignored-username"},
            {"id": "abc", "label": "Email", "value": "maker@example.com"},
            {"id": "password", "label": "password", "value": "secret"},
        ]
    }
    completed = subprocess.CompletedProcess(["op"], 0, stdout=json.dumps(payload), stderr="")
    with patch.object(helper.subprocess, "run", return_value=completed) as run:
        email, password = helper._read_op_credentials("Thingiverse", "TestVault")
    assert (email, password) == ("maker@example.com", "secret")
    assert run.call_args.args[0][:3] == ["op", "item", "get"]

    with patch.object(
        helper.subprocess,
        "run",
        side_effect=subprocess.CalledProcessError(1, ["op"]),
    ):
        with pytest.raises(helper.ThingiverseLoginError):
            helper._read_op_credentials("Thingiverse", "TestVault")


def test_credentials_flags_and_env_take_precedence(monkeypatch) -> None:
    monkeypatch.setenv("STLHUNT_THINGIVERSE_EMAIL", "env@example.com")
    monkeypatch.setenv("STLHUNT_THINGIVERSE_PASSWORD", "env-secret")
    args = SimpleNamespace(email="flag@example.com", password=None, op_item=None, vault="TestVault")
    assert helper._credentials(args) == ("flag@example.com", "env-secret")
    args2 = SimpleNamespace(email=None, password=None, op_item=None, vault="TestVault")
    assert helper._credentials(args2) == ("env@example.com", "env-secret")
    monkeypatch.delenv("STLHUNT_THINGIVERSE_EMAIL")
    monkeypatch.delenv("STLHUNT_THINGIVERSE_PASSWORD")
    with pytest.raises(helper.ThingiverseLoginError, match="--op-item"):
        helper._credentials(
            SimpleNamespace(email=None, password=None, op_item=None, vault="TestVault")
        )


def test_run_login_saves_state_and_imports(monkeypatch, tmp_path: Path) -> None:
    from stlhunt.config import get_config

    state = helper.normalize_storage_state(_state())
    validated: list[str] = []
    monkeypatch.setattr(helper, "_do_login", lambda email, password, **kw: state)
    monkeypatch.setattr(helper, "_validate_state", lambda st, tok: validated.append(tok))
    out = tmp_path / "thingiverse_state.json"
    args = SimpleNamespace(
        email="maker@example.com",
        password="secret",
        op_item=None,
        vault="TestVault",
        out=str(out),
        no_import=False,
    )
    assert helper.run_login(args) == 0
    assert validated == [FAKE_TOKEN]
    assert out.exists()
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    cfg = get_config()
    assert cfg.thingiverse_token == FAKE_TOKEN
    cookies_path = Path(os.environ["HOME"]) / ".config" / "stlhunt" / "cookies.json"
    saved = json.loads(cookies_path.read_text())
    assert any(c["name"] == "PHPSESSID" for c in saved["cookies"])


def test_do_login_without_camoufox_errors() -> None:
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "camoufox" or name.startswith("camoufox."):
            raise ModuleNotFoundError("No module named 'camoufox'")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=guarded):
        with pytest.raises(helper.ThingiverseLoginError, match="camoufox is required"):
            helper._do_login("a@example.com", "pw")
