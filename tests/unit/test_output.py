"""Tests for shared agent-forward output options and CLI standards."""

from __future__ import annotations

import dataclasses
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
import typer

from stlhunt import output
from stlhunt.main import app
from stlhunt.models import SearchResult, SourceName
from tests.helpers import cli_runner


@pytest.fixture
def sep_runner():
    return cli_runner()


def _run(runner, *args: str):
    return runner.invoke(app, list(args))


def test_filter_fields_dict_list_and_nested():
    data = {"id": "1", "title": "T", "creator": {"name": "C"}, "extra": 9}
    assert output.filter_fields(data, "id,creator.name") == {
        "id": "1",
        "creator": {"name": "C"},
    }
    rows = [{"id": "1", "title": "A", "x": 1}, {"id": "2", "title": "B", "x": 2}]
    assert output.filter_fields(rows, "id,title") == [
        {"id": "1", "title": "A"},
        {"id": "2", "title": "B"},
    ]
    assert output.filter_fields(rows, "missing,id") == [{"id": "1"}, {"id": "2"}]
    assert output.filter_fields(42, "id") == 42


def test_resolve_output_options_modes():
    output.reset_runtime_options()
    assert output.resolve_output_options().mode == "table"
    assert output.resolve_output_options("json").mode == "json"
    output.configure_runtime(fmt="plaintext")
    assert output.resolve_output_options().mode == "plaintext"
    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    assert output.resolve_output_options("table").mode == "json"
    output.reset_runtime_options()
    output.configure_runtime(plaintext=True)
    assert output.resolve_output_options("json").mode == "plaintext"
    output.reset_runtime_options()
    output.configure_runtime(fields="id,title")
    assert output.resolve_output_options("table").mode == "json"
    output.reset_runtime_options()
    output.configure_runtime(jq_expr=".[0].id")
    assert output.resolve_output_options("table").mode == "json"


def test_resolve_output_options_usage_errors():
    output.reset_runtime_options()
    with pytest.raises(typer.Exit) as exc:
        output.resolve_output_options("bogus")
    assert exc.value.exit_code == 2

    output.reset_runtime_options()
    output.configure_runtime(json_output=True, plaintext=True)
    with pytest.raises(typer.Exit) as exc2:
        output.resolve_output_options("table")
    assert exc2.value.exit_code == 2

    output.reset_runtime_options()
    output.configure_runtime(plaintext=True, fields="id")
    with pytest.raises(typer.Exit) as exc3:
        output.resolve_output_options("table")
    assert exc3.value.exit_code == 2


def test_render_json_fields_and_jq(capsys):
    output.reset_runtime_options()
    opts = output.OutputOptions(mode="json", fields="id,title")
    output.render_json([{"id": "1", "title": "A", "extra": "x"}], opts)
    captured = capsys.readouterr()
    assert json.loads(captured.out) == [{"id": "1", "title": "A"}]

    if shutil.which("jq") is None:
        pytest.skip("jq not installed")
    opts2 = output.OutputOptions(mode="json", jq=".[0].id")
    output.render_json([{"id": "1", "title": "A"}], opts2)
    captured2 = capsys.readouterr()
    assert captured2.out.strip() == '"1"'


def test_jq_invalid_expression_fails(capsys):
    if shutil.which("jq") is None:
        pytest.skip("jq not installed")
    output.reset_runtime_options()
    output.configure_runtime(jq_expr=".[")
    with pytest.raises(typer.Exit) as exc:
        output.render_json({"a": 1}, output.OutputOptions(mode="json", jq=".["))
    assert exc.value.exit_code == 2
    err = capsys.readouterr().err
    assert "jq" in err.lower()


def test_render_plaintext_dict_and_rows(capsys):
    output.reset_runtime_options()
    output.render_plaintext({"a": 1, "b": "x"})
    assert capsys.readouterr().out == "a\tb\n1\tx\n"
    output.render_plaintext([{"a": 1, "b": None}, {"a": True, "b": {"x": 1}}])
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "a\tb"
    assert lines[1] == "1\t"
    assert lines[2] == 'true\t{"x":1}'


