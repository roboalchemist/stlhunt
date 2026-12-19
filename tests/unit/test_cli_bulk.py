"""Unit tests for the ``stlhunt bulk`` CLI subcommand module."""

from __future__ import annotations

import json
import sys
import types
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest

from stlhunt.cli.bulk import app
from tests.helpers import cli_runner, combined_output

runner = cli_runner()


# ---------------------------------------------------------------------------
# Fakes / helpers
# ---------------------------------------------------------------------------


@dataclass
class FakeBulkSource:
    name: str
    title: str
    category: str = "catalog"
    kind: str = "mechanical"
    url: str = "https://example.com"
    license: str = "CC0"
    formats: tuple[str, ...] = ("step", "stl")
    notes: str = "A test source"
    repos: tuple[tuple[str, str], ...] = ()


def _make_sources() -> list[FakeBulkSource]:
    return [
        FakeBulkSource(
            name="chamfer",
            title="Chamfer CAD Models",
            category="mechanical",
            kind="cad-library",
            url="https://example.com/chamfer",
            license="CC0-1.0",
            formats=("step", "stl"),
            notes="Great hardware parts",
            repos=(("https://github.com/example/chamfer", "main"),),
        ),
        FakeBulkSource(
            name="rockets",
            title="Open Rocket Parts",
            category="aerospace",
            kind="model-repo",
            url="https://example.com/rockets",
            license="MIT",
            formats=("stl",),
            notes="",
            repos=(),
        ),
    ]


def _install_fake_bulk(
    monkeypatch: pytest.MonkeyPatch,
    sources: list[FakeBulkSource] | None = None,
    fetch_side_effect: Any = None,
    plan_side_effect: Any = None,
) -> types.ModuleType:
    """Install a fake ``stlhunt.bulk`` module in sys.modules."""
    mod = types.ModuleType("stlhunt.bulk")
    catalog = _make_sources() if sources is None else sources
    mod.catalog = catalog  # type: ignore[attr-defined]

    def list_sources(category: str | None = None) -> list[FakeBulkSource]:
        if category is None:
            return list(catalog)
        return [s for s in catalog if s.category == category]

    def get_source(name: str) -> FakeBulkSource:
        for s in catalog:
            if s.name == name:
                return s
        raise ValueError(f"Unknown bulk source: {name}")

    def plan_fetch(src: FakeBulkSource) -> list[str]:
        if plan_side_effect is not None:
            return plan_side_effect(src)
        return [f"{src.name}/model-1.step", f"{src.name}/model-2.stl"]

    mod.list_sources = MagicMock(side_effect=list_sources)  # type: ignore[attr-defined]
    mod.get_source = MagicMock(side_effect=get_source)  # type: ignore[attr-defined]
    mod.plan_fetch = MagicMock(side_effect=plan_fetch)  # type: ignore[attr-defined]
    mod.fetch_source = AsyncMock(  # type: ignore[attr-defined]
        side_effect=fetch_side_effect if fetch_side_effect is not None else _default_fetch(catalog)
    )
    monkeypatch.setitem(sys.modules, "stlhunt.bulk", mod)
    return mod


def _default_fetch(catalog: list[FakeBulkSource]):
    by_name = {s.name: s for s in catalog}

    async def _fetch(
        name: str,
        dest: Path,
        *,
        force: bool = False,
        include: tuple[str, ...] | None = None,
    ) -> list[Path]:
        assert name in by_name
        return [dest / name / "model.stl"]

    return _fetch


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


def test_list_table(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["list"])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "chamfer" in out
    assert "rockets" in out
    assert "Chamfer CAD Models" in out
    assert "CC0-1.0" in out
    assert "https://example.com/chamfer" in out
    assert "aerospace" in out


