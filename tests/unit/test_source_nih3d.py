"""Unit tests for stlhunt.sources.nih3d."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.nih3d import (
    NIH3DSource,
    _detect_format_from_api,
    _matches_query,
    _normalize_id,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


# ---------------------------------------------------------------------------
# Realistic API fixture: entry 21858
# ---------------------------------------------------------------------------

NIH_ENTRY_21858 = {
    "entryId": 21858,
    "threedpxId": "3DPX-021858",
    "category": "Biomacromolecules",
    "collections": ["The NIAID 3D Allergy Collection"],
    "keywords": ["T-CELL", "celiac disease"],
    "submissions": [
        {
            "submissionId": 29574,
            "submissionStatus": "Published",
            "metadata": {
                "title": "Mechanisms Behind Celiac Disease",
                "license": "CC-BY",
                "description": "Structural model of celiac T-cell interaction.",
                "author": "Dr. Jane Smith",
            },
            "inputFiles": [
                {
                    "fileId": 763995,
                    "s3Location": "https://3d.nih.gov/api/files/763995",
                    "name": "celiac.stl",
                    "fileFormat": "STL",
                    "fileSize": 35846530,
                }
            ],
            "workflowRuns": [
                {
                    "outputFiles": [
                        {
                            "fileId": 764013,
                            "s3Location": "https://persist-3d-media.s3.amazonaws.com/764013/output.stl",
                            "fileFormat": "STL",
                            "name": "output.stl",
                        },
                        {
                            "fileId": 764014,
                            "s3Location": "https://3d.nih.gov/api/files/764014",
                            "fileFormat": "PNG",
                            "name": "thumbnail.png",
                        },
                    ]
                }
            ],
        }
    ],
}

# Minimal entry with no optional fields
NIH_ENTRY_MINIMAL = {
    "entryId": 100,
    "threedpxId": "3DPX-000100",
    "category": "Medical Devices",
    "collections": [],
    "keywords": [],
    "submissions": [
        {
            "submissionId": 1,
            "submissionStatus": "Published",
            "metadata": {
                "title": "Simple Implant",
            },
            "inputFiles": [],
            "workflowRuns": [],
        }
    ],
}


# ---------------------------------------------------------------------------
# _normalize_id
# ---------------------------------------------------------------------------


def test_normalize_id_with_prefix():
    assert _normalize_id("3DPX-021858") == 21858


def test_normalize_id_integer_string():
    assert _normalize_id("21858") == 21858


def test_normalize_id_leading_zeros():
    assert _normalize_id("3DPX-000100") == 100


def test_normalize_id_invalid():
    with pytest.raises(ValueError, match="Invalid NIH 3D model ID"):
        _normalize_id("not-a-number")


# ---------------------------------------------------------------------------
# _detect_format_from_api
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "fmt_str, expected",
    [
        ("STL", FileFormat.STL),
        ("stl", FileFormat.STL),
        ("OBJ", FileFormat.OBJ),
        ("PLY", FileFormat.PLY),
        ("3MF", FileFormat.THREE_MF),
        ("STEP", FileFormat.STEP),
        ("PNG", FileFormat.OTHER),
        ("", FileFormat.OTHER),
    ],
)
def test_detect_format_from_api(fmt_str: str, expected: FileFormat):
    assert _detect_format_from_api(fmt_str) == expected


# ---------------------------------------------------------------------------
# _matches_query
# ---------------------------------------------------------------------------


def test_matches_query_title():
    assert _matches_query(NIH_ENTRY_21858, "celiac") is True


def test_matches_query_keyword():
    assert _matches_query(NIH_ENTRY_21858, "t-cell") is True


def test_matches_query_category():
    assert _matches_query(NIH_ENTRY_21858, "biomacromolecule") is True


def test_matches_query_case_insensitive():
    assert _matches_query(NIH_ENTRY_21858, "CELIAC DISEASE") is True


def test_matches_query_no_match():
    assert _matches_query(NIH_ENTRY_21858, "rocket ship") is False


def test_matches_query_no_substring_false_positive():
    """'mount' must not match 'amount' inside a description."""
    entry = {
        "entryId": 24014,
        "threedpxId": "3DPX-024014",
        "category": "Devices and Hardware",
        "keywords": ["holder"],
        "collections": [],
        "submissions": [
            {
                "metadata": {
                    "title": "Kashi 2.2mL square well side holder",
                    "description": "This design helps increase the amount of surface area.",
                    "license": "CC-BY",
                }
            }
        ],
    }
    assert _matches_query(entry, "mount") is False
    assert _matches_query(entry, "amount") is True


def test_matches_query_whole_word_and_plural():
    entry = {
        "entryId": 1,
        "category": "Devices and Hardware",
        "keywords": [],
        "collections": [],
        "submissions": [
            {
                "metadata": {
                    "title": "Wall Mount Bracket",
                    "description": "Mounts on any wall.",
                }
            }
        ],
    }
    assert _matches_query(entry, "mount") is True
    # Partial words are not matched.
    assert _matches_query(entry, "mou") is False
    assert _matches_query(entry, "mounting") is False
    # Multiple terms are AND-ed.
    assert _matches_query(entry, "wall mount") is True
    assert _matches_query(entry, "wall shelf") is False


def test_matches_query_empty_query_is_false():
    assert _matches_query(NIH_ENTRY_21858, "") is False
    assert _matches_query(NIH_ENTRY_21858, "   ") is False


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true():
    """NIH 3D is fully public — is_available always returns True."""
    source = NIH3DSource()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# get — success with "3DPX-021858"
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_by_prefixed_id(httpx_mock):
    """get('3DPX-021858') fetches /api/entries/21858 and maps to ModelDetail."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("3DPX-021858")

    assert model.id == "21858"
    assert model.source == SourceName.NIH3D
    assert model.title == "Mechanisms Behind Celiac Disease"
    assert model.description == "Structural model of celiac T-cell interaction."
    assert model.url == "https://3d.nih.gov/entries/3DPX-021858"
    assert model.license == "CC-BY"
    assert model.creator == "Dr. Jane Smith"
    assert "T-CELL" in model.tags
    assert "celiac disease" in model.tags
    assert "Biomacromolecules" in model.tags
    assert "The NIAID 3D Allergy Collection" in model.tags