def test_exit_code_mapping_and_structured_error(capsys):
    import httpx

    assert output.exit_code_for_exception(ValueError("x")) == 1
    assert output.exit_code_for_exception(RuntimeError("x")) == 1
    assert output.exit_code_for_exception(OSError("x")) == 3
    assert output.exit_code_for_exception(httpx.ConnectError("x")) == 3
    assert output.exit_code_for_exception(KeyError("x")) == 3

    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    with pytest.raises(typer.Exit) as exc:
        output.handle_unexpected_error(OSError("disk full"), context="Error")
    assert exc.value.exit_code == 3
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "SYSTEM_ERROR"
    assert "disk full" in payload["message"]
    assert payload["recoverable"] is False


def test_warn_and_progress_honor_quiet_and_verbose(capsys):
    output.reset_runtime_options()
    output.warn("warning message")
    assert "warning message" in capsys.readouterr().err
    output.configure_runtime(quiet=True)
    output.warn("hidden warning")
    output.progress("hidden progress")
    assert capsys.readouterr().err == ""
    output.reset_runtime_options()
    output.progress("not verbose")
    assert capsys.readouterr().err == ""
    output.configure_runtime(verbose=True)
    output.progress("verbose progress")
    assert "verbose progress" in capsys.readouterr().err
    output.reset_runtime_options()
    output.configure_runtime(debug=True)
    output.debug_log("some debug")
    assert "[debug] some debug" in capsys.readouterr().err
    output.configure_runtime(quiet=True)
    output.debug_log("quiet hidden debug")
    assert capsys.readouterr().err == ""
    output.configure_runtime(quiet=False, silent=True)
    output.debug_log("silent hidden debug")
    assert capsys.readouterr().err == ""


def test_version_and_help_gnu_compliance(runner):
    result = _run(runner, "--version")
    assert result.exit_code == 0
    assert "stlhunt 0." in result.output
    assert "Copyright" in result.output
    assert "License MIT" in result.output

    result_v = _run(runner, "-V")
    assert result_v.exit_code == 0
    assert "stlhunt 0." in result_v.output

    help_result = _run(runner, "--help")
    assert help_result.exit_code == 0
    assert "Report bugs to: https://github.com/roboalchemist/stlhunt/issues" in help_result.output
    assert "Home page: https://github.com/roboalchemist/stlhunt" in help_result.output
    for flag in (
        "--json",
        "-j",
        "--plaintext",
        "-p",
        "--fields",
        "--jq",
        "--no-color",
        "--verbose",
        "--quiet",
        "--silent",
        "--debug",
        "--output",
    ):
        assert flag in help_result.output


def test_docs_command_prints_readme(runner):
    result = _run(runner, "docs")
    assert result.exit_code == 0
    assert "# stlhunt" in result.output
    assert "Usage" in result.output or "Quick Start" in result.output


def test_completion_command_generates_real_scripts(runner):
    for shell in ("bash", "zsh", "fish"):
        result = _run(runner, "completion", shell)
        assert result.exit_code == 0, result.output
        assert result.output.strip()
        assert "stub" not in result.output.lower()
    bad = _run(runner, "completion", "powershell")
    assert bad.exit_code == 2


def test_skill_commands_work(runner, tmp_path: Path):
    printed = _run(runner, "skill", "print")
    assert printed.exit_code == 0
    assert "name: stlhunt" in printed.output
    dest = tmp_path / "skill-out"
    added = _run(runner, "skill", "add", "--dest", str(dest))
    assert added.exit_code == 0
    assert (dest / "SKILL.md").exists()
    assert (dest / "reference" / "commands.md").exists()


