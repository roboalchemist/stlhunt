"""Unit tests for stlhunt.sources.prusa."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.prusa import PrusaSource

TREE_URL = "https://api.github.com/repos/prusa3d/Original-Prusa-i3/git/trees/MK3S?recursive=1"


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _add_tree(httpx_mock, tree: list[dict], url: str = TREE_URL) -> None:
    httpx_mock.add_response(
        url=url,
        method="GET",
        status_code=200,
        content=_json_bytes({"tree": tree}),
        headers={"Content-Type": "application/json"},
    )


TREE = [
    {
        "path": "MK3S/Extruder/Extruder_Body.stl",
        "type": "blob",
        "size": 12345,
    },
    {
        "path": "MK3S/Extruder/Extruder_Body.step",
        "type": "blob",
        "size": 54321,
    },
    {
        "path": "MK3S/Extruder/Extruder_Body.scad",
        "type": "blob",
        "size": 4321,
    },
    {
        "path": "MK3S/Extruder/Extruder_Notes.md",
        "type": "blob",
        "size": 1200,
    },
    {
        "path": "MK3S/Extruder/Extruder_Preview.jpg",
        "type": "blob",
        "size": 99999,
    },
    {
        "path": "MK3S/Frame/frame_plate.dxf",
        "type": "blob",
        "size": 8000,
    },
    {
        "path": "MK3S/Frame/frame_plate.3mf",
        "type": "blob",
        "size": 9000,
    },
    {
        "path": "MK3S/Cover/Cover Model.STL",
        "type": "blob",
        "size": 500,
    },
    {
        "path": "MK3S/Extruder/empty.stl",
        "type": "blob",
        "size": 0,
    },
    {
        "path": "MK3S/Extruder",
        "type": "tree",
    },
]


@pytest.fixture(autouse=True)
def _clear_cache():
    PrusaSource.clear_cache()
    yield
    PrusaSource.clear_cache()


def test_metadata():
    source = PrusaSource()
    assert source.name == SourceName.PRUSA
    assert source.repo == "prusa3d/Original-Prusa-i3"
    assert source.branch == "MK3S"
    assert source.creator == "Prusa Research"
    assert source.license == "GPL-2.0"
    assert source.tree_url == TREE_URL
    assert source.raw_base == ("https://raw.githubusercontent.com/prusa3d/Original-Prusa-i3/MK3S/")
    assert source.repo_page_url == "https://github.com/prusa3d/Original-Prusa-i3"
    assert source.model_exts == frozenset(
        {".stl", ".step", ".stp", ".scad", ".dxf", ".3mf", ".obj", ".ply"}
    )
    assert source.all_exts == frozenset(
        {".stl", ".step", ".stp", ".scad", ".dxf", ".3mf", ".obj", ".ply"}
    )


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await PrusaSource().is_available() is True


@pytest.mark.asyncio
async def test_search_extruder_matches_model_exts_only(httpx_mock):
    _add_tree(httpx_mock, TREE)
    results = await PrusaSource().search("extruder", limit=10)

    titles = [r.title for r in results]
    assert "Extruder Body" in titles
    # .md and .jpg entries are ignored
    assert all("Notes" not in t for t in titles)
    assert all("Preview" not in t for t in titles)
    # .stl, .step, .scad and the zero-size .stl are all surfaced by search
    assert len(results) == 4
    assert all(r.source == SourceName.PRUSA for r in results)
    assert all(r.creator == "Prusa Research" for r in results)
    assert all(r.license == "GPL-2.0" for r in results)


@pytest.mark.asyncio
async def test_search_case_insensitive(httpx_mock):
    _add_tree(httpx_mock, TREE)
    results = await PrusaSource().search("EXTRUDER_BODY.STL", limit=10)
    assert len(results) == 1
    assert results[0].title == "Extruder Body"


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    tree = [
        {"path": f"MK3S/Extruder/part_{i}.stl", "type": "blob", "size": 10 + i} for i in range(5)
    ]
    _add_tree(httpx_mock, tree)
    results = await PrusaSource().search("extruder", limit=3)
    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_returns_empty_when_no_match(httpx_mock):
    _add_tree(httpx_mock, TREE)
    assert await PrusaSource().search("nonexistent", limit=10) == []


@pytest.mark.asyncio
async def test_search_ignores_non_model_files(httpx_mock):
    _add_tree(httpx_mock, TREE)
    # Only .md and .jpg files contain these terms; neither is a model ext.
    assert await PrusaSource().search("Extruder_Notes", limit=10) == []
    assert await PrusaSource().search("Extruder_Preview", limit=10) == []


@pytest.mark.asyncio
async def test_get_returns_related_files_and_raw_url(httpx_mock):
    _add_tree(httpx_mock, TREE)
    path = "MK3S/Extruder/Extruder_Body.stl"
    model = await PrusaSource().get(urllib.parse.quote(path, safe=""))

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.PRUSA
    assert model.title == "Extruder Body"
    assert model.creator == "Prusa Research"
    assert model.license == "GPL-2.0"
    assert model.description == "Open repository model — MK3S/Extruder"
    assert model.images == []

    names = [f.name for f in model.files]
    assert "Extruder_Body.stl" in names
    assert "Extruder_Body.step" in names
    assert "Extruder_Body.scad" in names
    # .md and .jpg are filtered by all_exts
    assert "Extruder_Notes.md" not in names
    assert "Extruder_Preview.jpg" not in names
    # zero-size blobs filtered out
    assert "empty.stl" not in names
    # other directories excluded
    assert "frame_plate.dxf" not in names
    assert "Cover Model.STL" not in names

    by_name = {f.name: f for f in model.files}
    stl = by_name["Extruder_Body.stl"]
    assert stl.format == FileFormat.STL
    assert stl.url == (
        "https://raw.githubusercontent.com/prusa3d/Original-Prusa-i3/MK3S/"
        "MK3S/Extruder/Extruder_Body.stl"
    )
    assert "/MK3S/" in stl.url


@pytest.mark.asyncio
async def test_get_encodes_spaces_in_raw_url(httpx_mock):
    _add_tree(httpx_mock, TREE)
    path = "MK3S/Cover/Cover Model.STL"
    model = await PrusaSource().get(urllib.parse.quote(path, safe=""))
    assert len(model.files) == 1
    assert " " not in model.files[0].url
    assert model.files[0].url.endswith("MK3S/Cover/Cover%20Model.STL")
    assert model.files[0].format == FileFormat.STL


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_tree(httpx_mock, TREE)
    with pytest.raises(ValueError, match="prusa model not found:"):
        await PrusaSource().get(urllib.parse.quote("MK3S/NoSuch/x.stl", safe=""))