@pytest.mark.asyncio
async def test_get_by_integer_string(httpx_mock):
    """get('21858') also works (no prefix)."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("21858")

    assert model.id == "21858"
    assert model.title == "Mechanisms Behind Celiac Disease"


# ---------------------------------------------------------------------------
# get — file format detection
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_stl_file_from_input_files(httpx_mock):
    """get() extracts STL files from inputFiles with correct metadata."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("3DPX-021858")

    # Should have inputFiles STL + workflowRuns STL (two distinct 3D files)
    stl_files = [f for f in model.files if f.format == FileFormat.STL]
    assert len(stl_files) >= 1

    first_stl = stl_files[0]
    assert first_stl.name == "celiac.stl"
    assert first_stl.url == "https://3d.nih.gov/api/files/763995"
    assert first_stl.size_bytes == 35846530
    assert first_stl.format == FileFormat.STL


@pytest.mark.asyncio
async def test_get_png_not_in_files_but_in_images(httpx_mock):
    """PNG output files appear in images, not in files list."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("3DPX-021858")

    # PNG should be in images, not in files
    file_urls = [f.url for f in model.files]
    assert "https://3d.nih.gov/api/files/764014" not in file_urls
    assert "https://3d.nih.gov/api/files/764014" in model.images


@pytest.mark.asyncio
async def test_get_thumbnail_from_workflow_outputs(httpx_mock):
    """thumbnail_url is taken from the first PNG in workflowRuns outputFiles."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("3DPX-021858")

    assert model.thumbnail_url == "https://3d.nih.gov/api/files/764014"


# ---------------------------------------------------------------------------
# get — 404 raises ValueError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_404_raises_value_error(httpx_mock):
    """get() raises ValueError when the entry is not found."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/99999",
        method="GET",
        status_code=404,
        content=b"Not Found",
    )

    source = NIH3DSource()
    with pytest.raises(ValueError, match="NIH 3D entry not found"):
        await source.get("99999")


# ---------------------------------------------------------------------------
# get — minimal entry (no optional fields)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_minimal_entry(httpx_mock):
    """get() gracefully handles entries with no files, images, or optional metadata."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/100",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_MINIMAL),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("100")

    assert model.id == "100"
    assert model.title == "Simple Implant"
    assert model.creator is None
    assert model.license is None
    assert model.thumbnail_url is None
    assert model.files == []
    assert model.images == []
    assert "Medical Devices" in model.tags


# ---------------------------------------------------------------------------
# search — filters by keyword
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_filters_by_keyword():
    """search() returns only entries matching the query term."""
    matching_entry = NIH_ENTRY_21858  # contains "celiac"
    non_matching_entry = {
        **NIH_ENTRY_MINIMAL,
        "entryId": 200,
        "threedpxId": "3DPX-000200",
    }

    source = NIH3DSource()

    # Patch _fetch_entry to return our controlled data
    async def fake_fetch(entry_id: int):
        if entry_id == 21858:
            return matching_entry
        if entry_id == 200:
            return non_matching_entry
        return None

    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        # We need to control which IDs are scanned; patch MAX_ID via module constant
        with (
            patch("stlhunt.sources.nih3d.MAX_ID", 21858),
            patch("stlhunt.sources.nih3d._SEARCH_SCAN_COUNT", 2),
            patch("stlhunt.sources.nih3d._BATCH_SIZE", 2),
        ):
            results = await source.search("celiac", limit=5)

    assert len(results) == 1
    assert results[0].title == "Mechanisms Behind Celiac Disease"
    assert results[0].source == SourceName.NIH3D


@pytest.mark.asyncio
async def test_search_returns_empty_when_no_match():
    """search() returns an empty list when no entries match the query."""
    source = NIH3DSource()

    async def fake_fetch(entry_id: int):
        return NIH_ENTRY_MINIMAL  # title: "Simple Implant", category: "Medical Devices"

    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        with (
            patch("stlhunt.sources.nih3d.MAX_ID", 100),
            patch("stlhunt.sources.nih3d._SEARCH_SCAN_COUNT", 2),
            patch("stlhunt.sources.nih3d._BATCH_SIZE", 2),
        ):
            results = await source.search("laser cannon", limit=5)

    assert results == []