def test_sources_list_output_flags(runner):
    as_json = _run(runner, "sources", "list", "--json")
    assert as_json.exit_code == 0
    rows = json.loads(as_json.output)
    assert isinstance(rows, list) and rows
    assert {"source", "available", "auth", "proxy"} <= set(rows[0])

    as_plain = _run(runner, "sources", "list", "--plaintext")
    assert as_plain.exit_code == 0
    lines = as_plain.output.strip().splitlines()
    assert lines[0] == "source\tavailable\tauth\tproxy"

    fields = _run(runner, "sources", "list", "--json", "--fields", "source")
    assert fields.exit_code == 0
    assert set(json.loads(fields.output)[0]) == {"source"}

    if shutil.which("jq") is not None:
        jq_res = _run(runner, "sources", "list", "--json", "--jq", ".[0].source")
        assert jq_res.exit_code == 0
        assert json.loads(jq_res.output) in {r["source"] for r in rows}

    root_flag = _run(runner, "--json", "sources", "list")
    assert root_flag.exit_code == 0
    assert json.loads(root_flag.output)


def test_config_list_plaintext_and_json(runner):
    result = _run(runner, "config", "list", "--json")
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "mmf_api_key" in data
    plain = _run(runner, "config", "list", "--plaintext")
    assert plain.exit_code == 0
    assert "mmf_api_key\t" in plain.output
    get_json = _run(runner, "config", "get", "mmf_api_key", "--json")
    assert get_json.exit_code == 0
    assert json.loads(get_json.output)["key"] == "mmf_api_key"


def test_structured_errors_in_json_mode(sep_runner, capsys):
    result = _run(sep_runner, "get", "bogus:1", "--json")
    assert result.exit_code == 1
    payload = json.loads(result.stderr)
    assert payload["code"] == "INVALID_REF"
    assert "bogus:1" in payload["message"]

    result2 = _run(sep_runner, "sources", "info", "nope", "--json")
    assert result2.exit_code == 1
    assert json.loads(result2.stderr)["code"] == "UNKNOWN_SOURCE"

    result3 = _run(sep_runner, "sources", "list", "--json", "--plaintext")
    assert result3.exit_code == 2
    assert json.loads(result3.stderr)["code"] == "USAGE_ERROR"


def test_search_output_flags_and_structured_errors(sep_runner):
    sample = [
        SearchResult(
            id="1",
            source=SourceName.PRINTABLES,
            title="Gear",
            url="https://example.com/1",
            creator="alice",
            likes=5,
        ),
        SearchResult(
            id="2",
            source=SourceName.FREECAD,
            title="Bearing",
            url="https://example.com/2",
            creator="bob",
            likes=2,
        ),
    ]
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=sample)):
        js = _run(sep_runner, "search", "gear", "--json", "--no-collage")
        assert js.exit_code == 0
        assert len(json.loads(js.output)) == 2

        plain = _run(sep_runner, "search", "gear", "--plaintext", "--no-collage")
        assert plain.exit_code == 0
        assert plain.output.splitlines()[0] == "source\tid\ttitle\tcreator\tlikes\turl"

        fields = _run(sep_runner, "search", "gear", "--fields", "id,title", "--no-collage")
        assert fields.exit_code == 0
        assert json.loads(fields.output)[0] == {"id": "1", "title": "Gear"}

        if shutil.which("jq") is not None:
            jq_res = _run(sep_runner, "search", "gear", "--json", "--jq", ".[0].id", "--no-collage")
            assert jq_res.exit_code == 0
            assert jq_res.output.strip() == '"1"'

    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[])):
        empty = _run(sep_runner, "search", "none", "--json", "--no-collage")
        assert empty.exit_code == 0
        assert json.loads(empty.output) == []
        empty_plain = _run(sep_runner, "search", "none", "--plaintext", "--no-collage")
        assert empty_plain.exit_code == 0
        assert empty_plain.output == ""

    err = _run(sep_runner, "search", "x", "--source", "bogus", "--json", "--no-collage")
    assert err.exit_code == 1
    assert json.loads(err.stderr)["code"] == "UNKNOWN_SOURCE"


