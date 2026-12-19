"""Unit tests for --dry-run on mutating commands and group help examples."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from stlhunt.config import Config
from stlhunt.main import app
from tests.helpers import cli_runner

FAKE_V2_JWT = "eyJ" + "a" * 50 + "." + "b" * 90 + "." + "c" * 40


@pytest.fixture
def sep_runner():
    return cli_runner()


def _run(runner, *args: str):
    return runner.invoke(app, list(args))


def test_config_set_dry_run_output_modes_and_no_write(cli) -> None:
    config_path = Config.config_path()
    res = cli("config", "set", "default_format", "json", "--dry-run", "--json")
    assert res.exit_code == 0, res.output
    assert json.loads(res.output) == {
        "dry_run": True,
        "key": "default_format",
        "value": "json",
        "saved": False,
    }
    assert not config_path.exists()

    plain = cli("config", "set", "default_format", "json", "--dry-run", "--plaintext")
    assert plain.exit_code == 0, plain.output
    assert "default_format\tjson\tfalse" in plain.output
    assert not config_path.exists()

    table = cli("config", "set", "default_format", "json", "--dry-run")
    assert table.exit_code == 0, table.output
    assert "[dry-run] Would set default_format = 'json'" in table.output
    assert not config_path.exists()

    masked = cli("config", "set", "mmf_api_key", "supersecret", "--dry-run", "--json")
    assert masked.exit_code == 0, masked.output
    payload = json.loads(masked.output)
    assert payload["value"] == "supe****"
    assert payload["saved"] is False
    assert not config_path.exists()

    unknown = cli("config", "set", "nonexistent_key", "value", "--dry-run", "--json")
    assert unknown.exit_code == 1
    assert not config_path.exists()


def test_auth_set_dry_run_output_modes_and_no_write(sep_runner) -> None:
    config_path = Config.config_path()
    js = _run(sep_runner, "auth", "set", "thingiverse", "MY_TOKEN", "--dry-run", "--json")
    assert js.exit_code == 0, js.stdout
    payload = json.loads(js.stdout)
    assert payload == {
        "source": "thingiverse",
        "config_key": "thingiverse_token",
        "saved": False,
        "dry_run": True,
    }
    assert not config_path.exists()

    plain = _run(sep_runner, "auth", "set", "thingiverse", "MY_TOKEN", "--dry-run", "--plaintext")
    assert plain.exit_code == 0, plain.stderr
    assert "thingiverse\tthingiverse_token\tfalse\ttrue" in plain.stdout
    assert not config_path.exists()

    table = _run(sep_runner, "auth", "set", "thingiverse", "MY_TOKEN", "--dry-run")
    assert table.exit_code == 0, table.stderr
    assert "[dry-run] Would save thingiverse auth (thingiverse_token) to config." in table.stdout
    assert not config_path.exists()

    with patch("stlhunt.session_store.CookieStore.replace_cookie_header") as replace_cookie:
        trace = _run(sep_runner, "auth", "set", "traceparts", "a=b", "--dry-run", "--json")
    assert trace.exit_code == 0, trace.stderr
    replace_cookie.assert_not_called()
    assert not config_path.exists()

    bad = _run(sep_runner, "auth", "set", "bogus", "x", "--dry-run", "--json")
    assert bad.exit_code == 1
    assert json.loads(bad.stderr)["code"] == "UNKNOWN_SOURCE"


def test_auth_import_state_dry_run_all_sources(cli, tmp_path: Path) -> None:
    cases = {
        "printables": {
            "cookies": [
                {"name": "auth.access_token", "value": "tok", "domain": ".printables.com"},
                {"name": "auth.refresh_token", "value": "ref", "domain": ".printables.com"},
            ]
        },
        "makerworld": {
            "cookies": [{"name": "mw_session", "value": "sess", "domain": ".makerworld.com"}]
        },
        "traceparts": {
            "cookies": [{"name": "apollo_auth", "value": "auth", "domain": ".traceparts.com"}]
        },
        "mmf": {"cookies": [{"name": "PHPSESSID", "value": "sid", "domain": ".myminifactory.com"}]},
        "thingiverse": {
            "cookies": [{"name": "PHPSESSID", "value": "sid", "domain": ".thingiverse.com"}],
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
        },
        "grabcad": {
            "cookies": [{"name": "_grabcad_session", "value": "sess", "domain": ".grabcad.com"}]
        },
    }
    for source, state in cases.items():
        state_file = tmp_path / f"{source}.json"
        state_file.write_text(json.dumps(state))
        res = cli("auth", "import-state", source, str(state_file), "--dry-run", "--json")
        assert res.exit_code == 0, f"{source}: {res.output}"
        payload = json.loads(res.output)
        assert payload["source"] == source
        assert payload["dry_run"] is True
        assert payload["saved"] is False
        assert not Config.config_path().exists()
        cookies_json = Config.config_path().parent / "cookies.json"
        assert not cookies_json.exists()


def test_auth_import_state_dry_run_modes_and_validation(sep_runner, tmp_path: Path) -> None:
    state = tmp_path / "state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "auth.access_token", "value": "tok", "domain": ".printables.com"}
                ]
            }
        )
    )
    plain = _run(
        sep_runner, "auth", "import-state", "printables", str(state), "--dry-run", "--plaintext"
    )
    assert plain.exit_code == 0, plain.stderr
    assert "printables\tfalse\ttrue" in plain.stdout
    assert "dry_run" in plain.stdout

    table = _run(sep_runner, "auth", "import-state", "printables", str(state), "--dry-run")
    assert table.exit_code == 0, table.stderr
    assert "[dry-run] Would save printables auth" in table.stdout

    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"cookies": [{"name": "other", "value": "x", "domain": ".x.com"}]}))
    missing = _run(
        sep_runner, "auth", "import-state", "printables", str(bad), "--dry-run", "--json"
    )
    assert missing.exit_code == 1
    assert json.loads(missing.stderr)["code"] == "INVALID_STATE_FILE"

    missing_file = _run(
        sep_runner,
        "auth",
        "import-state",
        "printables",
        str(tmp_path / "nope.json"),
        "--dry-run",
        "--json",
    )
    assert missing_file.exit_code == 1
    assert json.loads(missing_file.stderr)["code"] == "FILE_NOT_FOUND"


def test_auth_import_cookies_dry_run_output_modes_and_no_write(sep_runner, tmp_path: Path) -> None:
    cookie_file = tmp_path / "cookies.txt"
    cookie_file.write_text(".thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tmy_tv_token\n")

    js = _run(
        sep_runner,
        "auth",
        "import-cookies",
        "thingiverse",
        str(cookie_file),
        "--dry-run",
        "--json",
    )
    assert js.exit_code == 0, js.stderr
    assert json.loads(js.stdout) == {
        "source": "thingiverse",
        "saved": False,
        "dry_run": True,
        "config_key": "thingiverse_token",
    }
    assert not Config.config_path().exists()
    assert not (Config.config_path().parent / "cookies.json").exists()

    plain = _run(
        sep_runner,
        "auth",
        "import-cookies",
        "thingiverse",
        str(cookie_file),
        "--dry-run",
        "--plaintext",
    )
    assert plain.exit_code == 0, plain.stderr
    assert "thingiverse\tfalse\ttrue" in plain.stdout

    table = _run(sep_runner, "auth", "import-cookies", "thingiverse", str(cookie_file), "--dry-run")
    assert table.exit_code == 0, table.stderr
    assert "[dry-run] Would save thingiverse session cookie" in table.stdout
    assert not Config.config_path().exists()


def test_auth_import_cookies_dry_run_from_browser_skips_store(sep_runner) -> None:
    mock_cookie = MagicMock()
    mock_cookie.name = "token"
    mock_cookie.value = "browser_token"
    mock_bc3 = MagicMock()
    mock_bc3.chrome = MagicMock(return_value=[mock_cookie])

    with (
        patch.dict("sys.modules", {"browser_cookie3": mock_bc3}),
        patch("stlhunt.session_store.CookieStore.add") as add_cookie,
        patch("stlhunt.config.Config.save") as save_cfg,
    ):
        res = _run(
            sep_runner,
            "auth",
            "import-cookies",
            "thingiverse",
            "--from-browser",
            "chrome",
            "--dry-run",
            "--json",
        )
    assert res.exit_code == 0, res.stderr
    assert json.loads(res.stdout)["saved"] is False
    add_cookie.assert_not_called()
    save_cfg.assert_not_called()
    assert not Config.config_path().exists()


def test_skill_add_dry_run_does_not_write(tmp_path: Path, cli) -> None:
    skill_src = tmp_path / "skill_src"
    (skill_src / "reference").mkdir(parents=True)
    (skill_src / "SKILL.md").write_text("# stlhunt skill")
    (skill_src / "reference" / "commands.md").write_text("# commands")
    dest = tmp_path / "installed"

    with patch("stlhunt.main.find_skill_dir", return_value=skill_src):
        res = cli("skill", "add", "--dest", str(dest), "--dry-run")
    assert res.exit_code == 0, res.output
    assert "[dry-run] Would install skill to" in res.output
    assert str(dest) in res.output
    assert not dest.exists()

    with patch("stlhunt.main.find_skill_dir", return_value=None):
        missing = cli("skill", "add", "--dest", str(dest), "--dry-run")
    assert missing.exit_code == 1
    assert not dest.exists()


@pytest.mark.parametrize(
    "command",
    [
        [],
        ["sources"],
        ["config"],
        ["skill"],
        ["auth"],
        ["bulk"],
        ["search"],
        ["get"],
        ["download"],
        ["render"],
        ["gallery"],
        ["assess"],
        ["version"],
        ["docs"],
        ["completion"],
        ["sources", "list"],
        ["sources", "info"],
        ["sources", "proxy-test"],
        ["config", "get"],
        ["config", "set"],
        ["config", "list"],
        ["skill", "print"],
        ["skill", "add"],
        ["auth", "status"],
        ["auth", "set"],
        ["auth", "import-state"],
        ["auth", "import-cookies"],
        ["bulk", "list"],
        ["bulk", "info"],
        ["bulk", "fetch"],
    ],
)
def test_help_includes_examples_for_groups_and_commands(cli, command: list[str]) -> None:
    res = cli(*command, "--help")
    assert res.exit_code == 0, res.output
    assert "Examples:" in res.output
