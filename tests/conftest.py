"""pytest configuration and shared fixtures for stlhunt tests."""

from __future__ import annotations

import os

import pytest
from typer.testing import CliRunner

from stlhunt.main import app


@pytest.fixture(autouse=True)
def _isolated_config(monkeypatch, tmp_path):
    """Hermetic config for every test.

    - Points HOME at tmp_path so ~/.config/stlhunt/config.json is never read/written
    - Clears STLHUNT_* / WEBSHARE_API_KEY env vars
    - Resets the config singleton before and after each test
    """
    import stlhunt.config as cfgmod
    from stlhunt import output as output_mod

    output_mod.reset_runtime_options()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Windows-style lookups
    for key in list(os.environ):
        if key.startswith("STLHUNT_") or key in ("WEBSHARE_API_KEY", "GOPASS_NO_NOTIFY"):
            monkeypatch.delenv(key, raising=False)
    # Unit tests mock httpx transports via pytest-httpx. Production defaults to
    # curl_cffi browser impersonation; backend-specific tests clear this env var.
    monkeypatch.setenv("STLHUNT_HTTP_BACKEND", "httpx")
    cfgmod._config_instance = None
    yield
    cfgmod._config_instance = None
    output_mod.reset_runtime_options()


@pytest.fixture
def runner() -> CliRunner:
    """Typer CLI test runner."""
    return CliRunner()


@pytest.fixture
def cli(runner: CliRunner):
    """Shorthand: invoke(cli, [...]) runs the stlhunt app."""

    def _invoke(*args: str):
        return runner.invoke(app, list(args))

    return _invoke


@pytest.fixture
def readonly() -> bool:
    """True when READONLY=1 is set — integration tests should skip mutations."""
    return os.environ.get("READONLY", "0") == "1"


@pytest.fixture
def mmf_api_key() -> str | None:
    """MyMiniFactory API key from environment, or None if not configured."""
    return os.environ.get("STLHUNT_MMF_API_KEY")


@pytest.fixture
def cults3d_api_key() -> str | None:
    """Cults3D API key from environment, or None if not configured."""
    return os.environ.get("STLHUNT_CULTS3D_API_KEY")


@pytest.fixture
def thingiverse_token() -> str | None:
    """Thingiverse OAuth token from environment, or None if not configured."""
    return os.environ.get("STLHUNT_THINGIVERSE_TOKEN")
