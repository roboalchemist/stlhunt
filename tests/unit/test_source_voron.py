"""Unit tests for stlhunt.sources.voron."""

from __future__ import annotations

import asyncio
import json
import urllib.parse

import httpx
import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.voron import (
    _TREE_CACHES,
    REPOS,
    VoronSource,
)

REPO_TREES: dict[str, list[dict]] = {
    "VoronDesign/Voron-2": [
        {"path": "Files/STLs/Arm/Bracket.stl", "type": "blob", "size": 100},
        {"path": "Files/STLs/Arm/Bracket.step", "type": "blob", "size": 200},
        {"path": "Files/STLs/Arm/Bracket.png", "type": "blob", "size": 50},
        {"path": "Files/STLs/Arm/README.md", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/empty.stl", "type": "blob", "size": 0},
        {"path": "Files/STLs/Arm/Drawing.DXF", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Model.f3d", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Config.scad", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Part.3mf", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Part.obj", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Part.ply", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm/Part.igs", "type": "blob", "size": 10},
        {"path": "Files/STLs/Arm", "type": "tree"},
        {"path": "Files/CAD/Frame.stp", "type": "blob", "size": 30},
        {"path": "Shared/dup.stl", "type": "blob", "size": 5},
    ],
    "VoronDesign/Voron-Trident": [
        {
            "path": "Files/STL/Trident Bracket.stl",
            "type": "blob",
            "size": 400,
        },
    ],
    "VoronDesign/Voron-0": [
        {
            "path": "Files/STL/TopHat/Bracket Small.stl",
            "type": "blob",
            "size": 123,
        },
        {"path": "Files/STL/TopHat/notes.txt", "type": "blob", "size": 5},
    ],
    "VoronDesign/Voron-Stealthburner": [
        {
            "path": "Files/STL/SB Mount/Bracket SB.stl",
            "type": "blob",
            "size": 300,
        },
    ],
    "VoronDesign/VoronUsers": [
        {
            "path": "Printer Mods/AB/AB Motor Mount/AB-Motor_Mount.stl",
            "type": "blob",
            "size": 500,
        },
        {
            "path": "Printer Mods/AB/AB Motor Mount/pic.PNG",
            "type": "blob",
            "size": 10,
        },
        {"path": "Shared/dup.stl", "type": "blob", "size": 5},
    ],
}


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _tree_url(repo: str, ref: str) -> str:
    return f"https://api.github.com/repos/{repo}/git/trees/{ref}?recursive=1"


def _add_tree(
    httpx_mock,
    repo: str,
    ref: str,
    tree: list[dict] | None = None,
    status_code: int = 200,
) -> None:
    if status_code == 200:
        content = _json_bytes({"tree": REPO_TREES[repo] if tree is None else tree})
        headers = {"Content-Type": "application/json"}
    else:
        content = b"Internal Server Error"
        headers = {}
    httpx_mock.add_response(
        url=_tree_url(repo, ref),
        method="GET",
        status_code=status_code,
        content=content,
        headers=headers,
    )


def _add_all_trees(httpx_mock) -> None:
    for repo, ref in REPOS:
        _add_tree(httpx_mock, repo, ref)


@pytest.fixture(autouse=True)
def _clear_cache():
    VoronSource.clear_cache()
    yield
    VoronSource.clear_cache()


def test_source_metadata():
    source = VoronSource()
    assert source.name == SourceName.VORON
    assert source.creator == "VoronDesign community"
    assert source.license == "GPL-3.0"
    assert source.repos == REPOS
    assert REPOS == (
        ("VoronDesign/Voron-2", "Voron2.4"),
        ("VoronDesign/Voron-Trident", "main"),
        ("VoronDesign/Voron-0", "Voron0.2r1"),
        ("VoronDesign/Voron-Stealthburner", "main"),
        ("VoronDesign/VoronUsers", "main"),
    )
    assert source.model_exts == frozenset(
        {".stl", ".step", ".stp", ".f3d", ".dxf", ".3mf", ".scad", ".obj", ".ply"}
    )
    assert ".png" in source.all_exts


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await VoronSource().is_available() is True


@pytest.mark.asyncio
async def test_search_across_all_repos(httpx_mock):
    _add_all_trees(httpx_mock)
    results = await VoronSource().search("bracket", limit=10)

    assert len(results) == 5
    assert all(r.source == SourceName.VORON for r in results)
    ids = [r.id for r in results]
    assert "Voron-2:" + urllib.parse.quote("Files/STLs/Arm/Bracket.stl", safe="") in ids
    assert "Voron-2:" + urllib.parse.quote("Files/STLs/Arm/Bracket.step", safe="") in ids
    assert "Voron-0:" + urllib.parse.quote("Files/STL/TopHat/Bracket Small.stl", safe="") in ids
    assert "Voron-Trident:" + urllib.parse.quote("Files/STL/Trident Bracket.stl", safe="") in ids
    assert (
        "Voron-Stealthburner:" + urllib.parse.quote("Files/STL/SB Mount/Bracket SB.stl", safe="")
        in ids
    )

    bracket = next(
        r
        for r in results
        if r.id.startswith("Voron-2:")
        and r.title == "Bracket"
        and r.id.endswith(urllib.parse.quote("Bracket.stl", safe=""))
    )
    assert bracket.url == (
        "https://github.com/VoronDesign/Voron-2/blob/Voron2.4/Files/STLs/Arm/Bracket.stl"
    )
    assert bracket.creator == "VoronDesign community"
    assert bracket.license == "GPL-3.0"
    assert "open" in bracket.tags
    assert "voron" in bracket.tags
    assert "Voron-2" in bracket.tags
    assert "Arm" in bracket.tags
    assert "stl" in bracket.tags
    assert "VoronDesign/Voron-2" in (bracket.description or "")


@pytest.mark.asyncio
async def test_search_case_insensitive_limit_and_extension_filter(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()

    upper = await source.search("BRACKET", limit=10)
    lower = await source.search("bracket", limit=10)
    assert [r.id for r in upper] == [r.id for r in lower]
    assert len(upper) == 5

    limited = await source.search("bracket", limit=2)
    assert len(limited) == 2

    assert await source.search("notes", limit=10) == []
    assert await source.search("README", limit=10) == []
    assert await source.search("bracket.png", limit=10) == []


@pytest.mark.asyncio
async def test_search_includes_all_model_extensions(httpx_mock):
    _add_all_trees(httpx_mock)
    results = await VoronSource().search("Files/STLs/Arm/", limit=50)
    suffixes = {r.id.rsplit(".", 1)[-1].lower() for r in results}
    assert suffixes == {
        "stl",
        "step",
        "dxf",
        "f3d",
        "scad",
        "3mf",
        "obj",
        "ply",
    }


@pytest.mark.asyncio
async def test_search_title_and_url_encoding(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()

    mount = (await source.search("ab-motor_mount", limit=10))[0]
    assert mount.title == "AB Motor Mount"
    assert mount.id == "VoronUsers:" + urllib.parse.quote(
        "Printer Mods/AB/AB Motor Mount/AB-Motor_Mount.stl", safe=""
    )

    small = (await source.search("bracket small", limit=10))[0]
    assert small.url == (
        "https://github.com/VoronDesign/Voron-0/blob/Voron0.2r1/"
        "Files/STL/TopHat/Bracket%20Small.stl"
    )


@pytest.mark.asyncio
async def test_get_by_repo_slug_and_encoded_path(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()
    path = "Files/STLs/Arm/Bracket.stl"
    model_id = f"Voron-2:{urllib.parse.quote(path, safe='')}"
    model = await source.get(model_id)

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.VORON
    assert model.title == "Bracket"
    assert model.description == "Open repository model — Files/STLs/Arm"
    assert model.creator == "VoronDesign community"
    assert model.license == "GPL-3.0"
    assert model.images == []

    names = [f.name for f in model.files]
    for expected in (
        "Bracket.stl",
        "Bracket.step",
        "Bracket.png",
        "Drawing.DXF",
        "Model.f3d",
        "Config.scad",
        "Part.3mf",
        "Part.obj",
        "Part.ply",
    ):
        assert expected in names
    assert "README.md" not in names
    assert "empty.stl" not in names
    assert "Part.igs" not in names
    assert "Frame.stp" not in names

    stl = next(f for f in model.files if f.name == "Bracket.stl")
    assert stl.url == (
        "https://raw.githubusercontent.com/VoronDesign/Voron-2/Voron2.4/Files/STLs/Arm/Bracket.stl"
    )
    assert stl.format == FileFormat.STL
    assert stl.size_bytes == 100

    step = next(f for f in model.files if f.name == "Bracket.step")
    assert step.format == FileFormat.STEP


@pytest.mark.asyncio
async def test_get_raw_url_encodes_spaces_in_ref_path(httpx_mock):
    _add_all_trees(httpx_mock)
    path = "Files/STL/TopHat/Bracket Small.stl"
    model_id = f"Voron-0:{urllib.parse.quote(path, safe='')}"
    model = await VoronSource().get(model_id)

    names = [f.name for f in model.files]
    assert names == ["Bracket Small.stl"]
    assert model.files[0].url == (
        "https://raw.githubusercontent.com/VoronDesign/Voron-0/Voron0.2r1/"
        "Files/STL/TopHat/Bracket%20Small.stl"
    )
    assert " " not in model.files[0].url


@pytest.mark.asyncio
async def test_get_by_raw_encoded_path_when_unambiguous(httpx_mock):
    _add_all_trees(httpx_mock)
    path = "Files/STLs/Arm/Bracket.stl"
    model = await VoronSource().get(urllib.parse.quote(path, safe=""))
    assert model.id == f"Voron-2:{urllib.parse.quote(path, safe='')}"
    assert model.title == "Bracket"


@pytest.mark.asyncio
async def test_get_raw_path_ambiguous_raises_value_error(httpx_mock):
    _add_all_trees(httpx_mock)
    path = "Shared/dup.stl"
    with pytest.raises(ValueError, match="ambiguous"):
        await VoronSource().get(urllib.parse.quote(path, safe=""))


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()

    with pytest.raises(ValueError, match="voron model not found:"):
        await source.get(f"Voron-2:{urllib.parse.quote('Files/NoSuch/missing.stl', safe='')}")

    with pytest.raises(ValueError, match="voron model not found:"):
        await source.get(urllib.parse.quote("Files/NoSuch/missing.stl", safe=""))

    with pytest.raises(ValueError, match="voron model not found:"):
        await source.get(f"NoSuchRepo:{urllib.parse.quote('Files/STLs/Arm/Bracket.stl', safe='')}")


@pytest.mark.asyncio
async def test_search_partial_failure_http_500(httpx_mock, monkeypatch, caplog):
    async def _no_sleep(_seconds):
        return None

    monkeypatch.setattr(asyncio, "sleep", _no_sleep)

    for repo, ref in REPOS:
        if repo == "VoronDesign/Voron-Trident":
            for _ in range(3):
                _add_tree(httpx_mock, repo, ref, status_code=500)
        else:
            _add_tree(httpx_mock, repo, ref)

    with caplog.at_level("WARNING", logger="stlhunt.sources.voron"):
        results = await VoronSource().search("bracket", limit=10)

    assert len(results) == 4
    assert all(not r.id.startswith("Voron-Trident:") for r in results)
    assert any("Voron-Trident" in rec.message for rec in caplog.records)


@pytest.mark.asyncio
async def test_search_partial_failure_network_error(httpx_mock):
    for repo, ref in REPOS:
        if repo == "VoronDesign/Voron-Stealthburner":
            httpx_mock.add_exception(
                httpx.ConnectError("connection refused"),
                url=_tree_url(repo, ref),
            )
        else:
            _add_tree(httpx_mock, repo, ref)

    results = await VoronSource().search("bracket", limit=10)
    assert len(results) == 4
    assert all(not r.id.startswith("Voron-Stealthburner:") for r in results)


@pytest.mark.asyncio
async def test_cache_reused_across_calls_and_instances(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()

    first = await source.search("bracket", limit=10)
    second = await VoronSource().search("bracket", limit=10)
    model = await VoronSource().get(
        f"Voron-2:{urllib.parse.quote('Files/STLs/Arm/Bracket.stl', safe='')}"
    )

    assert [r.id for r in first] == [r.id for r in second]
    assert model.title == "Bracket"
    # One request per repo, cached across all subsequent calls.
    assert len(httpx_mock.get_requests()) == len(REPOS)
    assert len(_TREE_CACHES) == len(REPOS)

    VoronSource.clear_cache()
    assert _TREE_CACHES == {}


@pytest.mark.asyncio
async def test_cache_refreshes_after_clear(httpx_mock):
    _add_all_trees(httpx_mock)
    source = VoronSource()
    await source.search("bracket", limit=10)
    assert len(httpx_mock.get_requests()) == len(REPOS)

    source.clear_cache()
    _add_all_trees(httpx_mock)
    results = await source.search("bracket", limit=10)
    assert len(results) == 5
    assert len(httpx_mock.get_requests()) == 2 * len(REPOS)