def test_search_verbose_and_debug_stderr(sep_runner):
    sample = [
        SearchResult(
            id="1",
            source=SourceName.PRINTABLES,
            title="Gear",
            url="https://example.com/1",
        )
    ]

    async def fake_search(query: str, source: str, limit: int | None):
        output.progress(f"Searching for {query}")
        return sample

    with patch("stlhunt.main._search_async", side_effect=fake_search):
        verbose = _run(sep_runner, "search", "gear", "--json", "--verbose", "--no-collage")
    assert verbose.exit_code == 0
    assert "Searching for gear" in verbose.stderr
    assert json.loads(verbose.stdout)

    result = _run(sep_runner, "bulk", "list", "--json", "--fields", "name", "--debug")
    assert result.exit_code == 0
    assert "[debug]" in result.stderr
    assert json.loads(result.stdout)


def test_download_dry_run_json_and_error_classification(sep_runner, tmp_path: Path):
    planned = [tmp_path / "mmf_1" / "part.stl"]
    with patch("stlhunt.main._download_async", new=AsyncMock(return_value=planned)):
        res = _run(sep_runner, "download", "mmf:1", "--dry-run", "--json")
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["dry_run"] is True
    assert payload["planned"] == [str(planned[0])]

    with patch("stlhunt.main._download_async", new=AsyncMock(side_effect=OSError("disk full"))):
        err = _run(sep_runner, "download", "mmf:1", "--json")
    assert err.exit_code == 3
    assert json.loads(err.stderr)["code"] == "SYSTEM_ERROR"


def test_get_json_and_system_error(sep_runner, tmp_path: Path):
    from stlhunt.models import ModelDetail

    detail = ModelDetail(
        id="1",
        source=SourceName.PRINTABLES,
        title="Widget",
        url="https://example.com/1",
        files=[],
        images=[],
    )
    with patch("stlhunt.main._get_async", new=AsyncMock(return_value=detail)):
        res = _run(sep_runner, "get", "printables:1", "--json", "--fields", "id,title")
    assert res.exit_code == 0
    assert json.loads(res.output) == {"id": "1", "title": "Widget"}

    with patch("stlhunt.main._get_async", new=AsyncMock(side_effect=OSError("network down"))):
        err = _run(sep_runner, "get", "printables:1", "--json")
    assert err.exit_code == 3
    assert json.loads(err.stderr)["code"] == "SYSTEM_ERROR"


def test_render_and_gallery_dry_run_json(runner, tmp_path: Path):
    stl = tmp_path / "part.stl"
    stl.write_text("solid x\nendsolid x\n")
    res = _run(runner, "render", str(stl), "--dry-run", "--json")
    assert res.exit_code == 0
    payload = json.loads(res.output)
    assert payload["dry_run"] is True
    assert payload["rendered"][0].endswith(".png")

    img = tmp_path / "image.png"
    img.write_bytes(b"fake")
    gres = _run(runner, "gallery", str(tmp_path), "--dry-run", "--json")
    assert gres.exit_code == 0
    gpayload = json.loads(gres.output)
    assert gpayload["dry_run"] is True
    assert gpayload["image_count"] >= 1


def test_json_timestamp_is_iso8601(runner):
    sample = [
        SearchResult(
            id="1",
            source=SourceName.PRINTABLES,
            title="Gear",
            url="https://example.com/1",
            created_at=datetime(2026, 1, 2, 3, 4, 5),
        )
    ]

    async def fake_search(query: str, source: str, limit: int | None):
        return sample

    with patch("stlhunt.main._search_async", side_effect=fake_search):
        res = _run(runner, "search", "gear", "--json", "--no-collage")
    assert res.exit_code == 0
    assert json.loads(res.output)[0]["created_at"].startswith("2026-01-02T03:04:05")


def test_output_options_and_runtime_helpers(tmp_path: Path):
    assert output.OutputOptions(mode="json").is_json is True
    assert output.OutputOptions(mode="json").is_plaintext is False
    assert output.OutputOptions(mode="plaintext").is_plaintext is True
    output.reset_runtime_options()
    assert output.get_runtime_options() is output._RUNTIME
    rt = output.configure_runtime(
        no_color=True,
        silent=True,
        output_path=tmp_path / "out.txt",
    )
    assert rt.no_color is True
    assert rt.silent is True
    assert rt.output_path == tmp_path / "out.txt"
    assert output.resolve_output_options("table").no_color is True
    output.reset_runtime_options()


