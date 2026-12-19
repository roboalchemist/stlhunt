"""Unit tests for stlhunt.sources.kicad."""

from __future__ import annotations

import json
import logging
import time
import urllib.parse

import pytest

from stlhunt.models import FileFormat, ModelDetail, SourceName
from stlhunt.sources.kicad import _TREE_CACHES, KiCadSource


def _json_bytes(data: list | dict) -> bytes:
    return json.dumps(data).encode()


def _add_tree_page(httpx_mock, page: int, entries: list[dict], status_code: int = 200):
    httpx_mock.add_response(
        url=KiCadSource.tree_page_url(page),
        method="GET",
        status_code=status_code,
        content=_json_bytes(entries),
        headers={"Content-Type": "application/json"},
    )


def _blob(path: str, entry_id: str | None = None) -> dict:
    return {"path": path, "type": "blob", "id": entry_id or f"id-{path}"}


# Page 1 has exactly 100 entries so the fetcher requests page 2.
PAGE1: list[dict] = (
    [_blob(f"Filler.pretty/filler_{i}.wrl") for i in range(98)]
    + [{"path": "Package_TO_SOT_SMD.pretty", "type": "tree", "id": "tree-1"}]
    + [_blob("Package_TO_SOT_SMD.pretty/SOT-23.step")]
)
assert len(PAGE1) == 100

PAGE2: list[dict] = [
    _blob("Package_TO_SOT_SMD.pretty/SOT-23.wrl"),
    _blob("Package_TO_SOT_SMD.pretty/SOT-23.stp"),
    _blob("Package_TO_SOT_SMD.pretty/SOT-23.kicad_mod"),
    _blob("Package_TO_SOT_SMD.pretty/other.png"),
    _blob("Package_TO_SOT_SMD.pretty/subdir/Nested.step"),
    _blob("Package_SO.pretty/SOIC-8.step"),
    _blob("Package_SO.pretty/SOIC-8.wrl"),
    _blob("Package_Resistor.pretty/Resistor_0603.STEP"),
    _blob("TopLevel.stp"),
]


@pytest.fixture(autouse=True)
def _clear_cache():
    KiCadSource.clear_cache()
    yield
    KiCadSource.clear_cache()


# ---------------------------------------------------------------------------
# Metadata / properties
# ---------------------------------------------------------------------------


def test_metadata():
    source = KiCadSource()
    assert source.name == SourceName.KICAD
    assert source.creator == "KiCad"
    assert source.license == "CC-BY-SA-4.0 with KiCad Libraries Exception"
    assert source.model_exts == frozenset({".step", ".stp", ".wrl"})


@pytest.mark.asyncio
async def test_is_available_always_true():
    assert await KiCadSource().is_available() is True


