"""Unit tests for stlhunt.sources.nasa3d."""

from __future__ import annotations

import json
import time
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.nasa3d import RAW_BASE, TREE_URL, NASA3DSource

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


def _make_source() -> NASA3DSource:
    """Return a NASA3DSource with cleared class-level cache."""
    NASA3DSource._tree_cache = None
    NASA3DSource._cache_time = 0.0
    return NASA3DSource()


# ---------------------------------------------------------------------------
# Fixture tree data
# ---------------------------------------------------------------------------

TREE_RESPONSE = {
    "sha": "abc123",
    "url": "https://api.github.com/repos/nasa/NASA-3D-Resources/git/trees/master",
    "tree": [
        {
            "path": "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.stl",
            "type": "blob",
            "sha": "34180420552e0abddf537ddea76fc245261b49dc",
            "size": 7138484,
        },
        {
            "path": "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.png",
            "type": "blob",
            "sha": "ffff",
            "size": 1169854,
        },
        {
            "path": "3D Printing/Apollo 11 - Landing Site/README.txt",
            "type": "blob",
            "sha": "aaaa",
            "size": 512,
        },
        {
            "path": "3D Printing/Curiosity Rover/Curiosity Rover.stl",
            "type": "blob",
            "sha": "bbbb",
            "size": 2048000,
        },
        {
            "path": "3D Printing/Curiosity Rover/Curiosity Rover Body.obj",
            "type": "blob",
            "sha": "cccc",
            "size": 1024000,
        },
        {
            "path": "3D Models/International Space Station/ISS.glb",
            "type": "blob",
            "sha": "dddd",
            "size": 50000000,
        },
        {
            "path": "3D Printing",
            "type": "tree",
            "sha": "eeee",
        },
    ],
    "truncated": False,
}


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true():
    """NASA3D is fully public — is_available always returns True."""
    source = _make_source()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search — filters by query terms
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_filters_by_query_term(httpx_mock):
    """search('apollo') returns only entries whose path contains 'apollo'."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("apollo", limit=10)

    assert len(results) == 1
    assert "Apollo" in results[0].title
    assert results[0].source == SourceName.NASA3D
    assert results[0].thumbnail_url == (
        "https://raw.githubusercontent.com/nasa/NASA-3D-Resources/master/"
        "3D%20Printing/Apollo%2011%20-%20Landing%20Site/"
        "Apollo%2011%20-%20Landing%20Site.png"
    )


@pytest.mark.asyncio
async def test_search_case_insensitive(httpx_mock):
    """search() matches regardless of case."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results_lower = await source.search("curiosity", limit=10)
    # Reset cache so second call still works
    NASA3DSource._tree_cache = None
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )
    results_upper = await source.search("CURIOSITY", limit=10)

    assert len(results_lower) >= 1
    assert len(results_upper) >= 1


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    """search() returns at most *limit* results."""
    # Build a tree with 5 printable Apollo entries
    many_entries = [
        {
            "path": f"3D Printing/Apollo {i}/Apollo {i}.stl",
            "type": "blob",
            "sha": f"sha{i}",
            "size": 1000,
        }
        for i in range(5)
    ]
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes({"tree": many_entries}),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("apollo", limit=3)

    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_returns_empty_when_no_match(httpx_mock):
    """search() returns [] when nothing in the tree matches the query."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    results = await source.search("xyzzy_nonexistent_model", limit=10)

    assert results == []


@pytest.mark.asyncio
async def test_search_only_returns_printable_exts(httpx_mock):
    """search() does not surface .glb files — only printable extensions."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    # "space station" matches the GLB entry but not printable exts
    results = await source.search("space station", limit=10)

    assert results == []


# ---------------------------------------------------------------------------
# _entry_to_result — builds correct URL and title
# ---------------------------------------------------------------------------


def test_entry_to_result_builds_correct_url():
    """_entry_to_result produces a GitHub blob URL with percent-encoding."""
    source = _make_source()
    entry = {
        "path": "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.stl",
        "type": "blob",
        "sha": "abc",
        "size": 7138484,
    }
    result = source._entry_to_result(entry)

    assert result is not None
    assert result.source == SourceName.NASA3D
    assert result.creator == "NASA"
    encoded = urllib.parse.quote(entry["path"])
    assert encoded in result.url
    assert result.url.startswith("https://github.com/nasa/NASA-3D-Resources/blob/master/")


def test_entry_to_result_builds_human_readable_title():
    """_entry_to_result converts filename to human-readable title."""
    source = _make_source()
    entry = {
        "path": "3D Printing/Curiosity Rover/Curiosity_Rover_Body.stl",
        "type": "blob",
        "sha": "aaa",
        "size": 1000,
    }
    result = source._entry_to_result(entry)

    assert result is not None
    # Underscores become spaces, extension stripped
    assert result.title == "Curiosity Rover Body"


def test_entry_to_result_id_is_url_encoded_path():
    """_entry_to_result sets id to the URL-percent-encoded path."""
    source = _make_source()
    path = "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.stl"
    entry = {"path": path, "type": "blob", "sha": "abc", "size": 100}
    result = source._entry_to_result(entry)

    assert result is not None
    assert result.id == urllib.parse.quote(path, safe="")