def test_resolve_output_options_invalid_runtime_fmt():
    output.reset_runtime_options()
    output.configure_runtime(fmt="bogus")
    with pytest.raises(typer.Exit) as exc:
        output.resolve_output_options("table")
    assert exc.value.exit_code == 2
    output.reset_runtime_options()


def test_to_plain_dataclass_path_scalar_and_filter_edge_cases():
    @dataclasses.dataclass
    class Item:
        path: Path
        n: int

    plain = output._to_plain(Item(Path("/tmp/x"), 2))
    assert plain == {"path": "/tmp/x", "n": 2}
    assert output._to_plain({1}) == [1]
    assert output.filter_fields({"a": 1}, "") == {"a": 1}
    assert output.filter_fields([1, 2], "id") == [1, 2]


def test_emit_error_with_suggestion_json_mode(capsys):
    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    with pytest.raises(typer.Exit) as exc:
        output.fail("bad", code="BAD", suggestion="try --help")
    assert exc.value.exit_code == 1
    payload = json.loads(capsys.readouterr().err)
    assert payload["suggestion"] == "try --help"
    output.reset_runtime_options()


def test_jq_missing_binary_fails_structured(monkeypatch, capsys):
    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    monkeypatch.setattr(output.shutil, "which", lambda name: None)
    with pytest.raises(typer.Exit) as exc:
        output.render_json({"a": 1}, output.OutputOptions(mode="json", jq=".a"))
    assert exc.value.exit_code == 3
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "JQ_NOT_FOUND"
    output.reset_runtime_options()


def test_render_plaintext_empty_and_scalar_rows(capsys):
    output.reset_runtime_options()
    output.render_plaintext([])
    assert capsys.readouterr().out == ""
    output.render_plaintext([1, 2])
    assert capsys.readouterr().out == "1\n2\n"
    output.render_plaintext([[1, 2], [3, 4]])
    assert capsys.readouterr().out == "1\t2\n3\t4\n"


def test_handle_unexpected_httpx_error_message(capsys):
    import httpx

    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    with pytest.raises(typer.Exit) as exc:
        output.handle_unexpected_error(httpx.ConnectError("boom"), context="Fetch failed")
    assert exc.value.exit_code == 3
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "SYSTEM_ERROR"
    assert "network/system error" in payload["message"]
    output.reset_runtime_options()


def test_read_readme_fallbacks():
    import importlib.metadata

    with patch("pathlib.Path.is_file", side_effect=OSError("denied")):
        with patch.object(importlib.metadata, "metadata", return_value={"Description": "pkg desc"}):
            assert output.read_readme() == "pkg desc"

    with patch("pathlib.Path.is_file", return_value=False):
        with patch.object(importlib.metadata, "metadata", side_effect=RuntimeError("missing")):
            assert output.read_readme().startswith("stlhunt — CLI for searching")


def test_find_skill_dir_returns_none():
    with patch("pathlib.Path.is_file", return_value=False):
        assert output.find_skill_dir() is None


def test_stdout_is_tty():
    class _TTY:
        def isatty(self) -> bool:
            return True

    with patch.object(sys, "stdout", _TTY()):
        assert output.stdout_is_tty() is True
    with patch.object(sys, "stdout", object()):
        assert output.stdout_is_tty() is False


def test_redirect_stdout_to_file_and_close(tmp_path: Path, capsys):
    old = sys.stdout
    target = tmp_path / "sub" / "out.txt"
    try:
        returned = output.redirect_stdout_to_file(target)
        assert returned == target
        print("redirected line")
        sys.stdout.flush()
        output._close_output_handle()
    finally:
        sys.stdout = old
    assert target.read_text() == "redirected line\n"
    assert output._ACTIVE_OUTPUT_HANDLE is None

    class _BadHandle:
        def close(self) -> None:
            raise OSError("already closed")

    output._ACTIVE_OUTPUT_HANDLE = _BadHandle()
    output._close_output_handle()
    assert output._ACTIVE_OUTPUT_HANDLE is None

    output.reset_runtime_options()
    output.configure_runtime(json_output=True)
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    with pytest.raises(typer.Exit) as exc:
        output.redirect_stdout_to_file(blocker / "child.txt")
    assert exc.value.exit_code == 3
    payload = json.loads(capsys.readouterr().err)
    assert payload["code"] == "OUTPUT_ERROR"
    output.reset_runtime_options()


