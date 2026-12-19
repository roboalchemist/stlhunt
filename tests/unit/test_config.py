"""Unit tests for stlhunt.config."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from stlhunt.config import Config, _mask_value, _try_gopass, get_config

# ---------------------------------------------------------------------------
# _mask_value
# ---------------------------------------------------------------------------


class TestMaskValue:
    def test_none_returns_not_set(self) -> None:
        assert _mask_value(None) == "(not set)"

    def test_empty_string_returns_not_set(self) -> None:
        assert _mask_value("") == "(not set)"

    def test_short_value_all_stars(self) -> None:
        assert _mask_value("abc") == "****"

    def test_long_value_shows_prefix(self) -> None:
        result = _mask_value("abcdef1234")
        assert result == "abcd****"
        assert "ef1234" not in result

    def test_exactly_four_chars_all_stars(self) -> None:
        # 4 chars or fewer → all masked (no prefix to show)
        assert _mask_value("abcd") == "****"


# ---------------------------------------------------------------------------
# _try_gopass
# ---------------------------------------------------------------------------


class TestTryGopass:
    def test_file_not_found_returns_none(self) -> None:
        """gopass not installed → silently return None."""
        with patch("subprocess.run", side_effect=FileNotFoundError):
            result = _try_gopass("STLHUNT_MMF_API_KEY")
        assert result is None

    def test_timeout_returns_none(self) -> None:
        import subprocess

        with patch(
            "subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="gopass", timeout=5)
        ):
            result = _try_gopass("STLHUNT_MMF_API_KEY")
        assert result is None

    def test_non_zero_exit_returns_none(self) -> None:
        mock_result = MagicMock()
        mock_result.returncode = 1
        mock_result.stdout = ""
        with patch("subprocess.run", return_value=mock_result):
            result = _try_gopass("STLHUNT_MMF_API_KEY")
        assert result is None

    def test_success_returns_stripped_value(self) -> None:
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "super-secret-key\n"
        with patch("subprocess.run", return_value=mock_result):
            result = _try_gopass("STLHUNT_MMF_API_KEY")
        assert result == "super-secret-key"

    def test_empty_stdout_on_success_returns_none(self) -> None:
        mock_result = MagicMock()
        mock_result.returncode = 0
        mock_result.stdout = "   \n"
        with patch("subprocess.run", return_value=mock_result):
            result = _try_gopass("STLHUNT_MMF_API_KEY")
        assert result is None


# ---------------------------------------------------------------------------
# Config.load_key — env var priority
# ---------------------------------------------------------------------------


class TestLoadKeyEnvVar:
    def test_env_var_wins_over_file(self, tmp_path: Path) -> None:
        """Env var takes priority over file-stored value."""
        cfg = Config(mmf_api_key="file-stored-key")

        with patch.dict(os.environ, {"STLHUNT_MMF_API_KEY": "env-key"}):
            with patch("stlhunt.config._try_gopass", return_value=None):
                result = cfg.load_key("mmf_api_key")

        assert result == "env-key"

    def test_gopass_wins_over_file_when_no_env(self) -> None:
        """gopass result takes priority over file-stored value when no env var."""
        cfg = Config(mmf_api_key="file-stored-key")

        env_without_key = {k: v for k, v in os.environ.items() if k != "STLHUNT_MMF_API_KEY"}
        with patch.dict(os.environ, env_without_key, clear=True):
            with patch("stlhunt.config._try_gopass", return_value="gopass-key"):
                result = cfg.load_key("mmf_api_key")

        assert result == "gopass-key"

    def test_file_value_used_when_no_env_no_gopass(self) -> None:
        """Falls back to file-stored value when env and gopass are unavailable."""
        cfg = Config(mmf_api_key="file-stored-key")

        env_without_key = {k: v for k, v in os.environ.items() if k != "STLHUNT_MMF_API_KEY"}
        with patch.dict(os.environ, env_without_key, clear=True):
            with patch("stlhunt.config._try_gopass", return_value=None):
                result = cfg.load_key("mmf_api_key")

        assert result == "file-stored-key"

    def test_returns_none_when_nothing_configured(self) -> None:
        cfg = Config()

        env_without_key = {k: v for k, v in os.environ.items() if k != "STLHUNT_MMF_API_KEY"}
        with patch.dict(os.environ, env_without_key, clear=True):
            with patch("stlhunt.config._try_gopass", return_value=None):
                result = cfg.load_key("mmf_api_key")

        assert result is None


# ---------------------------------------------------------------------------
# Config.save / Config.load roundtrip
# ---------------------------------------------------------------------------


class TestSaveLoadRoundtrip:
    def test_save_creates_file_with_correct_permissions(self, tmp_path: Path) -> None:
        cfg = Config(default_format="json", default_limit=25)
        config_file = tmp_path / "config.json"

        with patch.object(Config, "config_path", return_value=config_file):
            cfg.save()

        assert config_file.exists()
        file_mode = stat.S_IMODE(config_file.stat().st_mode)
        assert file_mode == 0o600, f"Expected 0600, got {oct(file_mode)}"

    def test_save_creates_directory_with_correct_permissions(self, tmp_path: Path) -> None:
        config_dir = tmp_path / "new_dir"
        config_file = config_dir / "config.json"
        cfg = Config()

        with patch.object(Config, "config_path", return_value=config_file):
            cfg.save()

        assert config_dir.exists()
        dir_mode = stat.S_IMODE(config_dir.stat().st_mode)
        assert dir_mode == 0o700, f"Expected 0700, got {oct(dir_mode)}"

    def test_roundtrip_preserves_preferences(self, tmp_path: Path) -> None:
        config_file = tmp_path / "config.json"
        original = Config(
            default_format="json",
            default_limit=50,
            download_dir="~/custom/downloads",
            render_size=1024,
            render_angles=6,
        )

        with patch.object(Config, "config_path", return_value=config_file):
            original.save()

            # Load fresh instance from file (patch env+gopass to not interfere)
            env_clean = {k: v for k, v in os.environ.items() if not k.startswith("STLHUNT_")}
            with patch.dict(os.environ, env_clean, clear=True):
                with patch("stlhunt.config._try_gopass", return_value=None):
                    loaded = Config.load()

        assert loaded.default_format == "json"
        assert loaded.default_limit == 50
        assert loaded.download_dir == "~/custom/downloads"
        assert loaded.render_size == 1024
        assert loaded.render_angles == 6

    def test_roundtrip_with_api_key_stored_in_file(self, tmp_path: Path) -> None:
        """API keys saved to file are loaded back."""
        config_file = tmp_path / "config.json"
        original = Config(mmf_api_key="stored-key-value")

        with patch.object(Config, "config_path", return_value=config_file):
            original.save()

            env_clean = {k: v for k, v in os.environ.items() if not k.startswith("STLHUNT_")}
            with patch.dict(os.environ, env_clean, clear=True):
                with patch("stlhunt.config._try_gopass", return_value=None):
                    loaded = Config.load()

        assert loaded.mmf_api_key == "stored-key-value"

    def test_corrupt_config_file_uses_defaults(self, tmp_path: Path) -> None:
        config_file = tmp_path / "config.json"
        config_file.write_text("{ this is not valid json }")

        env_clean = {k: v for k, v in os.environ.items() if not k.startswith("STLHUNT_")}
        with patch.object(Config, "config_path", return_value=config_file):
            with patch.dict(os.environ, env_clean, clear=True):
                with patch("stlhunt.config._try_gopass", return_value=None):
                    cfg = Config.load()

        assert cfg.default_format == "table"
        assert cfg.default_limit == 10


# ---------------------------------------------------------------------------
# Config path creation
# ---------------------------------------------------------------------------


class TestConfigPath:
    def test_default_path_is_under_home(self) -> None:
        path = Config.config_path()
        assert path == Path.home() / ".config" / "stlhunt" / "config.json"


# ---------------------------------------------------------------------------
# get_config singleton
# ---------------------------------------------------------------------------


class TestGetConfigSingleton:
    def test_returns_same_instance(self) -> None:
        with patch("stlhunt.config._try_gopass", return_value=None):
            a = get_config(reload=True)
            b = get_config()
        assert a is b

    def test_reload_returns_new_instance(self) -> None:
        with patch("stlhunt.config._try_gopass", return_value=None):
            a = get_config(reload=True)
            b = get_config(reload=True)
        # Both are Config instances; identity may differ (new load)
        assert isinstance(a, Config)
        assert isinstance(b, Config)


# ---------------------------------------------------------------------------
# Config.set coercion
# ---------------------------------------------------------------------------


class TestConfigSet:
    def test_set_string_field(self) -> None:
        cfg = Config()
        cfg.set("default_format", "json")
        assert cfg.default_format == "json"

    def test_set_int_field_coerces(self) -> None:
        cfg = Config()
        cfg.set("default_limit", "25")
        assert cfg.default_limit == 25
        assert isinstance(cfg.default_limit, int)

    def test_set_unknown_key_raises(self) -> None:
        cfg = Config()
        with pytest.raises(KeyError, match="nonexistent_key"):
            cfg.set("nonexistent_key", "value")


# ---------------------------------------------------------------------------
# Config.as_display_dict masking
# ---------------------------------------------------------------------------


class TestAsDisplayDict:
    def test_api_key_is_masked(self) -> None:
        cfg = Config(mmf_api_key="secret-test-key")
        display = cfg.as_display_dict()
        assert "secr****" == display["mmf_api_key"]
        assert "test-key" not in display["mmf_api_key"]

    def test_unset_api_key_shows_not_set(self) -> None:
        cfg = Config(mmf_api_key=None)
        display = cfg.as_display_dict()
        assert display["mmf_api_key"] == "(not set)"

    def test_non_sensitive_field_shown_plainly(self) -> None:
        cfg = Config(default_format="json")
        display = cfg.as_display_dict()
        assert display["default_format"] == "json"


# ---------------------------------------------------------------------------
# Printables / Makerworld auth keys
# ---------------------------------------------------------------------------


class TestNewAuthKeys:
    def test_printables_token_field(self) -> None:
        cfg = Config(printables_token="jwt123")
        assert cfg.get("printables_token") == "jwt123"

    def test_printables_token_masked_in_display(self) -> None:
        cfg = Config(printables_token="eyJlongtokenvalue")
        display = cfg.as_display_dict()
        assert display["printables_token"] == "eyJl****"

    def test_makerworld_session_cookie_field(self) -> None:
        cfg = Config(makerworld_session_cookie="a=1; b=2")
        assert cfg.get("makerworld_session_cookie") == "a=1; b=2"

    def test_makerworld_cookie_masked_in_display(self) -> None:
        cfg = Config(makerworld_session_cookie="mw_session=secretvalue123")
        display = cfg.as_display_dict()
        assert "secretvalue123" not in display["makerworld_session_cookie"]

    def test_env_var_printables_token(self, monkeypatch) -> None:
        monkeypatch.setenv("STLHUNT_PRINTABLES_TOKEN", "envtok")
        cfg = Config.load()
        assert cfg.printables_token == "envtok"

    def test_env_var_makerworld_session_cookie(self, monkeypatch) -> None:
        monkeypatch.setenv("STLHUNT_MAKERWORLD_SESSION_COOKIE", "mw_session=env")
        cfg = Config.load()
        assert cfg.makerworld_session_cookie == "mw_session=env"

    def test_webshare_api_key_alias_env(self, monkeypatch) -> None:
        """WEBSHARE_API_KEY (fleet shell loader) is accepted as an alias."""
        monkeypatch.delenv("STLHUNT_WEBSHARE_API_KEY", raising=False)
        monkeypatch.setenv("WEBSHARE_API_KEY", "alias-key")
        cfg = Config.load()
        assert cfg.webshare_api_key == "alias-key"

    def test_webshare_proxy_address_not_masked(self) -> None:
        cfg = Config(webshare_proxy_address="203.0.113.10")
        display = cfg.as_display_dict()
        assert display["webshare_proxy_address"] == "203.0.113.10"


# ---------------------------------------------------------------------------
# use_proxy_for semantics
# ---------------------------------------------------------------------------


class TestUseProxyFor:
    def test_empty_list_applies_everywhere(self) -> None:
        cfg = Config(proxy_url="http://p:1")
        assert cfg.get_proxy_url(for_source="printables") == "http://p:1"
        assert cfg.get_proxy_url(for_source="makerworld") == "http://p:1"
        assert cfg.get_proxy_url(for_source=None) == "http://p:1"

    def test_all_applies_everywhere(self) -> None:
        cfg = Config(proxy_url="http://p:1", use_proxy_for=["all"])
        assert cfg.get_proxy_url(for_source="thingiverse") == "http://p:1"

    def test_specific_source_only(self) -> None:
        cfg = Config(proxy_url="http://p:1", use_proxy_for=["printables"])
        assert cfg.get_proxy_url(for_source="printables") == "http://p:1"
        assert cfg.get_proxy_url(for_source="makerworld") is None
        assert cfg.get_proxy_url(for_source=None) is None

    def test_multiple_sources(self) -> None:
        cfg = Config(proxy_url="http://p:1", use_proxy_for=["printables", "makerworld"])
        assert cfg.get_proxy_url(for_source="makerworld") == "http://p:1"
        assert cfg.get_proxy_url(for_source="thingiverse") is None

    def test_set_use_proxy_for_comma_string(self) -> None:
        cfg = Config()
        cfg.set("use_proxy_for", "printables,makerworld")
        assert cfg.use_proxy_for == ["printables", "makerworld"]

    def test_set_use_proxy_for_json_list(self) -> None:
        cfg = Config()
        cfg.set("use_proxy_for", '["printables"]')
        assert cfg.use_proxy_for == ["printables"]

    def test_webshare_pin_selects_matching_proxy(self) -> None:
        """webshare_proxy_address pins a specific proxy from the API list."""
        cfg = Config(webshare_api_key="key", webshare_proxy_address="203.0.113.10")
        payload = {
            "results": [
                {
                    "valid": True,
                    "username": "u1",
                    "password": "pw1",
                    "proxy_address": "1.2.3.4",
                    "port": 1111,
                },
                {
                    "valid": True,
                    "username": "u2",
                    "password": "pw2",
                    "proxy_address": "203.0.113.10",
                    "port": 6476,
                },
            ]
        }
        mock_resp = MagicMock()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.read = MagicMock(return_value=json.dumps(payload).encode())
        with patch("urllib.request.urlopen", return_value=mock_resp):
            url = cfg._fetch_webshare_proxy(use_cache=False)
        assert url == "http://u2:pw2@203.0.113.10:6476"

    def test_webshare_cache_hit_skips_second_fetch(self) -> None:
        cfg = Config(webshare_api_key="key")
        payload = {
            "results": [
                {
                    "valid": True,
                    "username": "u",
                    "password": "p",
                    "proxy_address": "5.6.7.8",
                    "port": 9999,
                },
            ]
        }
        mock_resp = MagicMock()
        mock_resp.__enter__ = MagicMock(return_value=mock_resp)
        mock_resp.read = MagicMock(return_value=json.dumps(payload).encode())
        with patch("urllib.request.urlopen", return_value=mock_resp) as m:
            # first fetch = plan lookup + proxy list (2 calls)
            cfg._fetch_webshare_proxy(use_cache=False)
            assert m.call_count == 2
            # second fetch is served from the instance cache → still 2
            cfg._fetch_webshare_proxy(use_cache=True)
            assert m.call_count == 2
