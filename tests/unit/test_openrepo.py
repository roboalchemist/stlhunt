"""Unit tests for stlhunt.sources.openrepo."""

from __future__ import annotations

import json
import time
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.openrepo import _TREE_CACHES, OpenRepoSource


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _add_tree(httpx_mock, tree: list[dict], url: str | None = None) -> None:
    httpx_mock.add_response(
        url=url or FakeRepo.tree_url_for(),
        method="GET",
        status_code=200,
        content=_json_bytes({"tree": tree}),
        headers={"Content-Type": "application/json"},
    )


class FakeRepo(OpenRepoSource):
    name = SourceName.FREECAD
    repo = "acme/parts"
    branch = "main"
    creator = "Acme"
    license = "MIT"
    model_exts = frozenset({".stl", ".step"})

    @classmethod
    def tree_url_for(cls) -> str:
        return f"https://api.github.com/repos/{cls.repo}/git/trees/{cls.branch}?recursive=1"


class FilteredFakeRepo(FakeRepo):
    name = SourceName.SPARKFUN
    all_exts = frozenset({".stl", ".step", ".txt"})


TREE = [
    {
        "path": "Robots/Arm/arm_v1.stl",
        "type": "blob",
        "size": 1234,
    },
    {
        "path": "Robots/Arm/arm_v1.step",
        "type": "blob",
        "size": 4321,
    },
    {
        "path": "Robots/Arm/notes.txt",
        "type": "blob",
        "size": 100,
    },
    {
        "path": "Robots/Arm/README.md",
        "type": "blob",
        "size": 50,
    },
    {
        "path": "Robots/Arm/empty.stl",
        "type": "blob",
        "size": 0,
    },
    {
        "path": "Robots/Stand/model.OBJ",
        "type": "blob",
        "size": 2000,
    },
    {
        "path": "Cars/Wheel/Tire Model.STL",
        "type": "blob",
        "size": 999,
    },
    {
        "path": "Robots/Arm",
        "type": "tree",
    },
]


@pytest.fixture(autouse=True)
def _clear_caches():
    OpenRepoSource.clear_cache()
    FilteredFakeRepo.clear_cache()
    yield
    OpenRepoSource.clear_cache()
    FilteredFakeRepo.clear_cache()


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await FakeRepo().is_available() is True


def test_properties():
    source = FakeRepo()
    assert source.tree_url == ("https://api.github.com/repos/acme/parts/git/trees/main?recursive=1")
    assert source.raw_base == "https://raw.githubusercontent.com/acme/parts/main/"
    assert source.repo_page_url == "https://github.com/acme/parts"


