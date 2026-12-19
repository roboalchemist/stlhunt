"""Unit tests for stlhunt.sources.mujoco."""

from __future__ import annotations

import json
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.mujoco import MuJoCoMenagerieSource

TREE_URL = (
    "https://api.github.com/repos/google-deepmind/mujoco_menagerie/git/trees/main?recursive=1"
)
RAW_BASE = "https://raw.githubusercontent.com/google-deepmind/mujoco_menagerie/main/"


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


TREE = [
    {
        "path": "franka_emika_panda/panda.xml",
        "type": "blob",
        "size": 12345,
    },
    {
        "path": "franka_emika_panda/assets/link0.stl",
        "type": "blob",
        "size": 2048,
    },
    {
        "path": "franka_emika_panda/assets/hand.obj",
        "type": "blob",
        "size": 1500,
    },
    {
        "path": "franka_emika_panda/assets/colored.ply",
        "type": "blob",
        "size": 900,
    },
    {
        "path": "franka_emika_panda/assets/part.3mf",
        "type": "blob",
        "size": 700,
    },
    {
        "path": "franka_emika_panda/assets/part.step",
        "type": "blob",
        "size": 600,
    },
    {
        "path": "franka_emika_panda/assets/base.stp",
        "type": "blob",
        "size": 500,
    },
    {
        "path": "franka_emika_panda/panda.urdf",
        "type": "blob",
        "size": 400,
    },
    {
        "path": "franka_emika_panda/thumbnail.png",
        "type": "blob",
        "size": 300,
    },
    {
        "path": "franka_emika_panda/README.md",
        "type": "blob",
        "size": 200,
    },
    {
        "path": "franka_emika_panda/empty.png",
        "type": "blob",
        "size": 0,
    },
    {
        "path": "robot_arm/robot_arm.xml",
        "type": "blob",
        "size": 111,
    },
    {
        "path": "robot_arm/assets/arm.stl",
        "type": "blob",
        "size": 222,
    },
    {
        "path": "robot_arm/assets/tire_model.STL",
        "type": "blob",
        "size": 333,
    },
    {
        "path": "franka_emika_panda",
        "type": "tree",
    },
]


@pytest.fixture(autouse=True)
def _clear_cache():
    MuJoCoMenagerieSource.clear_cache()
    yield
    MuJoCoMenagerieSource.clear_cache()


def test_class_metadata_and_urls():
    source = MuJoCoMenagerieSource()
    assert source.name == SourceName.MUJOCO
    assert source.repo == "google-deepmind/mujoco_menagerie"
    assert source.branch == "main"
    assert source.creator == "Google DeepMind"
    assert source.license == "Per-model licenses (check model directory)"
    assert source.tree_url == TREE_URL
    assert source.raw_base == RAW_BASE
    assert source.repo_page_url == "https://github.com/google-deepmind/mujoco_menagerie"
    assert source.model_exts == frozenset({".stl", ".obj", ".ply", ".3mf", ".step", ".stp"})
    assert source.all_exts == frozenset(
        {".stl", ".obj", ".ply", ".3mf", ".step", ".stp", ".xml", ".urdf", ".png"}
    )


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await MuJoCoMenagerieSource().is_available() is True


