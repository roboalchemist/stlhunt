"""Integration tests for open bulk sources, adapters, and CLI wiring."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import typer
from typer.testing import CliRunner

from stlhunt.main import _parse_ref, _search_async, app
from stlhunt.models import SearchResult, SourceName
from stlhunt.sources import OPEN_LIBRARY_SOURCES, SOURCES, get_source

runner = CliRunner()


class TestOpenSourceRegistry:
    def test_new_sources_registered(self) -> None:
        expected = {
            SourceName.FREECAD,
            SourceName.SPARKFUN,
            SourceName.PRUSA,
            SourceName.MUJOCO,
            SourceName.VORON,
            SourceName.KICAD,
            SourceName.GAZEBO,
        }
        assert expected <= set(SOURCES)
        assert expected == set(OPEN_LIBRARY_SOURCES)
        for sn in expected:
            assert get_source(sn) is not None

    def test_sources_list_marks_open_sources_no_auth(self) -> None:
        result = runner.invoke(app, ["sources", "list", "--format", "json"])
        assert result.exit_code == 0
        rows = {r["source"]: r for r in json.loads(result.output)}
        for sn in OPEN_LIBRARY_SOURCES:
            assert rows[sn.value]["available"] is True
            assert rows[sn.value]["auth"] == "none"

    def test_sources_info_new_source(self) -> None:
        result = runner.invoke(app, ["sources", "info", "freecad"])
        assert result.exit_code == 0
        assert "freecad" in result.output.lower()
        assert "Available: yes" in result.output


class TestOpenSourceUrlParsing:
    @pytest.mark.parametrize(
        ("url", "expected_source", "expected_id"),
        [
            (
                "https://github.com/FreeCAD/FreeCAD-library/blob/master/Parts/bearing.step",
                SourceName.FREECAD,
                "Parts%2Fbearing.step",
            ),
            (
                "https://github.com/sparkfun/3D_Models/blob/master/Boards/board.step",
                SourceName.SPARKFUN,
                "Boards%2Fboard.step",
            ),
            (
                "https://github.com/prusa3d/Original-Prusa-i3/blob/MK3S/parts/fan.stl",
                SourceName.PRUSA,
                "parts%2Ffan.stl",
            ),
            (
                "https://github.com/google-deepmind/mujoco_menagerie/blob/main/panda/panda.xml",
                SourceName.MUJOCO,
                "panda%2Fpanda.xml",
            ),
            (
                "https://github.com/VoronDesign/Voron-2/blob/Voron2.4/Files/STLs/a.stl",
                SourceName.VORON,
                "Voron-2:Files%2FSTLs%2Fa.stl",
            ),
            (
                "https://gitlab.com/kicad/libraries/kicad-packages3D/-/blob/master/Packages/foo.step",
                SourceName.KICAD,
                "Packages%2Ffoo.step",
            ),
            (
                "https://app.gazebosim.org/EdvardsZ/fuel/models/cube",
                SourceName.GAZEBO,
                "EdvardsZ/cube",
            ),
        ],
    )
    def test_parse_known_open_urls(
        self, url: str, expected_source: SourceName, expected_id: str
    ) -> None:
        source, model_id = _parse_ref(url)
        assert source == expected_source
        assert model_id == expected_id

    def test_parse_voron_source_id_with_colon(self) -> None:
        source, model_id = _parse_ref("voron:Voron-2:Files%2FSTLs%2Fa.stl")
        assert source == SourceName.VORON
        assert model_id == "Voron-2:Files%2FSTLs%2Fa.stl"

    def test_parse_unrecognized_github_url_falls_through_to_error(self) -> None:
        with pytest.raises(typer.Exit):
            _parse_ref("https://github.com/someone/unknown/blob/main/a.stl")


class TestSearchOpenAlias:
    @pytest.mark.asyncio
    async def test_search_open_only_queries_open_library_sources(self) -> None:
        fake = MagicMock()
        fake.is_available = AsyncMock(return_value=True)
        fake.search = AsyncMock(return_value=[])
        seen: list[SourceName] = []

        def _fake_get(name: SourceName):
            seen.append(name)
            return fake

        with patch("stlhunt.sources.get_source", side_effect=_fake_get):
            await _search_async("bearing", "open", 3)

        assert set(seen) == set(OPEN_LIBRARY_SOURCES)

    @pytest.mark.asyncio
    async def test_search_all_excludes_open_libraries(self) -> None:
        fake = MagicMock()
        fake.is_available = AsyncMock(return_value=True)
        fake.search = AsyncMock(return_value=[])
        seen: list[SourceName] = []

        def _fake_get(name: SourceName):
            seen.append(name)
            return fake

        with patch("stlhunt.sources.get_source", side_effect=_fake_get):
            await _search_async("bracket", "all", 2)

        assert seen
        assert not (set(seen) & set(OPEN_LIBRARY_SOURCES))

    @pytest.mark.asyncio
    async def test_search_specific_open_source(self) -> None:
        result = SearchResult(
            id="Parts%2Fbearing.step",
            source=SourceName.FREECAD,
            title="bearing",
            url="https://github.com/FreeCAD/FreeCAD-library/blob/master/Parts/bearing.step",
        )
        with patch(
            "stlhunt.sources.freecad.FreeCADLibrarySource.search",
            new=AsyncMock(return_value=[result]),
        ):
            results = await _search_async("bearing", "freecad", 1)
        assert results == [result]


class TestBulkCliIntegration:
    def test_bulk_list_json_contains_all_open_sources(self) -> None:
        result = runner.invoke(app, ["bulk", "list", "--format", "json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        names = {row["name"] for row in data}
        assert len(data) >= 35
        assert {
            "freecad-library",
            "bolts",
            "vorondesign",
            "prusa-i3",
            "kicad-official",
            "adafruit-cad-parts",
            "ur-descriptions",
            "smithsonian-3d",
            "nasa-3d-resources",
        } <= names
        freecad = next(row for row in data if row["name"] == "freecad-library")
        assert freecad["formats"] == [".FCStd, .STEP, .STL"]

    def test_bulk_list_category_filter(self) -> None:
        result = runner.invoke(app, ["bulk", "list", "--category", "ecad", "--format", "json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data
        assert all(row["category"] == "ecad" for row in data)

    def test_bulk_info_real_source(self) -> None:
        result = runner.invoke(app, ["bulk", "info", "freecad-library", "--format", "json"])
        assert result.exit_code == 0
        data = json.loads(result.output)
        assert data["name"] == "freecad-library"
        assert data["kind"] == "github_zip"
        assert data["repos"] == [["FreeCAD/FreeCAD-library", "master"]]

    def test_bulk_fetch_dry_run_plans_url(self) -> None:
        result = runner.invoke(app, ["bulk", "fetch", "freecad-library", "--dry-run"])
        assert result.exit_code == 0
        assert "codeload.github.com/FreeCAD/FreeCAD-library/zip/refs/heads/master" in result.output

    def test_bulk_fetch_unknown_source_exits_1(self) -> None:
        result = runner.invoke(app, ["bulk", "fetch", "nope"])
        assert result.exit_code == 1
        assert "Unknown source" in result.output

    def test_bulk_help_wired(self) -> None:
        result = runner.invoke(app, ["bulk", "--help"])
        assert result.exit_code == 0
        assert "list" in result.output
        assert "fetch" in result.output
        assert "info" in result.output
