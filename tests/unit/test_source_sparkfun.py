"""Unit tests for stlhunt.sources.sparkfun."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.openrepo import OpenRepoSource
from stlhunt.sources.sparkfun import SparkFunSource

TREE_URL = "https://api.github.com/repos/sparkfun/3D_Models/git/trees/master?recursive=1"
RAW_BASE = "https://raw.githubusercontent.com/sparkfun/3D_Models/master/"


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _add_tree(httpx_mock, tree: list[dict]) -> None:
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes({"tree": tree}),
        headers={"Content-Type": "application/json"},
    )


@pytest.fixture(autouse=True)
def _clear_caches():
    OpenRepoSource.clear_cache()
    SparkFunSource.clear_cache()
    yield
    OpenRepoSource.clear_cache()
    SparkFunSource.clear_cache()


TREE = [
    {
        "path": "Products/RedBoard/RedBoard.step",
        "type": "blob",
        "size": 10000,
    },
    {
        "path": "Products/RedBoard/RedBoard.iges",
        "type": "blob",
        "size": 12000,
    },
    {
        "path": "Products/RedBoard/RedBoard.stl",
        "type": "blob",
        "size": 8000,
    },
    {
        "path": "Products/RedBoard/RedBoard.pdf",
        "type": "blob",
        "size": 50000,
    },
    {
        "path": "Products/RedBoard/README.md",
        "type": "blob",
        "size": 200,
    },
    {
        "path": "Products/RedBoard/empty.stl",
        "type": "blob",
        "size": 0,
    },
    {
        "path": "Products/Enclosure/Enclosure.obj",
        "type": "blob",
        "size": 3000,
    },
    {
        "path": "Products/Enclosure/Enclosure.stp",
        "type": "blob",
        "size": 4000,
    },
    {
        "path": "Products/Sensor/Sensor.3MF",
        "type": "blob",
        "size": 1500,
    },
    {
        "path": "Products/Sensor/Sensor.ply",
        "type": "blob",
        "size": 1600,
    },
    {
        "path": "Products/Sensor/Sensor.igs",
        "type": "blob",
        "size": 1700,
    },
    {
        "path": "Products/RedBoard",
        "type": "tree",
    },
]


def test_metadata():
    source = SparkFunSource()
    assert source.name == SourceName.SPARKFUN
    assert source.repo == "sparkfun/3D_Models"
    assert source.branch == "master"
    assert source.creator == "SparkFun Electronics"
    assert source.license == "CC-BY-SA 4.0"
    assert source.tree_url == TREE_URL
    assert source.raw_base == RAW_BASE
    assert source.repo_page_url == "https://github.com/sparkfun/3D_Models"


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await SparkFunSource().is_available() is True


@pytest.mark.asyncio
async def test_search_filter_case_extension_and_limit(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = SparkFunSource()

    results = await source.search("REDBOARD", limit=10)

    # Matches .step, .iges, .stl (including size-0 blobs, which search surfaces);
    # excludes .pdf, README.md, and tree entries.
    assert len(results) == 4
    paths = {urllib.parse.unquote(r.id) for r in results}
    assert paths == {
        "Products/RedBoard/RedBoard.step",
        "Products/RedBoard/RedBoard.iges",
        "Products/RedBoard/RedBoard.stl",
        "Products/RedBoard/empty.stl",
    }
    assert all(r.source == SourceName.SPARKFUN for r in results)
    assert all(r.creator == "SparkFun Electronics" for r in results)
    assert all(r.license == "CC-BY-SA 4.0" for r in results)
    assert all(
        r.url.startswith("https://github.com/sparkfun/3D_Models/blob/master/") for r in results
    )

    limited = await source.search("products", limit=2)
    assert len(limited) == 2


@pytest.mark.asyncio
async def test_search_no_match_returns_empty(httpx_mock):
    _add_tree(httpx_mock, TREE)
    results = await SparkFunSource().search("nonexistent_board", limit=10)
    assert results == []


@pytest.mark.asyncio
async def test_search_includes_all_configured_model_exts(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = SparkFunSource()

    obj = await source.search("Enclosure.obj", limit=10)
    assert len(obj) == 1
    assert obj[0].source == SourceName.SPARKFUN

    stp = await source.search("enclosure.stp", limit=10)
    assert len(stp) == 1

    three_mf = await source.search("sensor.3mf", limit=10)
    assert len(three_mf) == 1

    ply = await source.search("sensor.ply", limit=10)
    assert len(ply) == 1

    igs = await source.search("sensor.igs", limit=10)
    assert len(igs) == 1


@pytest.mark.asyncio
async def test_get_related_files_raw_urls_and_formats(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = SparkFunSource()
    model_id = urllib.parse.quote("Products/RedBoard/RedBoard.step", safe="")

    model = await source.get(model_id)

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.SPARKFUN
    assert model.creator == "SparkFun Electronics"
    assert model.license == "CC-BY-SA 4.0"
    assert model.images == []

    files = {f.name: f for f in model.files}
    # Related: model exts + .pdf; excludes README.md, empty.stl, other dirs.
    assert set(files) == {
        "RedBoard.step",
        "RedBoard.iges",
        "RedBoard.stl",
        "RedBoard.pdf",
    }

    assert files["RedBoard.step"].format == FileFormat.STEP
    assert files["RedBoard.stl"].format == FileFormat.STL
    assert files["RedBoard.iges"].format == FileFormat.OTHER
    assert files["RedBoard.pdf"].format == FileFormat.OTHER

    for name, sf in files.items():
        expected_url = RAW_BASE + urllib.parse.quote(f"Products/RedBoard/{name}", safe="/")
        assert sf.url == expected_url
        assert sf.url.startswith(RAW_BASE)

    assert files["RedBoard.step"].size_bytes == 10000
    assert files["RedBoard.pdf"].size_bytes == 50000


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = SparkFunSource()

    with pytest.raises(ValueError, match="sparkfun model not found"):
        await source.get("Products%2FMissing%2FMissing.stl")