def test_urls():
    source = KiCadSource()
    assert KiCadSource.tree_page_url(1) == (
        "https://gitlab.com/api/v4/projects/"
        "kicad%2Flibraries%2Fkicad-packages3D/repository/tree"
        "?ref=master&recursive=true&per_page=100&page=1"
    )
    assert KiCadSource.tree_page_url(3).endswith("&page=3")
    assert source.raw_base == ("https://gitlab.com/kicad/libraries/kicad-packages3D/-/raw/master/")
    assert source.page_base == (
        "https://gitlab.com/kicad/libraries/kicad-packages3D/-/blob/master/"
    )


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_paginates_tree(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    source = KiCadSource()

    # Resistor_0603.STEP lives on page 2 -> both pages must be fetched.
    results = await source.search("resistor", limit=10)
    assert len(results) == 1
    assert results[0].id == urllib.parse.quote(
        "Package_Resistor.pretty/Resistor_0603.STEP", safe=""
    )
    assert results[0].source == SourceName.KICAD
    assert results[0].creator == "KiCad"
    assert results[0].license == "CC-BY-SA-4.0 with KiCad Libraries Exception"
    requests = httpx_mock.get_requests()
    assert len(requests) == 2
    assert str(requests[0].url) == KiCadSource.tree_page_url(1)
    assert str(requests[1].url) == KiCadSource.tree_page_url(2)


@pytest.mark.asyncio
async def test_search_stops_on_empty_page(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, [])
    # Must not ask for page 3.
    results = await KiCadSource().search("sot-23", limit=10)
    assert len(results) == 1  # only the page-1 .step; page 2 was empty
    assert len(httpx_mock.get_requests()) == 2


@pytest.mark.asyncio
async def test_search_filters_case_and_extension(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    source = KiCadSource()

    results = await source.search("SOT-23", limit=10)
    paths = sorted(urllib.parse.unquote(r.id) for r in results)
    assert paths == [
        "Package_TO_SOT_SMD.pretty/SOT-23.step",
        "Package_TO_SOT_SMD.pretty/SOT-23.stp",
        "Package_TO_SOT_SMD.pretty/SOT-23.wrl",
    ]
    # .kicad_mod, .png and tree entries are excluded.
    assert all(not r.id.endswith(".kicad_mod") for r in results)

    # Case-insensitive match on uppercase extension.
    upper = await source.search("RESISTOR_0603", limit=10)
    assert len(upper) == 1

    # Non-3D extension never matches.
    assert await source.search("SOT-23.kicad_mod", limit=10) == []
    assert await source.search("other.png", limit=10) == []


@pytest.mark.asyncio
async def test_search_respects_limit(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    results = await KiCadSource().search("SOT-23", limit=2)
    assert len(results) == 2


@pytest.mark.asyncio
async def test_search_no_match_returns_empty(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    assert await KiCadSource().search("nonexistent", limit=10) == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock, caplog):
    _add_tree_page(httpx_mock, 1, [], status_code=404)
    with caplog.at_level(logging.WARNING, logger="stlhunt.sources.kicad"):
        results = await KiCadSource().search("sot-23", limit=10)
    assert results == []
    assert "KiCad search failed" in caplog.text


# ---------------------------------------------------------------------------
# Detail / get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_related_files_and_urls(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    source = KiCadSource()
    raw_path = "Package_TO_SOT_SMD.pretty/SOT-23.step"
    model = await source.get(urllib.parse.quote(raw_path, safe=""))

    assert isinstance(model, ModelDetail)
    assert model.source == SourceName.KICAD
    assert model.id == urllib.parse.quote(raw_path, safe="")
    assert model.title == "SOT 23"
    assert model.creator == "KiCad"
    assert model.license == "CC-BY-SA-4.0 with KiCad Libraries Exception"
    assert model.url == source.page_base + "Package_TO_SOT_SMD.pretty/SOT-23.step"
    assert model.images == []

    by_name = {f.name: f for f in model.files}
    assert set(by_name) == {"SOT-23.step", "SOT-23.stp", "SOT-23.wrl"}
    assert "SOT-23.kicad_mod" not in by_name
    assert "other.png" not in by_name
    assert "Nested.step" not in by_name
    assert "SOIC-8.step" not in by_name

    assert by_name["SOT-23.step"].format == FileFormat.STEP
    assert by_name["SOT-23.stp"].format == FileFormat.STEP
    assert by_name["SOT-23.wrl"].format == FileFormat.OTHER
    assert all(f.size_bytes is None for f in model.files)
    assert by_name["SOT-23.step"].url == (
        "https://gitlab.com/kicad/libraries/kicad-packages3D/-/raw/master/"
        "Package_TO_SOT_SMD.pretty/SOT-23.step"
    )


@pytest.mark.asyncio
async def test_get_encodes_spaces_and_quotes(httpx_mock):
    tree = [
        _blob("Models With Spaces/My Part #1.step"),
        _blob("Models With Spaces/My Part #1.wrl"),
    ]
    _add_tree_page(httpx_mock, 1, tree)
    source = KiCadSource()
    raw_path = "Models With Spaces/My Part #1.step"
    model = await source.get(urllib.parse.quote(raw_path, safe=""))

    assert model.id == urllib.parse.quote(raw_path, safe="")
    assert " " not in model.url
    assert "#" not in model.url
    assert model.url.endswith("Models%20With%20Spaces/My%20Part%20%231.step")
    assert len(model.files) == 2
    urls = {f.name: f.url for f in model.files}
    assert urls["My Part #1.step"].endswith("Models%20With%20Spaces/My%20Part%20%231.step")
    assert urls["My Part #1.wrl"].endswith("Models%20With%20Spaces/My%20Part%20%231.wrl")


@pytest.mark.asyncio
async def test_get_top_level_model_has_no_directory_peers(httpx_mock):
    tree = [
        _blob("TopLevel.stp"),
        _blob("TopLevel.wrl"),
        _blob("OtherDir/TopLevel.step"),
    ]
    _add_tree_page(httpx_mock, 1, tree)
    model = await KiCadSource().get(urllib.parse.quote("TopLevel.stp", safe=""))
    names = [f.name for f in model.files]
    assert "TopLevel.stp" in names
    assert "TopLevel.wrl" in names
    assert "TopLevel.step" not in names


@pytest.mark.asyncio
async def test_get_missing_raises_value_error(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    source = KiCadSource()
    with pytest.raises(ValueError, match="kicad model not found:"):
        await source.get(urllib.parse.quote("Package_TO_SOT_SMD.pretty/NoSuch.step", safe=""))


# ---------------------------------------------------------------------------
# Caching
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cache_reused_across_instances_and_clear_cache(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)

    source = KiCadSource()
    tree1 = await source._get_tree()
    tree2 = await KiCadSource()._get_tree()
    assert tree1 is tree2
    assert len(httpx_mock.get_requests()) == 2

    KiCadSource.clear_cache()
    tree3 = await source._get_tree()
    assert len(httpx_mock.get_requests()) == 4
    assert tree3 is not tree1


@pytest.mark.asyncio
async def test_cache_refreshes_after_ttl(httpx_mock):
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    _add_tree_page(httpx_mock, 1, PAGE1)
    _add_tree_page(httpx_mock, 2, PAGE2)
    source = KiCadSource()
    await source._get_tree()

    tree = _TREE_CACHES[KiCadSource][1]
    _TREE_CACHES[KiCadSource] = (time.time() - 1e6, tree)

    await source._get_tree()
    assert len(httpx_mock.get_requests()) == 4


def test_clear_cache_clears_subclass_entries():
    class SubKiCad(KiCadSource):
        pass

    _TREE_CACHES[KiCadSource] = (time.time(), [])
    _TREE_CACHES[SubKiCad] = (time.time(), [])
    KiCadSource.clear_cache()
    assert KiCadSource not in _TREE_CACHES
    assert SubKiCad not in _TREE_CACHES


@pytest.mark.asyncio
async def test_unexpected_tree_response_shape(httpx_mock):
    for _ in range(2):
        httpx_mock.add_response(
            url=KiCadSource.tree_page_url(1),
            method="GET",
            status_code=200,
            content=_json_bytes({"message": "oops"}),
            headers={"Content-Type": "application/json"},
        )
    source = KiCadSource()
    results = await source.search("anything", limit=10)
    assert results == []
    with pytest.raises(ValueError, match="unexpected GitLab tree response"):
        await source.get("TopLevel.stp")