def test_entry_to_result_tags_contain_nasa_and_folder_and_ext():
    """_entry_to_result includes 'nasa', folder slug, and extension in tags."""
    source = _make_source()
    entry = {
        "path": "3D Printing/Apollo 11 - Landing Site/model.stl",
        "type": "blob",
        "sha": "abc",
        "size": 100,
    }
    result = source._entry_to_result(entry)

    assert result is not None
    assert "nasa" in result.tags
    assert "stl" in result.tags
    # Folder is the second path component (index 1 when len(parts) > 2)
    assert "apollo-11---landing-site" in result.tags


def test_entry_to_result_returns_none_for_empty_path():
    """_entry_to_result returns None when entry has no path."""
    source = _make_source()
    result = source._entry_to_result({"type": "blob", "sha": "abc", "size": 0})
    assert result is None


# ---------------------------------------------------------------------------
# _entry_to_file — maps extensions to FileFormat
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename, expected_format",
    [
        ("model.stl", FileFormat.STL),
        ("model.obj", FileFormat.OBJ),
        ("model.3mf", FileFormat.THREE_MF),
        ("model.ply", FileFormat.PLY),
        ("model.glb", FileFormat.OTHER),
        ("model.fbx", FileFormat.OTHER),
        ("archive.7z", FileFormat.OTHER),
        ("README.txt", FileFormat.OTHER),
    ],
)
def test_entry_to_file_maps_format(filename: str, expected_format: FileFormat):
    """_entry_to_file correctly maps file extensions to FileFormat."""
    source = _make_source()
    entry = {
        "path": f"3D Printing/Some Model/{filename}",
        "type": "blob",
        "sha": "abc",
        "size": 1024,
    }
    sf = source._entry_to_file(entry)

    assert sf.format == expected_format
    assert sf.name == filename
    assert sf.size_bytes == 1024
    assert sf.url == RAW_BASE + urllib.parse.quote(entry["path"], safe="")


def test_entry_to_file_url_contains_encoded_spaces():
    """_entry_to_file URL-encodes spaces in the path."""
    source = _make_source()
    entry = {
        "path": "3D Printing/Apollo 11/Apollo 11.stl",
        "type": "blob",
        "sha": "abc",
        "size": 500,
    }
    sf = source._entry_to_file(entry)

    assert " " not in sf.url
    assert "Apollo%2011" in sf.url or "Apollo+11" in sf.url or "Apollo%2011" in sf.url


# ---------------------------------------------------------------------------
# get() — success
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock):
    """get() returns a ModelDetail for a known path."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    path = "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.stl"
    model_id = urllib.parse.quote(path, safe="")

    source = _make_source()
    model = await source.get(model_id)

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.NASA3D
    assert model.creator == "NASA"
    assert model.thumbnail_url is not None
    assert model.thumbnail_url.endswith("Apollo%2011%20-%20Landing%20Site.png")
    assert model.images == [model.thumbnail_url]


@pytest.mark.asyncio
async def test_get_includes_related_files(httpx_mock):
    """get() includes all files from the same directory."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    # The Apollo 11 directory has .stl and README.txt entries
    path = "3D Printing/Apollo 11 - Landing Site/Apollo 11 - Landing Site.stl"
    model_id = urllib.parse.quote(path, safe="")

    source = _make_source()
    model = await source.get(model_id)

    file_names = [f.name for f in model.files]
    assert "Apollo 11 - Landing Site.stl" in file_names
    # README.txt is in the same dir but has size 0 entries filtered; 512 here so included
    assert "README.txt" in file_names


# ---------------------------------------------------------------------------
# get() — raises ValueError for unknown path
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_raises_value_error_for_unknown_path(httpx_mock):
    """get() raises ValueError when the model_id path is not in the tree."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    with pytest.raises(ValueError, match="NASA3D model not found"):
        await source.get("3D%20Printing%2FNonExistent%2FModel.stl")


# ---------------------------------------------------------------------------
# Tree cache — shared across instances, respects TTL
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_tree_cache_is_used_on_second_call(httpx_mock):
    """_get_tree() returns cached data without a second HTTP call."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    # First call fetches
    tree1 = await source._get_tree()
    # Second call should use cache (httpx_mock would raise if another request happened)
    tree2 = await source._get_tree()

    assert tree1 is tree2


@pytest.mark.asyncio
async def test_tree_cache_is_shared_across_instances(httpx_mock):
    """Class-level cache means separate instances share one fetch."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source1 = NASA3DSource()
    NASA3DSource._tree_cache = None
    NASA3DSource._cache_time = 0.0

    await source1._get_tree()  # populates class-level cache

    # source2 should use the cache, no additional HTTP request
    source2 = NASA3DSource()
    tree = await source2._get_tree()
    assert tree is NASA3DSource._tree_cache


@pytest.mark.asyncio
async def test_tree_cache_refreshes_after_ttl(httpx_mock):
    """_get_tree() fetches fresh data when the TTL has expired."""
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )
    # Add second response for refresh
    httpx_mock.add_response(
        url=TREE_URL,
        method="GET",
        status_code=200,
        content=_json_bytes(TREE_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = _make_source()
    await source._get_tree()

    # Expire the cache
    NASA3DSource._cache_time = time.time() - (NASA3DSource._CACHE_TTL + 1)

    # Should trigger a fresh fetch
    await source._get_tree()

    # Both responses should have been consumed
    assert len(httpx_mock.get_requests()) == 2