def test_list_json(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["list", "--format", "json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert isinstance(data, list)
    assert len(data) == 2
    assert data[0]["name"] == "chamfer"
    assert data[0]["category"] == "mechanical"
    assert data[0]["formats"] == ["step", "stl"]
    assert data[0]["repos"] == [["https://github.com/example/chamfer", "main"]]
    assert data[1]["name"] == "rockets"


def test_list_json_with_real_catalog() -> None:
    result = runner.invoke(app, ["list", "--format", "json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert isinstance(data, list)
    assert len(data) == 84
    by_name = {entry["name"]: entry for entry in data}
    assert by_name["benchcad"]["category"] == "research"
    assert by_name["benchcad"]["kind"] == "git_clone"
    assert by_name["benchcad"]["license"] == "CC BY 4.0"
    assert by_name["cadquarry"]["kind"] == "external"
    assert by_name["shapenet"]["url"] == ("https://huggingface.co/datasets/ShapeNet/ShapeNetCore")
    assert by_name["bolts"]["category"] == "mechanical"
    assert by_name["adafruit-cad-parts"]["category"] == "ecad"
    assert "openbuilds-step-parts" not in by_name
    mechanical = [entry for entry in data if entry["category"] == "mechanical"]
    assert len(mechanical) == 19
    ecad = [entry for entry in data if entry["category"] == "ecad"]
    assert len(ecad) == 8
    research = [entry for entry in data if entry["category"] == "research"]
    assert len(research) == 36


def test_list_category_filter(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["list", "-c", "aerospace", "-f", "json"])
    assert result.exit_code == 0, result.output
    mod.list_sources.assert_called_once_with("aerospace")
    data = json.loads(result.output)
    assert [d["name"] for d in data] == ["rockets"]


def test_list_category_no_matches(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["list", "--category", "does-not-exist"])
    assert result.exit_code == 0
    assert "No sources found" in result.output


def test_list_invalid_format(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["list", "--format", "xml"])
    assert result.exit_code == 2
    assert "Invalid format" in combined_output(result)


# ---------------------------------------------------------------------------
# fetch — dry run
# ---------------------------------------------------------------------------


def test_fetch_dry_run_single(monkeypatch: pytest.MonkeyPatch) -> None:
    mod = _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["fetch", "chamfer", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert "chamfer/model-1.step" in result.output
    assert "chamfer/model-2.stl" in result.output
    mod.fetch_source.assert_not_called()
    assert mod.plan_fetch.call_count == 1


def test_fetch_dry_run_json(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["fetch", "all", "--dry-run", "--format", "json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["dry_run"] is True
    assert data["sources"]["chamfer"] == [
        "chamfer/model-1.step",
        "chamfer/model-2.stl",
    ]
    assert data["sources"]["rockets"] == [
        "rockets/model-1.step",
        "rockets/model-2.stl",
    ]


def test_fetch_dry_run_plan_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def plan_side_effect(src: FakeBulkSource) -> list[str]:
        if src.name == "rockets":
            raise RuntimeError("network down")
        return [f"{src.name}/a.step"]

    _install_fake_bulk(monkeypatch, plan_side_effect=plan_side_effect)
    result = runner.invoke(app, ["fetch", "all", "--dry-run", "--format", "json"])
    assert result.exit_code == 1
    assert "Warning: rockets failed: network down" in combined_output(result)
    data = json.loads(result.stdout)
    assert data["sources"]["chamfer"] == ["chamfer/a.step"]
    assert data["errors"] == [{"source": "rockets", "error": "network down"}]


# ---------------------------------------------------------------------------
# fetch — real fetch
# ---------------------------------------------------------------------------


def test_fetch_single_success(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    mod = _install_fake_bulk(monkeypatch)
    dest = tmp_path / "out"
    result = runner.invoke(app, ["fetch", "chamfer", "--dest", str(dest)])
    assert result.exit_code == 0, result.output
    assert "chamfer: 1 file(s)" in result.output
    assert str(dest / "chamfer" / "model.stl") in result.output
    mod.fetch_source.assert_awaited_once_with(
        "chamfer",
        dest,
        force=False,
        include=None,
    )


def test_fetch_single_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _install_fake_bulk(monkeypatch)
    dest = tmp_path / "out"
    result = runner.invoke(
        app,
        ["fetch", "chamfer", "--dest", str(dest), "--format", "json"],
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["fetched"] == [
        {
            "source": "chamfer",
            "paths": [str(dest / "chamfer" / "model.stl")],
        }
    ]


def test_fetch_default_dest_expanded(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # conftest points HOME at tmp_path
    mod = _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["fetch", "chamfer"])
    assert result.exit_code == 0, result.output
    expected = tmp_path / "Downloads" / "stlhunt" / "bulk"
    mod.fetch_source.assert_awaited_once_with(
        "chamfer",
        expected,
        force=False,
        include=None,
    )


def test_fetch_force_and_include_passed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    mod = _install_fake_bulk(monkeypatch)
    dest = tmp_path / "out"
    result = runner.invoke(
        app,
        [
            "fetch",
            "chamfer",
            "-d",
            str(dest),
            "--force",
            "--include",
            "*.step",
            "--include",
            "*.stp",
        ],
    )
    assert result.exit_code == 0, result.output
    mod.fetch_source.assert_awaited_once_with(
        "chamfer",
        dest,
        force=True,
        include=("*.step", "*.stp"),
    )


def test_fetch_single_failure_exit_1(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def failing_fetch(
        name: str,
        dest: Path,
        *,
        force: bool = False,
        include: tuple[str, ...] | None = None,
    ) -> list[Path]:
        raise RuntimeError("boom")

    _install_fake_bulk(monkeypatch, fetch_side_effect=failing_fetch)
    result = runner.invoke(
        app,
        ["fetch", "chamfer", "--dest", str(tmp_path / "out"), "--format", "json"],
    )
    assert result.exit_code == 1
    assert "Warning: chamfer failed: boom" in combined_output(result)
    data = json.loads(result.stdout)
    assert data["fetched"] == [{"source": "chamfer", "paths": [], "error": "boom"}]


def test_fetch_all_mixed_success_and_error(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def mixed_fetch(
        name: str,
        dest: Path,
        *,
        force: bool = False,
        include: tuple[str, ...] | None = None,
    ) -> list[Path]:
        if name == "rockets":
            raise RuntimeError("rocket exploded")
        return [dest / name / "ok.stl"]

    _install_fake_bulk(monkeypatch, fetch_side_effect=mixed_fetch)
    dest = tmp_path / "out"
    result = runner.invoke(
        app,
        ["fetch", "all", "--dest", str(dest), "--format", "json"],
    )
    assert result.exit_code == 1
    assert "Warning: rockets failed: rocket exploded" in combined_output(result)
    data = json.loads(result.stdout)
    fetched = {entry["source"]: entry for entry in data["fetched"]}
    assert fetched["chamfer"] == {
        "source": "chamfer",
        "paths": [str(dest / "chamfer" / "ok.stl")],
    }
    assert fetched["rockets"] == {
        "source": "rockets",
        "paths": [],
        "error": "rocket exploded",
    }


def test_fetch_all_continues_after_error_table(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    calls: list[str] = []

    async def mixed_fetch(
        name: str,
        dest: Path,
        *,
        force: bool = False,
        include: tuple[str, ...] | None = None,
    ) -> list[Path]:
        calls.append(name)
        if name == "chamfer":
            raise RuntimeError("bad source")
        return [dest / name / "ok.stl"]

    _install_fake_bulk(monkeypatch, fetch_side_effect=mixed_fetch)
    result = runner.invoke(
        app,
        ["fetch", "all", "--dest", str(tmp_path / "out")],
    )
    assert result.exit_code == 1
    # Both sources attempted despite chamfer failing first
    assert calls == ["chamfer", "rockets"]
    assert "chamfer: FAILED" in result.output
    assert "rockets: 1 file(s)" in result.output


def test_fetch_all_failure_exit_1(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    async def failing_fetch(
        name: str,
        dest: Path,
        *,
        force: bool = False,
        include: tuple[str, ...] | None = None,
    ) -> list[Path]:
        raise RuntimeError(f"{name} failed")

    mod = _install_fake_bulk(monkeypatch, fetch_side_effect=failing_fetch)
    result = runner.invoke(
        app,
        ["fetch", "all", "--dest", str(tmp_path / "out")],
    )
    assert result.exit_code == 1
    assert mod.fetch_source.await_count == 2


def test_fetch_unknown_source_exit_1(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    mod = _install_fake_bulk(monkeypatch)
    result = runner.invoke(
        app,
        ["fetch", "nope", "--dest", str(tmp_path / "out")],
    )
    assert result.exit_code == 1
    assert "Unknown source: nope" in combined_output(result)
    mod.fetch_source.assert_not_called()


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


def test_info_table(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["info", "chamfer"])
    assert result.exit_code == 0, result.output
    out = result.output
    assert "chamfer" in out
    assert "Chamfer CAD Models" in out
    assert "mechanical" in out
    assert "cad-library" in out
    assert "https://example.com/chamfer" in out
    assert "CC0-1.0" in out
    assert "step, stl" in out
    assert "Great hardware parts" in out
    assert "https://github.com/example/chamfer (main)" in out


def test_info_json(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["info", "rockets", "--format", "json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.output)
    assert data["name"] == "rockets"
    assert data["title"] == "Open Rocket Parts"
    assert data["category"] == "aerospace"
    assert data["kind"] == "model-repo"
    assert data["url"] == "https://example.com/rockets"
    assert data["license"] == "MIT"
    assert data["formats"] == ["stl"]
    assert data["notes"] == ""
    assert data["repos"] == []


def test_info_unknown_source_exit_1(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["info", "nope"])
    assert result.exit_code == 1
    assert "Unknown source: nope" in combined_output(result)


def test_info_invalid_format(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_bulk(monkeypatch)
    result = runner.invoke(app, ["info", "chamfer", "--format", "yaml"])
    assert result.exit_code == 2
    assert "Invalid format" in combined_output(result)