def test_version_json_and_plaintext(runner):
    js = _run(runner, "version", "--json")
    assert js.exit_code == 0
    payload = json.loads(js.output)
    assert payload["name"] == "stlhunt"
    assert payload["license"] == "MIT"
    plain = _run(runner, "version", "--plaintext")
    assert plain.exit_code == 0
    assert "name\tversion\tcopyright\tlicense" in plain.output
    assert "stlhunt\t" in plain.output


def test_config_get_set_plaintext_and_json(runner):
    plain_get = _run(runner, "config", "get", "default_format", "--plaintext")
    assert plain_get.exit_code == 0
    assert plain_get.output.splitlines()[0].startswith("key\tvalue")
    assert "default_format\ttable" in plain_get.output
    as_json = _run(runner, "config", "set", "default_format", "json", "--json")
    assert as_json.exit_code == 0
    assert json.loads(as_json.output)["saved"] is True
    as_plain = _run(runner, "config", "set", "default_format", "table", "--plaintext")
    assert as_plain.exit_code == 0
    assert "default_format\ttable" in as_plain.output


def test_sources_info_output_variants_and_unregistered(runner):
    class _FakeSource:
        async def is_available(self) -> bool:
            return True

    with patch("stlhunt.sources.get_source", return_value=_FakeSource()):
        as_json = _run(runner, "sources", "info", "printables", "--json")
        as_plain = _run(runner, "sources", "info", "printables", "--plaintext")
        as_table = _run(runner, "sources", "info", "printables")
    assert as_json.exit_code == 0
    assert json.loads(as_json.output)["available"] is True
    assert as_plain.exit_code == 0
    assert "printables\ttrue\tconfigured" in as_plain.output
    assert as_table.exit_code == 0
    assert "Source: printables" in as_table.output

    with patch("stlhunt.sources.get_source", return_value=None):
        missing_json = _run(runner, "sources", "info", "printables", "--json")
        missing_plain = _run(runner, "sources", "info", "printables", "--plaintext")
        missing_table = _run(runner, "sources", "info", "printables")
    assert missing_json.exit_code == 0
    assert json.loads(missing_json.output)["auth"] == "unregistered"
    assert missing_plain.exit_code == 0
    assert "unregistered" in missing_plain.output
    assert missing_table.exit_code == 0
    assert "not registered" in missing_table.output


def test_auth_status_plaintext_and_set_traceparts_cookie_failure(runner):
    plain = _run(runner, "auth", "status", "--plaintext")
    assert plain.exit_code == 0
    assert plain.output.splitlines()[0] == "source\tauth_method\tstatus\tset"
    with patch(
        "stlhunt.session_store.CookieStore.replace_cookie_header",
        side_effect=RuntimeError("busy"),
    ):
        res = _run(runner, "auth", "set", "traceparts", "a=b", "--json")
    assert res.exit_code == 0
    assert json.loads(res.output)["saved"] is True


def test_render_dry_run_output_modes_and_bad_angles(runner, tmp_path: Path):
    stl = tmp_path / "part.stl"
    stl.write_text("solid x\nendsolid x\n")
    plain = _run(runner, "render", str(stl), "--dry-run", "--angles", "3", "--plaintext")
    assert plain.exit_code == 0
    assert len(plain.output.strip().splitlines()) == 3
    table = _run(runner, "render", str(stl), "--dry-run")
    assert table.exit_code == 0
    assert "Would render:" in table.output
    bad = _run(runner, "render", str(stl), "--angles", "0")
    assert bad.exit_code == 2


