"""Unit tests for the CGTrader source adapter."""

from __future__ import annotations

import json

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.cgtrader import CGTraderSource, _format_from_ext, _format_from_filename

# ---------------------------------------------------------------------------
# Helpers / sample data
# ---------------------------------------------------------------------------


def _json_bytes(data: dict | list) -> bytes:
    return json.dumps(data).encode()


def _search_response() -> dict:
    return {
        "total": 2,
        "models": [
            {
                "id": 1234,
                "type": "printable",
                "title": "Cool Vase",
                "downloadable": True,
                "prices": {"download": 0.0},
                "license": "royalty_free",
                "availableFileExtensions": ["stl", "obj"],
                "thumbnails": ["https://img-new.cgtrader.com/vase_thumb.jpg"],
                "author_name": "creator123",
                "url": "https://www.cgtrader.com/free-3d-print-models/cool-vase",
            },
            {
                "id": 5678,
                "type": "printable",
                "title": "Robot Head",
                "downloadable": True,
                "prices": {"download": 0.0},
                "license": "royalty_free",
                "availableFileExtensions": ["stl"],
                "thumbnails": [],
                "author_name": "maker99",
                "url": "https://www.cgtrader.com/free-3d-print-models/robot-head",
            },
        ],
    }


def _model_detail_response() -> dict:
    return {
        "id": 1234,
        "type": "printable",
        "title": "Cool Vase",
        "description": "A decorative vase for 3D printing.",
        "downloadable": True,
        "prices": {"download": 0.0},
        "license": "royalty_free",
        "availableFileExtensions": ["stl", "obj"],
        "thumbnails": [
            "https://img-new.cgtrader.com/vase_thumb.jpg",
            "https://img-new.cgtrader.com/vase_side.jpg",
        ],
        "author_name": "creator123",
        "url": "https://www.cgtrader.com/free-3d-print-models/cool-vase",
    }


def _files_response() -> dict:
    return {
        "files": [
            {
                "id": 101,
                "name": "cool_vase.stl",
                "download_url": "https://files.cgtrader.com/cool_vase.stl",
                "size_bytes": 204800,
            },
            {
                "id": 102,
                "name": "cool_vase.obj",
                "download_url": "https://files.cgtrader.com/cool_vase.obj",
                "size_bytes": 51200,
            },
            {
                "id": 103,
                "name": "readme.txt",
                "download_url": "https://files.cgtrader.com/readme.txt",
                "size_bytes": 512,
            },
        ]
    }


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def source_with_token(monkeypatch):
    """Return a CGTraderSource with a fake token injected via config."""
    monkeypatch.setenv("STLHUNT_CGTRADER_API_TOKEN", "fake-token-abc123")
    from stlhunt import config as cfg_mod

    cfg_mod._config_instance = None
    src = CGTraderSource()
    yield src
    cfg_mod._config_instance = None


@pytest.fixture
def source_no_token(monkeypatch):
    """Return a CGTraderSource with no token configured."""
    monkeypatch.delenv("STLHUNT_CGTRADER_API_TOKEN", raising=False)
    from stlhunt import config as cfg_mod

    cfg_mod._config_instance = None
    src = CGTraderSource()
    yield src
    cfg_mod._config_instance = None


# ---------------------------------------------------------------------------
# _format_from_ext and _format_from_filename helpers
# ---------------------------------------------------------------------------


def test_format_from_ext_stl():
    assert _format_from_ext("stl") == FileFormat.STL


def test_format_from_ext_obj():
    assert _format_from_ext("obj") == FileFormat.OBJ


def test_format_from_ext_3mf():
    assert _format_from_ext("3mf") == FileFormat.THREE_MF


def test_format_from_ext_unknown():
    assert _format_from_ext("txt") == FileFormat.OTHER


def test_format_from_filename_stl():
    assert _format_from_filename("cool_vase.stl") == FileFormat.STL


def test_format_from_filename_obj():
    assert _format_from_filename("model.obj") == FileFormat.OBJ


def test_format_from_filename_unknown():
    assert _format_from_filename("readme.txt") == FileFormat.OTHER


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_false_when_no_token(source_no_token):
    """is_available() returns False when no API token is configured."""
    assert await source_no_token.is_available() is False


@pytest.mark.asyncio
async def test_is_available_true_when_token_set(source_with_token):
    """is_available() returns True when API token is configured."""
    assert await source_with_token.is_available() is True


# ---------------------------------------------------------------------------
# search — no token raises ValueError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_raises_when_no_token(source_no_token):
    """search() raises ValueError with a helpful message when no token is set."""
    with pytest.raises(ValueError, match="STLHUNT_CGTRADER_API_TOKEN"):
        await source_no_token.search("vase")


