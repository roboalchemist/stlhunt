"""Offline tests for tools/myminifactory_login.py helpers."""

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

HELPER_PATH = Path(__file__).resolve().parents[2] / "tools" / "myminifactory_login.py"


def _load_helper():
    spec = importlib.util.spec_from_file_location("myminifactory_login_helper", HELPER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


helper = _load_helper()


def _state():
    return {
        "cookies": [
            {"name": "PHPSESSID", "value": "sid", "domain": ".myminifactory.com", "path": "/"},
            {
                "name": "REMEMBERME",
                "value": "rem",
                "domain": "www.myminifactory.com",
                "path": "/",
                "secure": True,
            },
            {"name": "expired", "value": "old", "domain": ".myminifactory.com", "expires": 500},
            {"name": "other", "value": "x", "domain": ".example.com"},
        ],
        "origins": [{"origin": "https://example.com", "localStorage": []}],
    }


def test_helper_imports_without_camoufox():
    real_import = builtins.__import__

    def guarded(name, *args, **kwargs):
        if name == "camoufox" or name.startswith("camoufox."):
            raise ModuleNotFoundError("No module named 'camoufox'")
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=guarded):
        module = _load_helper()
        with pytest.raises(module.MyMiniFactoryLoginError, match="camoufox is required"):
            module._do_login("a@example.com", "pw")


def test_normalize_storage_state_filters_to_mmf():
    state = helper.normalize_storage_state(_state(), now=1000)
    names = [c["name"] for c in state["cookies"]]
    assert names == ["PHPSESSID", "REMEMBERME"]
    assert state["origins"] == []


def test_normalize_rejects_malformed_state():
    with pytest.raises(helper.MyMiniFactoryStateError):
        helper.normalize_storage_state([])
    with pytest.raises(helper.MyMiniFactoryStateError):
        helper.normalize_storage_state({"origins": []})


def test_cookie_header_dedupes_by_specificity():
    state = helper.normalize_storage_state(_state(), now=1000)
    header = helper._cookie_header(state["cookies"])
    assert "PHPSESSID=sid" in header
    assert "REMEMBERME=rem" in header


def test_atomic_write_state_mode_and_cleanup(tmp_path: Path):
    path = tmp_path / "config" / "myminifactory_state.json"
    state = helper.normalize_storage_state(_state(), now=1000)
    helper._atomic_write_state(path, state)
    assert json.loads(path.read_text()) == state
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert [p.name for p in path.parent.iterdir() if p.name.endswith(".tmp")] == []

    with patch.object(helper.os, "replace", side_effect=OSError("replace failed")):
        with pytest.raises(OSError):
            helper._atomic_write_state(path, {"cookies": [], "origins": []})
    assert json.loads(path.read_text()) == state
    assert [p.name for p in path.parent.iterdir() if p.name.endswith(".tmp")] == []


def test_read_op_credentials_and_errors():
    payload = {
        "fields": [
            {"id": "username", "label": "username", "value": "maker@example.com"},
            {"id": "password", "label": "password", "value": "secret"},
        ]
    }
    completed = subprocess.CompletedProcess(["op"], 0, stdout=json.dumps(payload), stderr="")
    with patch.object(helper.subprocess, "run", return_value=completed):
        assert helper._read_op_credentials("myminifactory", "TestVault") == (
            "maker@example.com",
            "secret",
        )
    with patch.object(
        helper.subprocess,
        "run",
        side_effect=subprocess.CalledProcessError(1, ["op"]),
    ):
        with pytest.raises(helper.MyMiniFactoryLoginError):
            helper._read_op_credentials("myminifactory", "TestVault")


def test_credentials_precedence(monkeypatch):
    monkeypatch.setenv("STLHUNT_MMF_EMAIL", "env@example.com")
    monkeypatch.setenv("STLHUNT_MMF_PASSWORD", "env-pw")
    args = SimpleNamespace(email="flag@example.com", password=None, op_item=None, vault="TestVault")
    assert helper._credentials(args) == ("flag@example.com", "env-pw")
    monkeypatch.delenv("STLHUNT_MMF_EMAIL")
    monkeypatch.delenv("STLHUNT_MMF_PASSWORD")
    with pytest.raises(helper.MyMiniFactoryLoginError, match="--op-item"):
        helper._credentials(
            SimpleNamespace(email=None, password=None, op_item=None, vault="TestVault")
        )


def test_run_login_saves_and_imports(monkeypatch, tmp_path: Path):
    from stlhunt.config import get_config

    state = helper.normalize_storage_state(_state(), now=1000)
    monkeypatch.setattr(helper, "_do_login", lambda email, password, **kw: state)
    monkeypatch.setattr(helper, "_validate_state", lambda st: None)
    out = tmp_path / "myminifactory_state.json"
    args = SimpleNamespace(
        email="maker@example.com",
        password="secret",
        op_item=None,
        vault="TestVault",
        out=str(out),
        no_import=False,
    )
    assert helper.run_login(args) == 0
    assert out.exists()
    assert stat.S_IMODE(out.stat().st_mode) == 0o600
    cfg = get_config()
    assert "REMEMBERME=rem" in (cfg.mmf_session_cookie or "")
    cookies_path = Path(os.environ["HOME"]) / ".config" / "stlhunt" / "cookies.json"
    saved = json.loads(cookies_path.read_text())
    assert any(c["name"] == "PHPSESSID" for c in saved["cookies"])
