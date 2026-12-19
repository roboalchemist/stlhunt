"""Unit tests for the stlhunt auth command group."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path
from unittest.mock import MagicMock, patch

from typer.testing import CliRunner

from stlhunt.main import AUTH_KEY_MAP, _parse_netscape_cookie, app
from tests.helpers import combined_output

runner = CliRunner()


# ---------------------------------------------------------------------------
# auth status
# ---------------------------------------------------------------------------


class TestAuthStatus:
    def test_status_exits_0(self) -> None:
        """stlhunt auth status exits 0 without any credentials set."""
        result = runner.invoke(app, ["auth", "status"])
        assert result.exit_code == 0

    def test_status_table_contains_all_sources(self) -> None:
        """auth status table lists every source in AUTH_KEY_MAP."""
        result = runner.invoke(app, ["auth", "status"])
        assert result.exit_code == 0
        for source in AUTH_KEY_MAP:
            assert source in result.output

    def test_status_json_format(self) -> None:
        """auth status --format json returns a valid JSON array."""
        result = runner.invoke(app, ["auth", "status", "--format", "json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert isinstance(data, list)
        sources_in_output = {row["source"] for row in data}
        assert sources_in_output == set(AUTH_KEY_MAP.keys())

    def test_status_shows_set_when_token_present(self, tmp_path: Path) -> None:
        """auth status shows SET for a source when its config key is populated."""
        from stlhunt.config import Config

        cfg = Config()
        cfg.thingiverse_token = "abc12345"

        with patch("stlhunt.config.get_config", return_value=cfg):
            result = runner.invoke(app, ["auth", "status", "--format", "json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        tv_row = next(r for r in data if r["source"] == "thingiverse")
        assert tv_row["set"] is True
        assert "SET" in tv_row["status"]

    def test_status_shows_not_set_when_no_token(self) -> None:
        """auth status shows NOT SET for sources with no credential."""
        from stlhunt.config import Config

        cfg = Config()  # all fields None

        with patch("stlhunt.config.get_config", return_value=cfg):
            result = runner.invoke(app, ["auth", "status", "--format", "json"])

        assert result.exit_code == 0
        data = json.loads(result.output)
        for row in data:
            assert row["set"] is False
            assert "NOT SET" in row["status"]


# ---------------------------------------------------------------------------
# auth set
# ---------------------------------------------------------------------------


class TestAuthSet:
    def test_set_valid_source_exits_0(self, tmp_path: Path) -> None:
        """auth set thingiverse TOKEN stores in config and exits 0."""
        from stlhunt.config import Config

        cfg = Config()
        cfg.save = MagicMock()  # prevent actual disk write

        with patch("stlhunt.config.get_config", return_value=cfg):
            result = runner.invoke(app, ["auth", "set", "thingiverse", "MY_TOKEN"])

        assert result.exit_code == 0
        assert cfg.thingiverse_token == "MY_TOKEN"
        cfg.save.assert_called_once()

    def test_set_stores_correct_config_key(self) -> None:
        """Each source maps to the correct config field."""
        from stlhunt.config import Config

        test_cases = [
            ("thingiverse", "thingiverse_token", "tok1"),
            ("grabcad", "grabcad_session_cookie", "sess1"),
            ("cgtrader", "cgtrader_api_token", "cgapi1"),
            ("mmf", "mmf_api_key", "mmfkey1"),
            ("webshare", "webshare_api_key", "wskey1"),
        ]
        for source, field, value in test_cases:
            cfg = Config()
            cfg.save = MagicMock()
            with patch("stlhunt.config.get_config", return_value=cfg):
                result = runner.invoke(app, ["auth", "set", source, value])
            assert result.exit_code == 0, f"Failed for {source}: {result.output}"
            assert getattr(cfg, field) == value, f"Field mismatch for {source}"

    def test_set_unknown_source_exits_1(self) -> None:
        """auth set with an unknown source exits 1."""
        result = runner.invoke(app, ["auth", "set", "nonexistent_source", "SOMEVALUE"])
        assert result.exit_code == 1

    def test_set_unknown_source_error_message(self) -> None:
        """Error message for unknown source includes the bad source name."""
        result = runner.invoke(app, ["auth", "set", "bad_source", "value"])
        combined = combined_output(result)
        assert "bad_source" in combined

    def test_set_confirms_with_output(self) -> None:
        """auth set prints a confirmation message on success."""
        from stlhunt.config import Config

        cfg = Config()
        cfg.save = MagicMock()

        with patch("stlhunt.config.get_config", return_value=cfg):
            result = runner.invoke(app, ["auth", "set", "thingiverse", "TOK"])

        assert result.exit_code == 0
        assert "thingiverse" in result.output


# ---------------------------------------------------------------------------
# _parse_netscape_cookie
# ---------------------------------------------------------------------------


class TestParseNetscapeCookie:
    def _make_cookie_file(self, tmp_path: Path, content: str) -> Path:
        p = tmp_path / "cookies.txt"
        p.write_text(content, encoding="utf-8")
        return p

    def test_extracts_matching_cookie(self, tmp_path: Path) -> None:
        """Returns the cookie value when domain and name match."""
        content = textwrap.dedent("""\
            # HTTP Cookie File
            # Generated by Cookie Editor
            .thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tabc123xyz
        """)
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result == "abc123xyz"

    def test_strips_leading_dot_from_domain(self, tmp_path: Path) -> None:
        """Leading dot in cookie domain is stripped before matching."""
        content = ".grabcad.com\tTRUE\t/\tFALSE\t0\t_grabcad_session\tsess_val\n"
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "grabcad.com", "_grabcad_session")
        assert result == "sess_val"

    def test_returns_none_when_name_not_found(self, tmp_path: Path) -> None:
        """Returns None when the cookie name is not present for the domain."""
        content = ".thingiverse.com\tTRUE\t/\tFALSE\t0\tother_cookie\tvalue\n"
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result is None

    def test_returns_none_when_domain_not_found(self, tmp_path: Path) -> None:
        """Returns None when the domain is not in the file."""
        content = ".example.com\tTRUE\t/\tFALSE\t0\ttoken\tsomething\n"
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result is None

    def test_skips_comment_lines(self, tmp_path: Path) -> None:
        """Lines starting with '#' are treated as comments and ignored."""
        content = textwrap.dedent("""\
            # This is a comment
            # Another comment
            .thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\treal_value
        """)
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result == "real_value"

    def test_skips_short_lines(self, tmp_path: Path) -> None:
        """Lines with fewer than 7 tab-separated fields are skipped gracefully."""
        content = textwrap.dedent("""\
            incomplete_line\tonly\ttwo
            .thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tgood_value
        """)
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result == "good_value"

    def test_returns_first_match(self, tmp_path: Path) -> None:
        """When multiple rows match, the first matching value is returned."""
        content = textwrap.dedent("""\
            .thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tfirst
            .thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tsecond
        """)
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result == "first"

    def test_empty_file_returns_none(self, tmp_path: Path) -> None:
        """An empty cookie file returns None without raising."""
        f = self._make_cookie_file(tmp_path, "")
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result is None

    def test_case_insensitive_domain(self, tmp_path: Path) -> None:
        """Domain matching is case-insensitive."""
        content = ".Thingiverse.COM\tTRUE\t/\tFALSE\t0\ttoken\tmixed_case_val\n"
        f = self._make_cookie_file(tmp_path, content)
        result = _parse_netscape_cookie(f, "thingiverse.com", "token")
        assert result == "mixed_case_val"


# ---------------------------------------------------------------------------
# auth import-cookies — CLI invocation
# ---------------------------------------------------------------------------


class TestAuthImportCookies:
    def test_no_args_exits_2(self) -> None:
        """auth import-cookies with only source and no file/browser exits 2 (usage)."""
        result = runner.invoke(app, ["auth", "import-cookies", "thingiverse"])
        assert result.exit_code == 2

    def test_no_args_error_message(self) -> None:
        """Error message instructs the user to provide --from-browser or a file."""
        result = runner.invoke(app, ["auth", "import-cookies", "thingiverse"])
        combined = combined_output(result)
        assert "--from-browser" in combined or "file" in combined.lower()

    def test_unsupported_source_exits_1(self) -> None:
        """auth import-cookies with a source that has no domain mapping exits 1."""
        result = runner.invoke(app, ["auth", "import-cookies", "mmf"])
        assert result.exit_code == 1

    def test_cookie_file_not_found_exits_1(self, tmp_path: Path) -> None:
        """auth import-cookies with a non-existent cookie file exits 1."""
        missing = tmp_path / "does_not_exist.txt"
        result = runner.invoke(app, ["auth", "import-cookies", "thingiverse", str(missing)])
        assert result.exit_code == 1

    def test_cookie_file_cookie_not_found_exits_1(self, tmp_path: Path) -> None:
        """auth import-cookies with a file that doesn't contain the required cookie exits 1."""
        cookie_file = tmp_path / "cookies.txt"
        cookie_file.write_text("# no relevant cookies here\n")
        result = runner.invoke(app, ["auth", "import-cookies", "thingiverse", str(cookie_file)])
        assert result.exit_code == 1

    def test_cookie_file_valid_stores_token(self, tmp_path: Path) -> None:
        """auth import-cookies with a valid Netscape file stores the token."""
        from stlhunt.config import Config

        content = ".thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tmy_tv_token\n"
        cookie_file = tmp_path / "cookies.txt"
        cookie_file.write_text(content)

        cfg = Config()
        cfg.save = MagicMock()

        with patch("stlhunt.config.get_config", return_value=cfg):
            result = runner.invoke(app, ["auth", "import-cookies", "thingiverse", str(cookie_file)])

        assert result.exit_code == 0
        assert cfg.thingiverse_token == "my_tv_token"
        cfg.save.assert_called_once()

    def test_from_browser_no_browser_cookie3_exits_3(self) -> None:
        """auth import-cookies --from-browser exits 3 when optional dependency is missing."""
        with patch.dict("sys.modules", {"browser_cookie3": None}):
            result = runner.invoke(
                app, ["auth", "import-cookies", "thingiverse", "--from-browser", "chrome"]
            )
        assert result.exit_code == 3

    def test_from_browser_unknown_browser_exits_2(self) -> None:
        """auth import-cookies --from-browser with an unknown browser name exits 2."""
        mock_bc3 = MagicMock()
        # mock_bc3 does NOT have an attribute for 'amigabrowser'
        del mock_bc3.amigabrowser  # ensure AttributeError / None via getattr

        with patch.dict("sys.modules", {"browser_cookie3": mock_bc3}):
            result = runner.invoke(
                app,
                ["auth", "import-cookies", "thingiverse", "--from-browser", "amigabrowser"],
            )
        assert result.exit_code == 2

    def test_from_browser_success(self) -> None:
        """auth import-cookies --from-browser extracts cookie and stores token."""
        from stlhunt.config import Config

        mock_cookie = MagicMock()
        mock_cookie.name = "token"
        mock_cookie.value = "browser_extracted_token"

        mock_jar = [mock_cookie]
        mock_bc3 = MagicMock()
        mock_bc3.chrome = MagicMock(return_value=mock_jar)

        cfg = Config()
        cfg.save = MagicMock()

        with patch.dict("sys.modules", {"browser_cookie3": mock_bc3}):
            with patch("stlhunt.config.get_config", return_value=cfg):
                result = runner.invoke(
                    app,
                    ["auth", "import-cookies", "thingiverse", "--from-browser", "chrome"],
                )

        assert result.exit_code == 0
        assert cfg.thingiverse_token == "browser_extracted_token"
        cfg.save.assert_called_once()

    def test_from_browser_cookie_not_found_exits_1(self) -> None:
        """auth import-cookies --from-browser exits 1 when the cookie name is absent in the jar."""
        mock_cookie = MagicMock()
        mock_cookie.name = "some_other_cookie"
        mock_cookie.value = "irrelevant"

        mock_jar = [mock_cookie]
        mock_bc3 = MagicMock()
        mock_bc3.chrome = MagicMock(return_value=mock_jar)

        with patch.dict("sys.modules", {"browser_cookie3": mock_bc3}):
            result = runner.invoke(
                app,
                ["auth", "import-cookies", "thingiverse", "--from-browser", "chrome"],
            )

        assert result.exit_code == 1


# ---------------------------------------------------------------------------
# auth --help
# ---------------------------------------------------------------------------


class TestAuthHelp:
    def test_auth_help_exits_0(self) -> None:
        """stlhunt auth --help exits 0."""
        result = runner.invoke(app, ["auth", "--help"])
        assert result.exit_code == 0

    def test_auth_help_lists_subcommands(self) -> None:
        """auth --help mentions the three subcommands."""
        result = runner.invoke(app, ["auth", "--help"])
        assert "status" in result.output
        assert "set" in result.output
        assert "import-cookies" in result.output