@pytest.mark.asyncio
async def test_search_filters_case_and_extension(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()

    # Matches arm_v1.stl and arm_v1.step; excludes notes.txt, README.md, empty.stl,
    # OBJ (not in model_exts).
    results = await source.search("ARM_V1", limit=10)
    assert len(results) == 2
    assert {r.title for r in results} == {"arm v1"}
    assert all(r.source == SourceName.FREECAD for r in results)


@pytest.mark.asyncio
async def test_search_case_insensitive_and_missing_ext_filtered(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()

    # 'tire' matches Tire Model.STL case-insensitively.
    results = await source.search("tire", limit=10)
    assert len(results) == 1
    assert results[0].title == "Tire Model"

    # 'model.obj' matches only the OBJ, which is not in model_exts.
    assert await source.search("model.obj", limit=10) == []


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    tree = [{"path": f"Parts/part_{i}.stl", "type": "blob", "size": 10 + i} for i in range(5)]
    _add_tree(httpx_mock, tree)
    results = await FakeRepo().search("part", limit=3)
    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_no_match_returns_empty(httpx_mock):
    _add_tree(httpx_mock, TREE)
    assert await FakeRepo().search("nonexistent", limit=10) == []


def test_entry_to_result_fields():
    source = FakeRepo()
    path = "Robots/Arm/arm_v1.stl"
    result = source._entry_to_result({"path": path, "type": "blob", "size": 1})
    assert result is not None
    assert result.id == urllib.parse.quote(path, safe="")
    assert result.source == SourceName.FREECAD
    assert result.title == "arm v1"
    assert result.creator == "Acme"
    assert result.license == "MIT"
    assert result.url == ("https://github.com/acme/parts/blob/main/" + urllib.parse.quote(path))
    assert result.thumbnail_url is None
    assert "open" in result.tags
    assert "parts" in result.tags
    assert "Arm" in result.tags
    assert "stl" in result.tags
    assert "acme/parts" in (result.description or "")
    assert "Arm" in (result.description or "")


def test_entry_to_result_root_level_and_empty_path():
    source = FakeRepo()
    result = source._entry_to_result({"path": "top.stl", "type": "blob", "size": 1})
    assert result is not None
    assert result.title == "top"
    assert "Arm" not in result.tags
    assert "Arm" not in (result.description or "")

    assert source._entry_to_result({"type": "blob", "size": 1}) is None
    assert source._entry_to_result({"path": "", "type": "blob"}) is None


@pytest.mark.parametrize(
    "filename, expected",
    [
        ("model.stl", FileFormat.STL),
        ("model.obj", FileFormat.OBJ),
        ("model.step", FileFormat.STEP),
        ("model.STP", FileFormat.STEP),
        ("model.3mf", FileFormat.THREE_MF),
        ("model.ply", FileFormat.PLY),
        ("readme.txt", FileFormat.OTHER),
        ("noext", FileFormat.OTHER),
    ],
)
def test_entry_to_file_format_mapping_and_url(filename: str, expected: FileFormat):
    source = FakeRepo()
    path = f"Robots/Arm/{filename}"
    sf = source._entry_to_file({"path": path, "type": "blob", "size": 77})
    assert sf.name == filename
    assert sf.format == expected
    assert sf.size_bytes == 77
    assert sf.url == "https://raw.githubusercontent.com/acme/parts/main/" + (
        urllib.parse.quote(path, safe="/")
    )


def test_entry_to_file_encodes_spaces_keeps_slashes_and_zero_size():
    source = FakeRepo()
    path = "Cars/Wheel/Tire Model.STL"
    sf = source._entry_to_file({"path": path, "type": "blob", "size": 0})
    assert sf.url == (
        "https://raw.githubusercontent.com/acme/parts/main/Cars/Wheel/Tire%20Model.STL"
    )
    assert sf.size_bytes is None


@pytest.mark.asyncio
async def test_get_related_files_and_raw_encoding(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()
    path = "Robots/Arm/arm_v1.stl"
    model = await source.get(urllib.parse.quote(path, safe=""))

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.FREECAD
    assert model.title == "arm v1"
    assert model.description == "Open repository model — Robots/Arm"
    assert model.images == []
    names = [f.name for f in model.files]
    assert "arm_v1.stl" in names
    assert "arm_v1.step" in names
    assert "notes.txt" in names
    assert "README.md" in names
    # zero-size blobs filtered out
    assert "empty.stl" not in names
    # other directories excluded
    assert "model.OBJ" not in names
    assert "Tire Model.STL" not in names


@pytest.mark.asyncio
async def test_get_raw_url_encodes_spaces(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()
    path = "Cars/Wheel/Tire Model.STL"
    model = await source.get(urllib.parse.quote(path, safe=""))
    assert len(model.files) == 1
    assert " " not in model.files[0].url
    assert model.files[0].url.endswith("Cars/Wheel/Tire%20Model.STL")
    assert model.description == "Open repository model — Cars/Wheel"


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()
    with pytest.raises(ValueError, match="freecad model not found:"):
        await source.get(urllib.parse.quote("Robots/NoSuch/x.stl", safe=""))


@pytest.mark.asyncio
async def test_all_exts_filters_related_files(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FilteredFakeRepo()
    path = "Robots/Arm/arm_v1.stl"
    model = await source.get(urllib.parse.quote(path, safe=""))
    names = [f.name for f in model.files]
    assert "arm_v1.stl" in names
    assert "arm_v1.step" in names
    assert "notes.txt" in names
    assert "README.md" not in names
    assert "empty.stl" not in names


@pytest.mark.asyncio
async def test_cache_reused_and_clear_cache(httpx_mock):
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()
    tree1 = await source._get_tree()
    tree2 = await FakeRepo()._get_tree()
    assert tree1 is tree2
    assert len(httpx_mock.get_requests()) == 1

    FakeRepo.clear_cache()
    _add_tree(httpx_mock, TREE)
    tree3 = await source._get_tree()
    assert len(httpx_mock.get_requests()) == 2
    assert tree3 is not tree1


@pytest.mark.asyncio
async def test_cache_is_per_subclass(httpx_mock):
    _add_tree(httpx_mock, TREE)
    tree = await FilteredFakeRepo()._get_tree()
    # FakeRepo cache is separate; it must issue its own request.
    _add_tree(httpx_mock, TREE, url=FakeRepo.tree_url_for())
    tree2 = await FakeRepo()._get_tree()
    assert tree is not tree2
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_cache_refreshes_after_ttl(httpx_mock):
    _add_tree(httpx_mock, TREE)
    _add_tree(httpx_mock, TREE)
    source = FakeRepo()
    await source._get_tree()

    key = (FakeRepo, FakeRepo.tree_url_for())
    _TREE_CACHES[key] = (time.time() - 1e6, _TREE_CACHES[key][1])

    await source._get_tree()
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_clear_cache_on_base_clears_subclasses(httpx_mock):
    _add_tree(httpx_mock, TREE)
    await FakeRepo()._get_tree()
    assert _TREE_CACHES
    OpenRepoSource.clear_cache()
    assert not _TREE_CACHES