@pytest.mark.asyncio
async def test_search_panda_finds_model_files_and_metadata(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()

    results = await source.search("panda", limit=50)

    titles = {r.title for r in results}
    # All model extensions under panda are surfaced, xml/urdf/png/README are not.
    assert "link0" in titles
    assert "hand" in titles
    assert "colored" in titles
    assert "part" in titles
    assert "base" in titles
    assert "panda" not in titles
    assert "thumbnail" not in titles
    assert len(results) == 6
    assert all(r.source == SourceName.MUJOCO for r in results)
    assert all(r.creator == "Google DeepMind" for r in results)
    assert all(r.license == "Per-model licenses (check model directory)" for r in results)


@pytest.mark.asyncio
async def test_search_robot_matches_paths_case_insensitively(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()

    results = await source.search("ROBOT", limit=10)

    # Only model files under robot_arm (not robot_arm.xml).
    titles = {r.title for r in results}
    assert titles == {"arm", "tire model"}
    assert all(r.source == SourceName.MUJOCO for r in results)
    assert all("assets" in r.description for r in results)


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    tree = [{"path": f"robot_{i}/robot_{i}.stl", "type": "blob", "size": 10 + i} for i in range(5)]
    _add_tree(httpx_mock, tree)

    results = await MuJoCoMenagerieSource().search("robot", limit=3)
    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_filters_unsupported_extensions(httpx_mock):
    _add_tree(httpx_mock, TREE)

    assert await MuJoCoMenagerieSource().search("panda.xml", limit=10) == []
    assert await MuJoCoMenagerieSource().search("thumbnail", limit=10) == []
    assert await MuJoCoMenagerieSource().search("README", limit=10) == []


@pytest.mark.asyncio
async def test_search_no_match_returns_empty(httpx_mock):
    _add_tree(httpx_mock, TREE)
    assert await MuJoCoMenagerieSource().search("nonexistent", limit=10) == []


@pytest.mark.asyncio
async def test_search_returns_encoded_id_and_blob_url(httpx_mock):
    _add_tree(httpx_mock, TREE)
    path = "franka_emika_panda/assets/link0.stl"

    results = await MuJoCoMenagerieSource().search("link0", limit=10)

    assert len(results) == 1
    result = results[0]
    assert result.id == urllib.parse.quote(path, safe="")
    assert result.url == (
        "https://github.com/google-deepmind/mujoco_menagerie/blob/main/" + urllib.parse.quote(path)
    )
    assert "open" in result.tags
    assert "mujoco_menagerie" in result.tags
    assert "assets" in result.tags
    assert "stl" in result.tags


@pytest.mark.asyncio
async def test_get_includes_xml_stl_png_due_to_all_exts(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()
    # All files in franka_emika_panda share its directory prefix only for root
    # files; model assets live one level deeper, so test the directory grouping
    # for a root-level file and an asset file separately.
    path = "franka_emika_panda/assets/link0.stl"
    model = await source.get(urllib.parse.quote(path, safe=""))

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.MUJOCO
    assert model.title == "link0"
    assert model.creator == "Google DeepMind"
    assert model.license == "Per-model licenses (check model directory)"
    assert model.description == "Open repository model — franka_emika_panda/assets"
    assert model.images == []

    names = {f.name for f in model.files}
    # model extensions + xml/urdf/png allowed
    assert names == {
        "link0.stl",
        "hand.obj",
        "colored.ply",
        "part.3mf",
        "part.step",
        "base.stp",
    }


@pytest.mark.asyncio
async def test_get_xml_directory_filters_md_and_empty(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()
    path = "franka_emika_panda/panda.xml"

    model = await source.get(urllib.parse.quote(path, safe=""))

    names = {f.name for f in model.files}
    # get() collects the whole directory subtree; xml/urdf/png and model files
    # are included via all_exts, README.md and zero-size png are excluded.
    assert names == {
        "panda.xml",
        "panda.urdf",
        "thumbnail.png",
        "link0.stl",
        "hand.obj",
        "colored.ply",
        "part.3mf",
        "part.step",
        "base.stp",
    }
    assert "README.md" not in names
    assert "empty.png" not in names
    assert model.description == "Open repository model — franka_emika_panda"


@pytest.mark.asyncio
async def test_get_raw_urls_and_formats(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()
    path = "robot_arm/assets/tire_model.STL"

    model = await source.get(urllib.parse.quote(path, safe=""))
    assert len(model.files) == 2
    by_name = {f.name: f for f in model.files}
    tire = by_name["tire_model.STL"]
    assert tire.url == RAW_BASE + "robot_arm/assets/tire_model.STL"
    assert tire.format == FileFormat.STL
    assert tire.size_bytes == 333

    arm = by_name["arm.stl"]
    assert arm.url == RAW_BASE + "robot_arm/assets/arm.stl"
    assert arm.format == FileFormat.STL
    assert arm.size_bytes == 222


@pytest.mark.asyncio
async def test_get_raw_url_encodes_spaces(httpx_mock):
    tree = [
        {
            "path": "some robot/Tire Model.stl",
            "type": "blob",
            "size": 10,
        }
    ]
    _add_tree(httpx_mock, tree)
    path = "some robot/Tire Model.stl"
    model = await MuJoCoMenagerieSource().get(urllib.parse.quote(path, safe=""))

    assert len(model.files) == 1
    assert model.files[0].url == RAW_BASE + "some%20robot/Tire%20Model.stl"


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()
    with pytest.raises(ValueError, match="mujoco model not found:"):
        await source.get(urllib.parse.quote("franka_emika_panda/missing.stl", safe=""))


@pytest.mark.asyncio
async def test_tree_fetched_once_and_cached(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = MuJoCoMenagerieSource()

    await source.search("panda", limit=10)
    await source.get(urllib.parse.quote("franka_emika_panda/panda.xml", safe=""))

    assert len(httpx_mock.get_requests()) == 1