def test_gallery_dry_run_modes_and_result_modes(runner, tmp_path: Path):
    (tmp_path / "image.png").write_bytes(b"fake")
    plain = _run(runner, "gallery", str(tmp_path), "--dry-run", "--plaintext")
    assert plain.exit_code == 0
    assert plain.output.strip()
    table = _run(runner, "gallery", str(tmp_path), "--dry-run", "--no-wall")
    assert table.exit_code == 0
    assert "Would write:" in table.output

    fake_html = tmp_path / "gallery.html"
    with (
        patch("stlhunt.gallery_gen.create_html_gallery", return_value=fake_html),
        patch("stlhunt.gallery_gen.create_image_wall"),
    ):
        js = _run(runner, "gallery", str(tmp_path), "--json")
        assert js.exit_code == 0
        assert json.loads(js.output)["image_count"] == 1
        pl = _run(runner, "gallery", str(tmp_path), "--plaintext")
        assert pl.exit_code == 0
        assert str(fake_html) in pl.output


def test_sources_proxy_test_all_modes(sep_runner):
    class _Cfg:
        def __init__(self, url: str | None) -> None:
            self._url = url

        def get_proxy_url(self, for_source: str | None = None) -> str | None:
            return self._url

    with patch("stlhunt.config.get_config", return_value=_Cfg(None)):
        res = _run(sep_runner, "sources", "proxy-test", "--json")
    assert res.exit_code == 1
    assert json.loads(res.stderr)["code"] == "NO_PROXY_CONFIGURED"

    class _FakeHTTPClient:
        def __init__(self, **kwargs: object) -> None:
            self.kwargs = kwargs

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args: object) -> bool:
            return False

        async def get(self, url: str) -> dict[str, str]:
            return {"ip": "203.0.113.7"}

    with (
        patch("stlhunt.config.get_config", return_value=_Cfg("http://127.0.0.1:8888")),
        patch("stlhunt.http_client.HTTPClient", _FakeHTTPClient),
    ):
        js = _run(sep_runner, "sources", "proxy-test", "--json")
        plain = _run(sep_runner, "sources", "proxy-test", "--plaintext")
        table = _run(sep_runner, "sources", "proxy-test")
    assert js.exit_code == 0
    assert json.loads(js.output)["ip"] == "203.0.113.7"
    assert plain.exit_code == 0
    assert "true\t203.0.113.7" in plain.output
    assert table.exit_code == 0
    assert "203.0.113.7" in table.output

    class _FailingHTTPClient(_FakeHTTPClient):
        async def get(self, url: str) -> dict[str, str]:
            raise OSError("proxy unreachable")

    with (
        patch("stlhunt.config.get_config", return_value=_Cfg("http://127.0.0.1:8888")),
        patch("stlhunt.http_client.HTTPClient", _FailingHTTPClient),
    ):
        failed = _run(sep_runner, "sources", "proxy-test", "--json")
    assert failed.exit_code == 3
    assert json.loads(failed.stderr)["code"] == "SYSTEM_ERROR"


def test_root_output_flag_writes_file(runner, tmp_path: Path):
    out = tmp_path / "nested" / "sources.json"
    old_stdout = sys.stdout
    try:
        result = _run(runner, "--output", str(out), "--json", "sources", "list")
        if output._ACTIVE_OUTPUT_HANDLE is not None:
            output._ACTIVE_OUTPUT_HANDLE.flush()
    finally:
        output._close_output_handle()
        sys.stdout = old_stdout
    assert result.exit_code == 0
    data = json.loads(out.read_text())
    assert len(data) == 29


def test_subcommand_output_flag_writes_file(runner, tmp_path: Path):
    for label, args in (
        ("sources", ["sources", "list"]),
        ("bulk", ["bulk", "list"]),
    ):
        out = tmp_path / f"{label}.json"
        old_stdout = sys.stdout
        try:
            result = _run(runner, *args, "--output", str(out), "--json")
            if output._ACTIVE_OUTPUT_HANDLE is not None:
                output._ACTIVE_OUTPUT_HANDLE.flush()
        finally:
            output._close_output_handle()
            sys.stdout = old_stdout
        assert result.exit_code == 0, result.output
        data = json.loads(out.read_text())
        assert isinstance(data, list) and data
