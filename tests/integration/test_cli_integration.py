"""Subprocess integration tests for the stlhunt CLI (no imports of package code)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def isolated_home(tmp_path: Path) -> Path:
    home = tmp_path / "home"
    home.mkdir()
    return home


def run_cli(
    home: Path,
    *args: str,
    timeout: float = 90.0,
    extra_env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    env = {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("STLHUNT_") and k not in {"WEBSHARE_API_KEY", "ANTHROPIC_API_KEY"}
    }
    env["HOME"] = str(home)
    env["NO_COLOR"] = "1"
    env["PYTHONPATH"] = str(ROOT / "src")
    if extra_env:
        env.update(extra_env)
    return subprocess.run(
        [sys.executable, "-m", "stlhunt", *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


@pytest.mark.parametrize(
    "command",
    [
        [],
        ["search"],
        ["get"],
        ["download"],
        ["render"],
        ["gallery"],
        ["assess"],
        ["version"],
        ["docs"],
        ["completion"],
        ["sources"],
        ["sources", "list"],
        ["sources", "info"],
        ["sources", "proxy-test"],
        ["config"],
        ["config", "get"],
        ["config", "set"],
        ["config", "list"],
        ["skill"],
        ["skill", "print"],
        ["skill", "add"],
        ["auth"],
        ["auth", "status"],
        ["auth", "set"],
        ["auth", "import-state"],
        ["auth", "import-cookies"],
        ["bulk"],
        ["bulk", "list"],
        ["bulk", "info"],
        ["bulk", "fetch"],
    ],
)
def test_every_command_help_exits_zero(isolated_home: Path, command: list[str]) -> None:
    result = run_cli(isolated_home, *command, "--help", timeout=30)
    assert result.returncode == 0, result.stderr
    assert "Usage:" in result.stdout


def test_gnu_help_and_version_contract(isolated_home: Path) -> None:
    help_res = run_cli(isolated_home, "--help")
    assert help_res.returncode == 0
    assert "Report bugs to: https://github.com/roboalchemist/stlhunt/issues" in help_res.stdout
    assert "Home page: https://github.com/roboalchemist/stlhunt" in help_res.stdout

    version_res = run_cli(isolated_home, "--version")
    assert version_res.returncode == 0
    assert version_res.stdout.startswith("stlhunt ")
    assert "Copyright" in version_res.stdout
    assert "License MIT" in version_res.stdout

    short = run_cli(isolated_home, "-V")
    assert short.returncode == 0
    assert short.stdout == version_res.stdout


def test_cross_product_output_flags(isolated_home: Path) -> None:
    json_res = run_cli(isolated_home, "sources", "list", "--json")
    assert json_res.returncode == 0
    rows = json.loads(json_res.stdout)
    assert len(rows) == 29
    assert json_res.stderr == ""

    root_json = run_cli(isolated_home, "--json", "sources", "list")
    assert root_json.returncode == 0
    assert json.loads(root_json.stdout) == rows

    plain = run_cli(isolated_home, "sources", "list", "--plaintext")
    assert plain.returncode == 0
    assert plain.stdout.splitlines()[0] == "source\tavailable\tauth\tproxy"

    fields = run_cli(isolated_home, "sources", "list", "--json", "--fields", "source")
    assert fields.returncode == 0
    assert json.loads(fields.stdout) == [{"source": r["source"]} for r in rows]

    jq_res = run_cli(isolated_home, "sources", "list", "--json", "--jq", ".[0].source")
    assert jq_res.returncode == 0
    assert json.loads(jq_res.stdout) == rows[0]["source"]

    no_color = run_cli(isolated_home, "sources", "list", "--no-color")
    assert no_color.returncode == 0
    assert "Source" in no_color.stdout

    debug = run_cli(isolated_home, "sources", "list", "--json", "--fields", "source", "--debug")
    assert debug.returncode == 0
    assert "[debug]" in debug.stderr
    assert json.loads(debug.stdout)

    out_file = isolated_home / "sources.json"
    written = run_cli(
        isolated_home,
        "--output",
        str(out_file),
        "--json",
        "sources",
        "list",
    )
    assert written.returncode == 0
    assert json.loads(out_file.read_text()) == rows

    for name in ("bulk", "config", "auth"):
        args = [
            name,
            "list" if name != "auth" else "status",
            "--json",
            "--fields",
            "name" if name == "bulk" else "source" if name == "auth" else "mmf_api_key",
        ]
        res = run_cli(isolated_home, *args)
        assert res.returncode == 0, res.stderr
        json.loads(res.stdout)


def test_exit_codes_and_structured_errors(isolated_home: Path, tmp_path: Path) -> None:
    usage = run_cli(isolated_home, "search", "--json")
    assert usage.returncode == 2
    assert json.loads(usage.stderr)["code"] == "USAGE_ERROR"

    conflict = run_cli(isolated_home, "sources", "list", "--json", "--plaintext")
    assert conflict.returncode == 2
    assert json.loads(conflict.stderr)["code"] == "USAGE_ERROR"

    user = run_cli(isolated_home, "get", "bogus:1", "--json")
    assert user.returncode == 1
    assert json.loads(user.stderr)["code"] == "INVALID_REF"

    unknown_source = run_cli(
        isolated_home, "search", "x", "--source", "does-not-exist", "--json", "--no-collage"
    )
    assert unknown_source.returncode == 1
    assert json.loads(unknown_source.stderr)["code"] == "UNKNOWN_SOURCE"

    system = run_cli(isolated_home, "--json", "--output", str(tmp_path), "sources", "list")
    assert system.returncode == 3
    assert json.loads(system.stderr)["code"] == "OUTPUT_ERROR"


def test_docs_completion_and_live_public_search(isolated_home: Path) -> None:
    docs = run_cli(isolated_home, "docs")
    assert docs.returncode == 0
    assert docs.stdout.startswith("# stlhunt")

    for shell in ("bash", "zsh", "fish"):
        comp = run_cli(isolated_home, "completion", shell)
        assert comp.returncode == 0, comp.stderr
        assert comp.stdout.strip()
        assert "stub" not in comp.stdout.lower()

    # Live public API verification (no credentials required).
    live = run_cli(
        isolated_home,
        "search",
        "gear",
        "--source",
        "printables",
        "--limit",
        "1",
        "--json",
        "--no-collage",
        "--quiet",
        timeout=90,
    )
    assert live.returncode == 0, live.stderr
    results = json.loads(live.stdout)
    assert isinstance(results, list) and len(results) == 1
    assert results[0]["source"] == "printables"
    assert results[0]["id"]
    assert live.stderr == ""

    ref = f"{results[0]['source']}:{results[0]['id']}"
    got = run_cli(
        isolated_home,
        "get",
        ref,
        "--json",
        "--fields",
        "source,id,title",
        timeout=90,
    )
    assert got.returncode == 0, got.stderr
    got_data = json.loads(got.stdout)
    assert set(got_data) == {"source", "id", "title"}
    assert got_data["id"] == results[0]["id"]

    got_plain = run_cli(isolated_home, "get", ref, "--plaintext", timeout=90)
    assert got_plain.returncode == 0, got_plain.stderr
    assert got_plain.stdout.strip()

    downloaded = run_cli(
        isolated_home,
        "download",
        ref,
        "--dry-run",
        "--no-images",
        "--json",
        timeout=90,
    )
    assert downloaded.returncode == 0, downloaded.stderr
    dl_payload = json.loads(downloaded.stdout)
    assert dl_payload["dry_run"] is True
    assert isinstance(dl_payload["planned"], list)

    downloaded_plain = run_cli(
        isolated_home,
        "download",
        ref,
        "--dry-run",
        "--no-images",
        "--plaintext",
        timeout=90,
    )
    assert downloaded_plain.returncode == 0, downloaded_plain.stderr


@pytest.mark.skipif(os.environ.get("READONLY") == "1", reason="READONLY=1 skips write tests")
def test_write_command_skill_add(isolated_home: Path, tmp_path: Path) -> None:
    dest = tmp_path / "installed-skill"
    result = run_cli(isolated_home, "skill", "add", "--dest", str(dest))
    assert result.returncode == 0, result.stderr
    assert (dest / "SKILL.md").is_file()
    assert (dest / "reference" / "commands.md").is_file()


def _fixtures(tmp_path: Path) -> dict[str, str]:
    stl = tmp_path / "part.stl"
    stl.write_text("solid x\nendsolid x\n")
    img_dir = tmp_path / "imgs"
    img_dir.mkdir()
    (img_dir / "view.png").write_bytes(b"fake-image")
    state = tmp_path / "printables_state.json"
    state.write_text(
        json.dumps(
            {
                "cookies": [
                    {"name": "auth.access_token", "value": "tok", "domain": ".printables.com"}
                ],
                "origins": [],
            }
        )
    )
    cookies = tmp_path / "cookies.txt"
    cookies.write_text(".thingiverse.com\tTRUE\t/\tFALSE\t0\ttoken\tmy_tv_token\n")
    return {
        "stl": str(stl),
        "img_dir": str(img_dir),
        "state": str(state),
        "cookies": str(cookies),
    }


def test_dry_run_mutations_do_not_write(isolated_home: Path, tmp_path: Path) -> None:
    fx = _fixtures(tmp_path)
    cfg_dir = isolated_home / ".config" / "stlhunt"
    cfg_path = cfg_dir / "config.json"
    cookies_path = cfg_dir / "cookies.json"

    config_res = run_cli(
        isolated_home, "config", "set", "default_format", "json", "--dry-run", "--json"
    )
    assert config_res.returncode == 0, config_res.stderr
    assert json.loads(config_res.stdout)["dry_run"] is True
    assert not cfg_path.exists()

    auth_res = run_cli(isolated_home, "auth", "set", "thingiverse", "TOKEN", "--dry-run", "--json")
    assert auth_res.returncode == 0, auth_res.stderr
    assert json.loads(auth_res.stdout)["saved"] is False
    assert not cfg_path.exists()

    state_res = run_cli(
        isolated_home,
        "auth",
        "import-state",
        "printables",
        fx["state"],
        "--dry-run",
        "--json",
    )
    assert state_res.returncode == 0, state_res.stderr
    assert json.loads(state_res.stdout)["saved"] is False
    assert not cfg_path.exists()
    assert not cookies_path.exists()

    cookies_res = run_cli(
        isolated_home,
        "auth",
        "import-cookies",
        "thingiverse",
        fx["cookies"],
        "--dry-run",
        "--json",
    )
    assert cookies_res.returncode == 0, cookies_res.stderr
    assert json.loads(cookies_res.stdout)["saved"] is False
    assert not cfg_path.exists()
    assert not cookies_path.exists()

    skill_dest = tmp_path / "skill-not-installed"
    skill_res = run_cli(isolated_home, "skill", "add", "--dest", str(skill_dest), "--dry-run")
    assert skill_res.returncode == 0, skill_res.stderr
    assert "[dry-run] Would install skill to" in skill_res.stdout
    assert not skill_dest.exists()


MATRIX_SPECS = [
    ("version", ["version"], "name,version", ".name"),
    ("sources-list", ["sources", "list"], "source", ".[0].source"),
    ("sources-info", ["sources", "info", "printables"], "source,available", ".source"),
    ("config-list", ["config", "list"], "default_format", ".default_format"),
    ("config-get", ["config", "get", "default_format"], "key", ".key"),
    (
        "config-set",
        ["config", "set", "default_format", "json", "--dry-run"],
        "key,value",
        ".key",
    ),
    ("auth-status", ["auth", "status"], "source", ".[0].source"),
    (
        "auth-set",
        ["auth", "set", "thingiverse", "TOKEN", "--dry-run"],
        "source,config_key",
        ".source",
    ),
    (
        "auth-import-state",
        ["auth", "import-state", "printables", "{state}", "--dry-run"],
        "source,cookie_count",
        ".source",
    ),
    (
        "auth-import-cookies",
        ["auth", "import-cookies", "thingiverse", "{cookies}", "--dry-run"],
        "source,config_key",
        ".source",
    ),
    ("bulk-list", ["bulk", "list"], "name", ".[0].name"),
    ("bulk-info", ["bulk", "info", "freecad-library"], "name,category", ".name"),
    (
        "bulk-fetch",
        ["bulk", "fetch", "freecad-library", "--dry-run"],
        "dry_run",
        ".dry_run",
    ),
    ("render", ["render", "{stl}", "--dry-run"], "dry_run,rendered", ".dry_run"),
    (
        "gallery",
        ["gallery", "{img_dir}", "--dry-run", "--no-wall"],
        "dry_run,image_count",
        ".dry_run",
    ),
]


def _assert_fields_selected(payload: object, fields: str) -> None:
    names = {f.strip() for f in fields.split(",") if f.strip()}
    if isinstance(payload, list):
        assert payload
        for item in payload:
            assert isinstance(item, dict)
            assert set(item) <= names
            assert item
    else:
        assert isinstance(payload, dict)
        assert payload
        assert set(payload) <= names


@pytest.mark.parametrize(
    ("name", "template_args", "fields", "jq_expr"),
    MATRIX_SPECS,
    ids=[spec[0] for spec in MATRIX_SPECS],
)
def test_output_flag_matrix_every_command(
    isolated_home: Path,
    tmp_path: Path,
    name: str,
    template_args: list[str],
    fields: str,
    jq_expr: str,
) -> None:
    fx = _fixtures(tmp_path)
    args = [a.format(**fx) for a in template_args]

    json_res = run_cli(isolated_home, *args, "--json", timeout=30)
    assert json_res.returncode == 0, f"{name} --json: {json_res.stderr}"
    assert json_res.stderr == ""
    payload = json.loads(json_res.stdout)

    plain_res = run_cli(isolated_home, *args, "--plaintext", timeout=30)
    assert plain_res.returncode == 0, f"{name} --plaintext: {plain_res.stderr}"
    assert plain_res.stderr == ""
    assert plain_res.stdout.strip()

    fmt_json = run_cli(isolated_home, *args, "--format", "json", timeout=30)
    assert fmt_json.returncode == 0, f"{name} --format json: {fmt_json.stderr}"
    assert json.loads(fmt_json.stdout) == payload

    fmt_plain = run_cli(isolated_home, *args, "--format", "plaintext", timeout=30)
    assert fmt_plain.returncode == 0, f"{name} --format plaintext: {fmt_plain.stderr}"
    assert fmt_plain.stdout.strip()

    fields_res = run_cli(isolated_home, *args, "--json", "--fields", fields, timeout=30)
    assert fields_res.returncode == 0, f"{name} --fields: {fields_res.stderr}"
    assert fields_res.stderr == ""
    _assert_fields_selected(json.loads(fields_res.stdout), fields)

    jq_res = run_cli(isolated_home, *args, "--json", "--jq", jq_expr, timeout=30)
    assert jq_res.returncode == 0, f"{name} --jq: {jq_res.stderr}"
    assert jq_res.stderr == ""
    assert jq_res.stdout.strip()

    no_color = run_cli(isolated_home, *args, "--no-color", timeout=30)
    assert no_color.returncode == 0, f"{name} --no-color: {no_color.stderr}"
    assert no_color.stdout.strip()
    assert "\x1b[" not in no_color.stdout

    verbose = run_cli(isolated_home, *args, "--json", "--verbose", timeout=30)
    assert verbose.returncode == 0, f"{name} --verbose: {verbose.stderr}"
    assert json.loads(verbose.stdout) is not None

    debug = run_cli(isolated_home, *args, "--json", "--debug", timeout=30)
    assert debug.returncode == 0, f"{name} --debug: {debug.stderr}"
    assert "[debug]" in debug.stderr
    assert json.loads(debug.stdout) is not None

    quiet = run_cli(isolated_home, *args, "--json", "--debug", "--quiet", timeout=30)
    assert quiet.returncode == 0, f"{name} --quiet: {quiet.stderr}"
    assert quiet.stderr == ""
    assert json.loads(quiet.stdout) is not None

    silent = run_cli(isolated_home, *args, "--json", "--debug", "--silent", timeout=30)
    assert silent.returncode == 0, f"{name} --silent: {silent.stderr}"
    assert silent.stderr == ""
    assert json.loads(silent.stdout) is not None

    out_root = tmp_path / f"{name}-root.json"
    root_out = run_cli(isolated_home, "--output", str(out_root), "--json", *args, timeout=30)
    assert root_out.returncode == 0, f"{name} root --output: {root_out.stderr}"
    assert root_out.stdout == ""
    assert json.loads(out_root.read_text()) == payload

    if name not in {"render", "gallery"}:
        out_sub = tmp_path / f"{name}-sub.json"
        sub_out = run_cli(isolated_home, *args, "--output", str(out_sub), "--json", timeout=30)
        assert sub_out.returncode == 0, f"{name} sub --output: {sub_out.stderr}"
        assert sub_out.stdout == ""
        assert json.loads(out_sub.read_text()) == payload


def test_live_search_output_flags(isolated_home: Path) -> None:
    common = [
        "search",
        "bearing",
        "--source",
        "freecad",
        "--limit",
        "1",
        "--no-collage",
    ]
    js = run_cli(isolated_home, *common, "--json", timeout=90)
    assert js.returncode == 0, js.stderr
    rows = json.loads(js.stdout)
    assert isinstance(rows, list) and len(rows) == 1
    assert rows[0]["source"] == "freecad"

    plain = run_cli(isolated_home, *common, "--plaintext", timeout=90)
    assert plain.returncode == 0, plain.stderr
    assert "\t" in plain.stdout

    fields = run_cli(isolated_home, *common, "--json", "--fields", "source,id", timeout=90)
    assert fields.returncode == 0, fields.stderr
    field_rows = json.loads(fields.stdout)
    assert set(field_rows[0]) == {"source", "id"}

    jq_res = run_cli(isolated_home, *common, "--json", "--jq", ".[0].source", timeout=90)
    assert jq_res.returncode == 0, jq_res.stderr
    assert json.loads(jq_res.stdout) == "freecad"

    fmt_json = run_cli(isolated_home, *common, "--format", "json", timeout=90)
    assert fmt_json.returncode == 0, fmt_json.stderr
    assert json.loads(fmt_json.stdout) == rows

    no_color = run_cli(isolated_home, *common, "--no-color", timeout=90)
    assert no_color.returncode == 0, no_color.stderr
    assert no_color.stdout.strip()

    debug = run_cli(isolated_home, *common, "--json", "--debug", timeout=90)
    assert debug.returncode == 0, debug.stderr
    assert "[debug]" in debug.stderr
    assert json.loads(debug.stdout)


def test_assess_missing_api_key_error_modes(isolated_home: Path, tmp_path: Path) -> None:
    (tmp_path / "image.png").write_bytes(b"fake-image")
    js = run_cli(isolated_home, "assess", str(tmp_path), "--prompt", "test", "--json", timeout=60)
    assert js.returncode in (1, 3)
    payload = json.loads(js.stderr)
    assert payload["code"] in {"SYSTEM_ERROR", "MISSING_API_KEY"}

    txt = run_cli(isolated_home, "assess", str(tmp_path), "--prompt", "test", timeout=60)
    assert txt.returncode in (1, 3)
    assert "Assessment failed" in txt.stderr or "ANTHROPIC_API_KEY" in txt.stderr


def test_sources_proxy_test_no_proxy_error(isolated_home: Path) -> None:
    js = run_cli(isolated_home, "sources", "proxy-test", "--json")
    assert js.returncode == 1
    assert json.loads(js.stderr)["code"] == "NO_PROXY_CONFIGURED"
