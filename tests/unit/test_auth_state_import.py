"""Unit tests for `stlhunt auth import-state` (printables / makerworld)."""

from __future__ import annotations

import json
from pathlib import Path

from stlhunt.config import Config

PRINTABLES_STATE = {
    "cookies": [
        {"name": "cf_clearance", "value": "cf123", "domain": ".printables.com"},
        {"name": "auth.access_token", "value": "eyJhbGci.test.token", "domain": ".printables.com"},
        {"name": "auth.refresh_token", "value": "refresh123", "domain": ".printables.com"},
        {"name": "auth.access_token_exp", "value": "1893456000", "domain": ".printables.com"},
        {"name": "sessionid", "value": "sid456", "domain": "account.prusa3d.com"},
    ],
    "origins": [],
}

MAKERWORLD_STATE = {
    "cookies": [
        {"name": "mw_session", "value": "sess789", "domain": ".makerworld.com"},
        {"name": "cf_clearance", "value": "cfmw", "domain": ".makerworld.com"},
        {"name": "unrelated", "value": "x", "domain": ".example.com"},
    ],
    "origins": [],
}


class TestImportStatePrintables:
    def test_saves_access_token(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(json.dumps(PRINTABLES_STATE))
        result = cli("auth", "import-state", "printables", str(state))
        assert result.exit_code == 0, result.output
        assert "printables_token" in result.output
        cfg = Config.load()
        assert cfg.printables_token == "eyJhbGci.test.token"
        # cookie header carries all auth.* cookies (longer-lived session)
        assert cfg.printables_session_cookie == (
            "auth.access_token=eyJhbGci.test.token; "
            "auth.refresh_token=refresh123; "
            "auth.access_token_exp=1893456000"
        )

    def test_missing_token_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        bad = {"cookies": [{"name": "other", "value": "x", "domain": ".printables.com"}]}
        state.write_text(json.dumps(bad))
        result = cli("auth", "import-state", "printables", str(state))
        assert result.exit_code == 1
        assert "auth.access_token" in result.output

    def test_missing_file_errors(self, cli, tmp_path: Path) -> None:
        result = cli("auth", "import-state", "printables", str(tmp_path / "nope.json"))
        assert result.exit_code == 1

    def test_invalid_json_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "bad.json"
        state.write_text("not json{")
        result = cli("auth", "import-state", "printables", str(state))
        assert result.exit_code == 1

    def test_unsupported_source_errors(self, cli) -> None:
        result = cli("auth", "import-state", "bogus-source", "/tmp/x.json")
        assert result.exit_code == 1
        assert "printables" in result.output


class TestImportStateMakerworld:
    def test_builds_cookie_header(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(json.dumps(MAKERWORLD_STATE))
        result = cli("auth", "import-state", "makerworld", str(state))
        assert result.exit_code == 0, result.output
        cfg = Config.load()
        assert cfg.makerworld_session_cookie == "mw_session=sess789; cf_clearance=cfmw"

    def test_no_matching_cookies_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        bad = {"cookies": [{"name": "a", "value": "b", "domain": ".elsewhere.com"}]}
        state.write_text(json.dumps(bad))
        result = cli("auth", "import-state", "makerworld", str(state))
        assert result.exit_code == 1


class TestAuthSlotsRegistered:
    def test_printables_in_auth_key_map(self) -> None:
        from stlhunt.main import AUTH_KEY_MAP

        assert AUTH_KEY_MAP["printables"] == "printables_token"
        assert AUTH_KEY_MAP["makerworld"] == "makerworld_session_cookie"

    def test_auth_set_printables(self, cli) -> None:
        result = cli("auth", "set", "printables", "tok123")
        assert result.exit_code == 0, result.output
        cfg = Config.load()
        assert cfg.printables_token == "tok123"

    def test_auth_set_makerworld(self, cli) -> None:
        result = cli("auth", "set", "makerworld", "mw_session=abc; x=1")
        assert result.exit_code == 0, result.output
        cfg = Config.load()
        assert cfg.makerworld_session_cookie == "mw_session=abc; x=1"


FAKE_V2_JWT = "eyJ" + "a" * 50 + "." + "b" * 90 + "." + "c" * 40
THINGIVERSE_STATE = {
    "cookies": [
        {"name": "PHPSESSID", "value": "sess123", "domain": ".thingiverse.com", "path": "/"},
        {"name": "cf_clearance", "value": "cf456", "domain": ".thingiverse.com", "path": "/"},
        {"name": "unrelated", "value": "x", "domain": ".example.com", "path": "/"},
    ],
    "origins": [
        {
            "origin": "https://www.thingiverse.com",
            "localStorage": [
                {
                    "name": "tv_access_token",
                    "value": json.dumps({"data": FAKE_V2_JWT, "expires": "2026-12-19T00:00:00Z"}),
                }
            ],
        }
    ],
}


class TestImportStateThingiverse:
    def test_saves_jwt_and_cookies(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(json.dumps(THINGIVERSE_STATE))
        result = cli("auth", "import-state", "thingiverse", str(state))
        assert result.exit_code == 0, result.output
        cfg = Config.load()
        assert cfg.thingiverse_token == FAKE_V2_JWT
        assert "Thingiverse" in result.output
        import os

        cookies_path = Path(os.environ["HOME"]) / ".config" / "stlhunt" / "cookies.json"
        raw = json.loads(cookies_path.read_text())
        names = {c["name"] for c in raw["cookies"]}
        assert {"PHPSESSID", "cf_clearance"} <= names
        assert "unrelated" not in names

    def test_missing_token_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(json.dumps({"cookies": THINGIVERSE_STATE["cookies"], "origins": []}))
        result = cli("auth", "import-state", "thingiverse", str(state))
        assert result.exit_code == 1
        assert "tv_access_token" in result.output

    def test_missing_cookies_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(
            json.dumps(
                {
                    "cookies": [],
                    "origins": [
                        {
                            "origin": "https://www.thingiverse.com",
                            "localStorage": [
                                {
                                    "name": "tv_access_token",
                                    "value": json.dumps({"data": FAKE_V2_JWT}),
                                }
                            ],
                        }
                    ],
                }
            )
        )
        result = cli("auth", "import-state", "thingiverse", str(state))
        assert result.exit_code == 1
        assert "cookies" in result.output.lower()


MMF_STATE = {
    "cookies": [
        {"name": "PHPSESSID", "value": "sid", "domain": ".myminifactory.com", "path": "/"},
        {"name": "REMEMBERME", "value": "rem", "domain": "www.myminifactory.com", "path": "/"},
        {"name": "unrelated", "value": "x", "domain": ".example.com", "path": "/"},
    ],
    "origins": [],
}


class TestImportStateMmf:
    def test_saves_cookie_header_and_imports(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(json.dumps(MMF_STATE))
        result = cli("auth", "import-state", "mmf", str(state))
        assert result.exit_code == 0, result.output
        cfg = Config.load()
        assert "PHPSESSID=sid" in (cfg.mmf_session_cookie or "")
        assert "REMEMBERME=rem" in (cfg.mmf_session_cookie or "")
        assert "unrelated" not in (cfg.mmf_session_cookie or "")

    def test_missing_cookies_errors(self, cli, tmp_path: Path) -> None:
        state = tmp_path / "state.json"
        state.write_text(
            json.dumps({"cookies": [{"name": "x", "value": "1", "domain": ".example.com"}]})
        )
        result = cli("auth", "import-state", "mmf", str(state))
        assert result.exit_code == 1
