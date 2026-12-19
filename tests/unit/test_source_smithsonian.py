"""Unit tests for stlhunt.sources.smithsonian."""

from __future__ import annotations

import json
import re
from unittest.mock import patch

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.smithsonian import (
    SmithsonianSource,
    _extract_uuid,
    _row_to_search_result,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


# ---------------------------------------------------------------------------
# Realistic API fixtures
# ---------------------------------------------------------------------------

# A typical search result row
SI_SEARCH_ROW = {
    "id": "3dp-1709242684445-1712962901015-0",
    "title": "Vela Pulsar Wind Nebula",
    "type": "3d_package",
    "url": "3d_package:414a42d3-7445-46c8-a57d-9418738ea167",
    "thumbnail": "https://ids.si.edu/ids/dynamic?id=NASM-vela-thumb",
    "unitCode": "NASM",
    "content": {
        "descriptiveNonRepeating": {
            "data_source": "Smithsonian National Air and Space Museum",
        },
        "indexedStructured": {
            "object_type": ["Nebula", "Astronomy"],
        },
        "freetext": {
            "notes": [
                {"label": "Description", "content": "A model of the Vela pulsar wind nebula."},
            ],
        },
    },
}

# A search result without optional fields
SI_SEARCH_ROW_MINIMAL = {
    "id": "3dp-minimal-id",
    "title": "",
    "type": "3d_package",
    "url": "3d_package:aaaabbbb-cccc-dddd-eeee-ffffaaaabbbb",
    "unitCode": "NMNH",
    "content": {},
}

# A full detail response wrapping a row
SI_DETAIL_RESPONSE = {
    "status": 200,
    "response": {
        "row": [
            {
                "id": "3dp-1709242684445-1712962901015-0",
                "title": "Vela Pulsar Wind Nebula",
                "type": "3d_package",
                "url": "3d_package:414a42d3-7445-46c8-a57d-9418738ea167",
                "thumbnail": "https://ids.si.edu/ids/dynamic?id=NASM-vela-thumb",
                "unitCode": "NASM",
                "content": {
                    "descriptiveNonRepeating": {
                        "data_source": "Smithsonian National Air and Space Museum",
                        "online_media": {
                            "media": [
                                {
                                    "thumbnail": "https://ids.si.edu/ids/dynamic?id=NASM-vela-img1",
                                    "content": "https://ids.si.edu/ids/dynamic?id=NASM-vela-img1-full",
                                }
                            ]
                        },
                    },
                    "indexedStructured": {
                        "object_type": ["Nebula", "Astronomy"],
                    },
                    "freetext": {
                        "notes": [
                            {
                                "label": "Description",
                                "content": "A model of the Vela pulsar wind nebula.",
                            }
                        ],
                        "physicalDescription": [
                            {"label": "File", "content": "vela_model.zip"},
                        ],
                    },
                },
            }
        ]
    },
}

# Smithsonian search API response wrapping rows
SI_SEARCH_RESPONSE = {
    "status": 200,
    "response": {
        "rowCount": 1,
        "rows": [SI_SEARCH_ROW],
    },
}


# ---------------------------------------------------------------------------
# _extract_uuid
# ---------------------------------------------------------------------------


def test_extract_uuid_standard():
    uuid = _extract_uuid("3d_package:414a42d3-7445-46c8-a57d-9418738ea167")
    assert uuid == "414a42d3-7445-46c8-a57d-9418738ea167"


def test_extract_uuid_wrong_prefix():
    assert _extract_uuid("package:414a42d3-7445-46c8-a57d-9418738ea167") is None


def test_extract_uuid_empty():
    assert _extract_uuid("") is None


# ---------------------------------------------------------------------------
# _row_to_search_result
# ---------------------------------------------------------------------------


def test_row_to_search_result_full_fields():
    result = _row_to_search_result(SI_SEARCH_ROW)

    assert result.id == "3dp-1709242684445-1712962901015-0"
    assert result.source == SourceName.SMITHSONIAN
    assert result.title == "Vela Pulsar Wind Nebula"
    assert result.thumbnail_url == "https://ids.si.edu/ids/dynamic?id=NASM-vela-thumb"
    assert result.creator == "Smithsonian National Air and Space Museum"
    assert "Nebula" in result.tags
    assert "Astronomy" in result.tags
    assert result.description == "A model of the Vela pulsar wind nebula."
    # URL should use the UUID from the url field
    assert "414a42d3-7445-46c8-a57d-9418738ea167" in result.url


def test_row_to_search_result_url_uses_uuid():
    result = _row_to_search_result(SI_SEARCH_ROW)
    assert result.url == "https://3d.si.edu/object/3d/414a42d3-7445-46c8-a57d-9418738ea167"


def test_row_to_search_result_minimal():
    """Rows with empty title and no content still produce a valid SearchResult."""
    result = _row_to_search_result(SI_SEARCH_ROW_MINIMAL)

    assert result.id == "3dp-minimal-id"
    assert result.source == SourceName.SMITHSONIAN
    # Empty title falls back to id
    assert result.title == "3dp-minimal-id"
    assert result.thumbnail_url is None
    assert result.tags == []
    assert result.description is None
    # Creator falls back to unitCode when data_source is absent
    assert result.creator == "NMNH"


def test_row_creator_falls_back_to_unitcode():
    row = {
        "id": "test-id",
        "title": "Test",
        "url": "3d_package:00000000-0000-0000-0000-000000000000",
        "unitCode": "HMSG",
        "content": {
            "descriptiveNonRepeating": {},
        },
    }
    result = _row_to_search_result(row)
    assert result.creator == "HMSG"


# ---------------------------------------------------------------------------
# is_available — always True with DEMO_KEY
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_true():
    """SmithsonianSource is always available — DEMO_KEY requires no registration."""
    source = SmithsonianSource()
    assert await source.is_available() is True


@pytest.mark.asyncio
async def test_is_available_true_with_custom_key():
    """is_available still returns True when a custom API key is configured."""
    with patch("stlhunt.sources.smithsonian.get_config") as mock_cfg:
        mock_cfg.return_value.smithsonian_api_key = "custom-key-123"
        source = SmithsonianSource()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search — correct API params and response mapping
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_builds_correct_params(httpx_mock):
    """search() sends q, fq[], api_key, and rows to the search endpoint."""
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/search"),
        method="GET",
        status_code=200,
        content=_json_bytes(SI_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    results = await source.search("nebula", limit=5)

    # Verify request was made (httpx_mock intercepted it)
    assert len(results) == 1

    request = httpx_mock.get_requests()[0]
    query = str(request.url)
    assert "q=nebula" in query
    assert "api_key=DEMO_KEY" in query
    assert "rows=5" in query
    assert "fq%5B%5D=type%3A3d_package" in query or "fq[]=type:3d_package" in query


@pytest.mark.asyncio
async def test_search_maps_response_to_search_results(httpx_mock):
    """search() correctly maps API rows to SearchResult objects."""
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/search"),
        method="GET",
        status_code=200,
        content=_json_bytes(SI_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    results = await source.search("nebula", limit=10)

    assert len(results) == 1
    r = results[0]
    assert r.id == "3dp-1709242684445-1712962901015-0"
    assert r.source == SourceName.SMITHSONIAN
    assert r.title == "Vela Pulsar Wind Nebula"
    assert r.thumbnail_url == "https://ids.si.edu/ids/dynamic?id=NASM-vela-thumb"
    assert r.creator == "Smithsonian National Air and Space Museum"
    assert "Nebula" in r.tags


@pytest.mark.asyncio
async def test_search_empty_response(httpx_mock):
    """search() returns empty list when API returns no rows."""
    empty_response = {"status": 200, "response": {"rowCount": 0, "rows": []}}
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/search"),
        method="GET",
        status_code=200,
        content=_json_bytes(empty_response),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    results = await source.search("xyzzy impossible", limit=5)
    assert results == []


@pytest.mark.asyncio
async def test_search_uses_custom_api_key(httpx_mock):
    """search() uses the configured API key, not DEMO_KEY."""
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/search"),
        method="GET",
        status_code=200,
        content=_json_bytes({"status": 200, "response": {"rows": []}}),
        headers={"Content-Type": "application/json"},
    )

    with patch("stlhunt.sources.smithsonian.get_config") as mock_cfg:
        mock_cfg.return_value.smithsonian_api_key = "MY-CUSTOM-KEY"
        source = SmithsonianSource()

    await source.search("test", limit=1)

    request = httpx_mock.get_requests()[0]
    assert "api_key=MY-CUSTOM-KEY" in str(request.url)


# ---------------------------------------------------------------------------
# get() — constructs correct download URLs
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock):
    """get() maps a detail API response to a ModelDetail."""
    item_id = "3dp-1709242684445-1712962901015-0"
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/content/"),
        method="GET",
        status_code=200,
        content=_json_bytes(SI_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    model = await source.get(item_id)

    assert model.id == item_id
    assert model.source == SourceName.SMITHSONIAN
    assert model.title == "Vela Pulsar Wind Nebula"
    assert model.creator == "Smithsonian National Air and Space Museum"
    assert model.url == "https://3d.si.edu/object/3d/414a42d3-7445-46c8-a57d-9418738ea167"
    assert "Nebula" in model.tags


@pytest.mark.asyncio
async def test_get_constructs_download_url_from_uuid(httpx_mock):
    """get() constructs SourceFile download URLs using the 3d-api.si.edu CDN."""
    item_id = "3dp-1709242684445-1712962901015-0"
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/content/"),
        method="GET",
        status_code=200,
        content=_json_bytes(SI_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    model = await source.get(item_id)

    # The physicalDescription field named "vela_model.zip"
    assert len(model.files) == 1
    f = model.files[0]
    assert f.name == "vela_model.zip"
    assert f.url == (
        "https://3d-api.si.edu/content/document/"
        "3d_package:414a42d3-7445-46c8-a57d-9418738ea167/resources/vela_model.zip"
    )
    assert f.format == FileFormat.OTHER  # .zip maps to OTHER


@pytest.mark.asyncio
async def test_get_collects_images_from_online_media(httpx_mock):
    """get() collects image URLs from online_media into ModelDetail.images."""
    item_id = "3dp-1709242684445-1712962901015-0"
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/content/"),
        method="GET",
        status_code=200,
        content=_json_bytes(SI_DETAIL_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    model = await source.get(item_id)

    assert len(model.images) >= 1
    assert "NASM-vela-img1" in model.images[0]


@pytest.mark.asyncio
async def test_get_raises_on_empty_row(httpx_mock):
    """get() raises ValueError when the API returns an empty row list."""
    item_id = "3dp-nonexistent"
    empty_response = {"status": 200, "response": {"row": []}}
    httpx_mock.add_response(
        url=re.compile(r"https://api\.si\.edu/openaccess/api/v1\.0/content/"),
        method="GET",
        status_code=200,
        content=_json_bytes(empty_response),
        headers={"Content-Type": "application/json"},
    )

    source = SmithsonianSource()
    with pytest.raises(ValueError, match="Smithsonian item not found"):
        await source.get(item_id)


# ---------------------------------------------------------------------------
# Thumbnail URL extraction
# ---------------------------------------------------------------------------


def test_thumbnail_url_extracted_from_search_row():
    """thumbnail_url is correctly extracted from the top-level thumbnail field."""
    result = _row_to_search_result(SI_SEARCH_ROW)
    assert result.thumbnail_url == "https://ids.si.edu/ids/dynamic?id=NASM-vela-thumb"


def test_thumbnail_url_is_none_when_absent():
    """thumbnail_url is None when the thumbnail field is missing from the row."""
    row = {
        "id": "test-no-thumb",
        "title": "No thumbnail",
        "url": "3d_package:00000000-0000-0000-0000-000000000001",
        "content": {},
    }
    result = _row_to_search_result(row)
    assert result.thumbnail_url is None


def test_row_thumbnail_falls_back_to_online_media():
    """Search rows without top-level thumbnail use online_media thumbnails."""
    row = {
        "id": "ld1-test",
        "title": "Apollo Subjects",
        "type": "3d_package",
        "url": "3d_package:414a42d3-7445-46c8-a57d-9418738ea167",
        "unitCode": "CHSDM",
        "content": {
            "descriptiveNonRepeating": {
                "online_media": {
                    "media": [
                        {
                            "thumbnail": "https://ids.si.edu/ids/deliveryService?id=thumb",
                            "content": "https://ids.si.edu/ids/deliveryService?id=full",
                        }
                    ]
                }
            }
        },
    }
    result = _row_to_search_result(row)
    assert result.thumbnail_url == "https://ids.si.edu/ids/deliveryService?id=thumb"