# ---------------------------------------------------------------------------
# search — success
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock, source_with_token):
    """search() maps the CGTrader response to SearchResult objects."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models?keywords=vase&product_type=printable&max_price=0&per_page=10&page=1&sort=best_match&extensions=stl%2Cobj%2C3mf",
        method="GET",
        status_code=200,
        content=_json_bytes(_search_response()),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("vase", limit=10)

    assert len(results) == 2
    first = results[0]
    assert first.id == "1234"
    assert first.source == SourceName.CGTRADER
    assert first.title == "Cool Vase"
    assert first.url == "https://www.cgtrader.com/free-3d-print-models/cool-vase"
    assert first.creator == "creator123"
    assert first.license == "royalty_free"
    assert first.thumbnail_url == "https://img-new.cgtrader.com/vase_thumb.jpg"
    # Extensions stored as tags
    assert "stl" in first.tags
    assert "obj" in first.tags


@pytest.mark.asyncio
async def test_search_no_thumbnail_when_empty(httpx_mock, source_with_token):
    """search() sets thumbnail_url to None when thumbnails array is empty."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models?keywords=vase&product_type=printable&max_price=0&per_page=10&page=1&sort=best_match&extensions=stl%2Cobj%2C3mf",
        method="GET",
        status_code=200,
        content=_json_bytes(_search_response()),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("vase", limit=10)

    # Second result has an empty thumbnails list
    assert results[1].thumbnail_url is None


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock, source_with_token):
    """search() returns [] when the API returns no models."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models?keywords=nonexistent&product_type=printable&max_price=0&per_page=10&page=1&sort=best_match&extensions=stl%2Cobj%2C3mf",
        method="GET",
        status_code=200,
        content=_json_bytes({"total": 0, "models": []}),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("nonexistent", limit=10)
    assert results == []


# ---------------------------------------------------------------------------
# search — 401 raises ValueError with helpful message
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_401_raises_value_error(httpx_mock, source_with_token):
    """search() raises ValueError with a helpful message on 401."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models?keywords=vase&product_type=printable&max_price=0&per_page=120&page=1&sort=best_match&extensions=stl%2Cobj%2C3mf",
        method="GET",
        status_code=401,
        content=b'{"error": "Unauthorized"}',
        headers={"Content-Type": "application/json"},
    )

    with pytest.raises(ValueError, match="STLHUNT_CGTRADER_API_TOKEN"):
        await source_with_token.search("vase")


# ---------------------------------------------------------------------------
# get — success with files
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock, source_with_token):
    """get() fetches model detail and assembles a ModelDetail with files."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234",
        method="GET",
        status_code=200,
        content=_json_bytes(_model_detail_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234/files",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    model = await source_with_token.get("1234")

    assert model.id == "1234"
    assert model.source == SourceName.CGTRADER
    assert model.title == "Cool Vase"
    assert model.description == "A decorative vase for 3D printing."
    assert model.url == "https://www.cgtrader.com/free-3d-print-models/cool-vase"
    assert model.creator == "creator123"
    assert model.license == "royalty_free"
    assert model.thumbnail_url == "https://img-new.cgtrader.com/vase_thumb.jpg"
    assert len(model.files) == 3


@pytest.mark.asyncio
async def test_get_file_formats(httpx_mock, source_with_token):
    """get() correctly assigns FileFormat based on file extension."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234",
        method="GET",
        status_code=200,
        content=_json_bytes(_model_detail_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234/files",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    model = await source_with_token.get("1234")

    formats = {f.name: f.format for f in model.files}
    assert formats["cool_vase.stl"] == FileFormat.STL
    assert formats["cool_vase.obj"] == FileFormat.OBJ
    assert formats["readme.txt"] == FileFormat.OTHER


@pytest.mark.asyncio
async def test_get_file_urls_and_sizes(httpx_mock, source_with_token):
    """get() records download URLs and size_bytes from the files response."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234",
        method="GET",
        status_code=200,
        content=_json_bytes(_model_detail_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234/files",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    model = await source_with_token.get("1234")

    stl_file = next(f for f in model.files if f.name == "cool_vase.stl")
    assert stl_file.url == "https://files.cgtrader.com/cool_vase.stl"
    assert stl_file.size_bytes == 204800


# ---------------------------------------------------------------------------
# get — images list populated from thumbnails
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_images_list(httpx_mock, source_with_token):
    """get() populates the images list from the thumbnails array."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234",
        method="GET",
        status_code=200,
        content=_json_bytes(_model_detail_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models/1234/files",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    model = await source_with_token.get("1234")

    assert "https://img-new.cgtrader.com/vase_thumb.jpg" in model.images
    assert "https://img-new.cgtrader.com/vase_side.jpg" in model.images


# ---------------------------------------------------------------------------
# get — raises ValueError when no token
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_raises_when_no_token(source_no_token):
    """get() raises ValueError with a helpful message when no token is set."""
    with pytest.raises(ValueError, match="STLHUNT_CGTRADER_API_TOKEN"):
        await source_no_token.get("1234")


# ---------------------------------------------------------------------------
# source_id helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_result_source_id(httpx_mock, source_with_token):
    """SearchResult.source_id() returns 'cgtrader:<id>'."""
    httpx_mock.add_response(
        url="https://api.cgtrader.com/v1/models?keywords=vase&product_type=printable&max_price=0&per_page=10&page=1&sort=best_match&extensions=stl%2Cobj%2C3mf",
        method="GET",
        status_code=200,
        content=_json_bytes(_search_response()),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("vase", limit=10)
    assert results[0].source_id() == "cgtrader:1234"
