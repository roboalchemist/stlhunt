"""Unit tests for stlhunt.sources.freecad."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.freecad import FreeCADLibrarySource

TREE_URL = "https://api.github.com/repos/FreeCAD/FreeCAD-library/git/trees/master?recursive=1"

TREE = [
    {
        "path": "Fasteners/Bearings/Bearing 608.FCStd",
        "type": "blob",
        "size": 50000,
    },
    {
        "path": "Fasteners/Bearings/Bearing 608.step",
        "type": "blob",
        "size": 30000,
    },
    {
        "path": "Fasteners/Bearings/Bearing 608.stl",
        "type": "blob",
        "size": 20000,
    },
    {
        "path": "Fasteners/Bearings/Bearing 608.igs",
        "type": "blob",
        "size": 15000,
    },
    {
        "path": "Fasteners/Bearings/README.txt",
        "type": "blob",
        "size": 500,
    },
    {
        "path": "Fasteners/Bearings/empty.stl",
        "type": "blob",
        "size": 0,
    },
    {
        "path": "Parts/Flange Bolt/Flange Bolt.STEP",
        "type": "blob",
        "size": 4000,
    },
    {
        "path": "Parts/Flange Bolt/Flange Bolt.FCStd",
        "type": "blob",
        "size": 8000,
    },
    {
        "path": "Parts/Stand/Stand.obj",
        "type": "blob",
        "size": 9000,
    },
    {
        "path": "Parts/Stand/Stand.3mf",
        "type": "blob",
        "size": 9500,
    },
    {
        "path": "Parts/Stand/Stand.ply",
        "type": "blob",
        "size": 9600,
    },
    {
        "path": "Fasteners/Bearings",
        "type": "tree",
    },
]


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _add_tree(httpx_mock, tree: list[dict] | None = None) -> None:
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes({"tree": TREE if tree is None else tree}),
        headers={"Content-Type": "application/json"},
    )


@pytest.fixture(autouse=True)
def _clear_cache():
    FreeCADLibrarySource.clear_cache()
    yield
    FreeCADLibrarySource.clear_cache()


def test_source_metadata():
    source = FreeCADLibrarySource()
    assert source.name == SourceName.FREECAD
    assert source.repo == "FreeCAD/FreeCAD-library"
    assert source.branch == "master"
    assert source.creator == "FreeCAD community"
    assert source.license == "CC-BY-3.0 assets; LGPL-2.1+ code"
    assert source.tree_url == TREE_URL
    assert source.raw_base == ("https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/master/")
    assert source.repo_page_url == "https://github.com/FreeCAD/FreeCAD-library"


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await FreeCADLibrarySource().is_available() is True


@pytest.mark.asyncio
async def test_search_filters_models_and_non_models(httpx_mock):
    _add_tree(httpx_mock)
    results = await FreeCADLibrarySource().search("bearing", limit=10)

    # Bearing model formats are returned (empty.stl matches too; search does not
    # filter by size); .igs and README.txt are ignored as non-model files.
    assert len(results) == 4
    assert all(r.source == SourceName.FREECAD for r in results)
    titles = [r.title for r in results]
    assert titles.count("Bearing 608") == 3
    assert all(not r.id.endswith("igs") for r in results)
    assert all("README" not in (r.title or "") for r in results)


@pytest.mark.asyncio
async def test_search_case_insensitive(httpx_mock):
    _add_tree(httpx_mock)
    source = FreeCADLibrarySource()
    lower = await source.search("flange bolt", limit=10)
    assert len(lower) == 2
    assert {r.title for r in lower} == {"Flange Bolt"}

    # Tree is cached, so no additional mock response is needed.
    upper = await source.search("FLANGE BOLT", limit=10)
    assert len(upper) == 2


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    _add_tree(httpx_mock)
    results = await FreeCADLibrarySource().search("bearing", limit=2)
    assert len(results) == 2


@pytest.mark.asyncio
async def test_search_non_model_files_ignored(httpx_mock):
    _add_tree(httpx_mock)
    source = FreeCADLibrarySource()
    assert await source.search("readme", limit=10) == []
    assert await source.search("608.igs", limit=10) == []


@pytest.mark.asyncio
async def test_get_returns_related_files_and_raw_url(httpx_mock):
    _add_tree(httpx_mock)
    path = "Fasteners/Bearings/Bearing 608.FCStd"
    model = await FreeCADLibrarySource().get(urllib.parse.quote(path, safe=""))

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.FREECAD
    assert model.title == "Bearing 608"
    assert model.images == []
    assert model.description == "Open repository model — Fasteners/Bearings"

    names = [f.name for f in model.files]
    assert "Bearing 608.FCStd" in names
    assert "Bearing 608.step" in names
    assert "Bearing 608.stl" in names
    # .igs is allowed by all_exts
    assert "Bearing 608.igs" in names
    # non-allowed extension and zero-size blobs excluded
    assert "README.txt" not in names
    assert "empty.stl" not in names
    # other directories excluded
    assert "Flange Bolt.STEP" not in names

    fcstd = next(f for f in model.files if f.name == "Bearing 608.FCStd")
    assert fcstd.url == (
        "https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/master/"
        "Fasteners/Bearings/Bearing%20608.FCStd"
    )
    assert " " not in fcstd.url


@pytest.mark.asyncio
async def test_get_raw_url_encodes_spaces(httpx_mock):
    _add_tree(httpx_mock)
    path = "Parts/Flange Bolt/Flange Bolt.STEP"
    model = await FreeCADLibrarySource().get(urllib.parse.quote(path, safe=""))

    urls = [f.url for f in model.files]
    assert all(" " not in u for u in urls)
    assert (
        "https://raw.githubusercontent.com/FreeCAD/FreeCAD-library/master/"
        "Parts/Flange%20Bolt/Flange%20Bolt.STEP" in urls
    )


@pytest.mark.asyncio
async def test_get_format_mapping(httpx_mock):
    _add_tree(httpx_mock)
    source = FreeCADLibrarySource()
    model = await source.get(urllib.parse.quote("Parts/Flange Bolt/Flange Bolt.STEP", safe=""))
    by_name = {f.name: f for f in model.files}
    assert by_name["Flange Bolt.STEP"].format == FileFormat.STEP
    assert by_name["Flange Bolt.FCStd"].format == FileFormat.OTHER


@pytest.mark.asyncio
async def test_get_missing_path_raises_value_error(httpx_mock):
    _add_tree(httpx_mock)
    source = FreeCADLibrarySource()
    with pytest.raises(ValueError, match="freecad model not found:"):
        await source.get(urllib.parse.quote("Fasteners/Nope/missing.stl", safe=""))