@pytest.mark.asyncio
async def test_search_respects_limit():
    """search() stops after collecting `limit` results."""
    source = NIH3DSource()

    async def fake_fetch(entry_id: int):
        # All entries match "celiac" via our fixture
        entry = dict(NIH_ENTRY_21858)
        entry["entryId"] = entry_id
        entry["threedpxId"] = f"3DPX-{entry_id:06d}"
        return entry

    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        with (
            patch("stlhunt.sources.nih3d.MAX_ID", 25000),
            patch("stlhunt.sources.nih3d._SEARCH_SCAN_COUNT", 200),
            patch("stlhunt.sources.nih3d._BATCH_SIZE", 20),
        ):
            results = await source.search("celiac", limit=3)

    assert len(results) == 3


@pytest.mark.asyncio
async def test_search_skips_none_entries():
    """search() skips None results from _fetch_entry (sparse IDs, 404s)."""
    source = NIH3DSource()

    call_count = 0

    async def fake_fetch(entry_id: int):
        nonlocal call_count
        call_count += 1
        if entry_id % 2 == 0:
            return None  # simulate 404
        entry = dict(NIH_ENTRY_21858)
        entry["entryId"] = entry_id
        entry["threedpxId"] = f"3DPX-{entry_id:06d}"
        return entry

    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        with (
            patch("stlhunt.sources.nih3d.MAX_ID", 10),
            patch("stlhunt.sources.nih3d._SEARCH_SCAN_COUNT", 10),
            patch("stlhunt.sources.nih3d._BATCH_SIZE", 10),
        ):
            results = await source.search("celiac", limit=10)

    # Only odd IDs return entries, all match celiac
    assert all(r.source == SourceName.NIH3D for r in results)
    assert len(results) > 0


@pytest.mark.asyncio
async def test_search_scans_from_current_max_id_without_extra_404s():
    """Default search starts at MAX_ID and scans exactly _SEARCH_SCAN_COUNT ids."""
    import stlhunt.sources.nih3d as nih3d

    source = NIH3DSource()
    requested: list[int] = []

    async def fake_fetch(entry_id: int):
        requested.append(entry_id)
        return None

    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        results = await source.search("mount", limit=5)

    assert results == []
    assert len(requested) == nih3d._SEARCH_SCAN_COUNT
    assert max(requested) == nih3d.MAX_ID
    assert min(requested) == max(1, nih3d.MAX_ID - nih3d._SEARCH_SCAN_COUNT + 1)
    assert nih3d.MAX_ID == 24014
    assert 24200 not in requested


@pytest.mark.asyncio
async def test_search_max_id_env_override(monkeypatch):
    import stlhunt.sources.nih3d as nih3d

    source = NIH3DSource()
    requested: list[int] = []

    async def fake_fetch(entry_id: int):
        requested.append(entry_id)
        return None

    monkeypatch.setenv("STLHUNT_NIH3D_MAX_ID", "25000")
    with patch.object(source, "_fetch_entry", side_effect=fake_fetch):
        with patch.object(nih3d, "_SEARCH_SCAN_COUNT", 2):
            with patch.object(nih3d, "_BATCH_SIZE", 2):
                results = await source.search("mount", limit=5)

    assert results == []
    assert requested == [25000, 24999]


@pytest.mark.asyncio
async def test_fetch_entry_malformed_json_returns_none(httpx_mock):
    """A non-JSON 200 response is treated like a missing entry, not a crash."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/12345",
        method="GET",
        status_code=200,
        content=b"<html>oops</html>",
        headers={"Content-Type": "text/html"},
    )

    source = NIH3DSource()
    assert await source._fetch_entry(12345) is None


# ---------------------------------------------------------------------------
# _fetch_entry — returns None on 404
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_fetch_entry_returns_none_on_404(httpx_mock):
    """_fetch_entry returns None when the entry doesn't exist."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/99999",
        method="GET",
        status_code=404,
        content=b"Not Found",
    )

    source = NIH3DSource()
    result = await source._fetch_entry(99999)
    assert result is None


@pytest.mark.asyncio
async def test_fetch_entry_returns_data_on_success(httpx_mock):
    """_fetch_entry returns the parsed JSON dict on success."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    result = await source._fetch_entry(21858)
    assert result is not None
    assert result["entryId"] == 21858


# ---------------------------------------------------------------------------
# source_id helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_model_detail_source_id(httpx_mock):
    """ModelDetail.source_id() returns 'nih3d:<id>'."""
    httpx_mock.add_response(
        url="https://3d.nih.gov/api/entries/21858",
        method="GET",
        status_code=200,
        content=_json_bytes(NIH_ENTRY_21858),
        headers={"Content-Type": "application/json"},
    )

    source = NIH3DSource()
    model = await source.get("3DPX-021858")
    assert model.source_id() == "nih3d:21858"
