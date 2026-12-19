"""Unit tests for stlhunt.sources.myminifactory."""

from __future__ import annotations

import json

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.myminifactory import MyMiniFactorySource, _detect_format

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


MMF_SEARCH_RESPONSE = {
    "items": [
        {
            "id": 12345,
            "name": "Cool Robot",
            "description": "A very cool robot model",
            "url": "https://www.myminifactory.com/object/12345",
            "creator": {"username": "maker42"},
            "likes_count": 99,
            "views_count": 500,
            "images": [{"thumbnail": {"url": "https://cdn.myminifactory.com/thumb1.jpg"}}],
            "tags": [{"name": "robot"}, {"name": "sci-fi"}],
        }
    ]
}

MMF_OBJECT_RESPONSE = {
    "id": 12345,
    "name": "Cool Robot",
    "description": "A very cool robot model",
    "url": "https://www.myminifactory.com/object/12345",
    "creator": {"username": "maker42"},
    "likes_count": 99,
    "views_count": 500,
    "images": [
        {"thumbnail": {"url": "https://cdn.myminifactory.com/thumb1.jpg"}},
        {"thumbnail": {"url": "https://cdn.myminifactory.com/thumb2.jpg"}},
    ],
    "tags": [{"name": "robot"}, {"name": "sci-fi"}],
    "files": [
        {
            "filename": "robot_body.stl",
            "download_url": "https://cdn.myminifactory.com/files/robot_body.stl",
            "size": 1048576,
        },
        {
            "filename": "robot_head.3mf",
            "download_url": "https://cdn.myminifactory.com/files/robot_head.3mf",
            "size": 204800,
        },
        {
            "filename": "readme.txt",
            "download_url": "https://cdn.myminifactory.com/files/readme.txt",
            "size": 512,
        },
    ],
}


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_returns_false_when_no_key(monkeypatch):
    """is_available returns False when mmf_api_key is None."""
    from stlhunt import config as cfg_mod

    cfg_mod._config_instance = None
    monkeypatch.delenv("STLHUNT_MMF_API_KEY", raising=False)

    source = MyMiniFactorySource()
    source.api_key = None
    assert await source.is_available() is False


@pytest.mark.asyncio
async def test_is_available_returns_true_when_key_present(monkeypatch):
    """is_available returns True when mmf_api_key is set."""
    source = MyMiniFactorySource()
    source.api_key = "test-key-123"
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search raises ValueError when no key
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_raises_when_no_key():
    """search raises ValueError with a helpful message when api_key is None."""
    source = MyMiniFactorySource()
    source.api_key = None

    with pytest.raises(ValueError, match="STLHUNT_MMF_API_KEY not configured"):
        await source.search("robot")


# ---------------------------------------------------------------------------
# search with mock HTTP response
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock):
    """search parses MyMiniFactory API response into SearchResult objects."""
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/search?q=robot&key=test-key&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(MMF_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    results = await source.search("robot", limit=10)

    assert len(results) == 1
    r = results[0]
    assert r.id == "12345"
    assert r.source == SourceName.MYMINIFACTORY
    assert r.title == "Cool Robot"
    assert r.description == "A very cool robot model"
    assert r.url == "https://www.myminifactory.com/object/12345"
    assert r.thumbnail_url == "https://cdn.myminifactory.com/thumb1.jpg"
    assert r.creator == "maker42"
    assert r.likes == 99
    assert r.downloads == 500
    assert r.tags == ["robot", "sci-fi"]


@pytest.mark.asyncio
async def test_search_empty_items(httpx_mock):
    """search returns empty list when API returns no items."""
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/search?q=nothing&key=test-key&per_page=5&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes({"items": []}),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    results = await source.search("nothing", limit=5)
    assert results == []


@pytest.mark.asyncio
async def test_search_missing_optional_fields(httpx_mock):
    """search handles missing optional fields gracefully."""
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/search?q=test&key=test-key&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(
            {
                "items": [
                    {
                        "id": 99,
                        "name": "Minimal",
                        "url": "https://www.myminifactory.com/object/99",
                        # No description, creator, images, tags, likes_count, views_count
                    }
                ]
            }
        ),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    results = await source.search("test", limit=10)
    assert len(results) == 1
    r = results[0]
    assert r.id == "99"
    assert r.title == "Minimal"
    assert r.description is None
    assert r.thumbnail_url is None
    assert r.creator is None
    assert r.likes == 0
    assert r.downloads == 0
    assert r.tags == []


# ---------------------------------------------------------------------------
# get with mock HTTP response
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock):
    """get parses MyMiniFactory object response into ModelDetail."""
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/objects/12345?key=test-key",
        method="GET",
        status_code=200,
        content=_json_bytes(MMF_OBJECT_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    model = await source.get("12345")

    assert model.id == "12345"
    assert model.source == SourceName.MYMINIFACTORY
    assert model.title == "Cool Robot"
    assert model.description == "A very cool robot model"
    assert model.url == "https://www.myminifactory.com/object/12345"
    assert model.thumbnail_url == "https://cdn.myminifactory.com/thumb1.jpg"
    assert model.creator == "maker42"
    assert model.likes == 99
    assert model.tags == ["robot", "sci-fi"]

    # Files
    assert len(model.files) == 3
    stl_file = model.files[0]
    assert stl_file.name == "robot_body.stl"
    assert stl_file.url == "https://cdn.myminifactory.com/files/robot_body.stl"
    assert stl_file.size_bytes == 1048576
    assert stl_file.format == FileFormat.STL

    tmf_file = model.files[1]
    assert tmf_file.name == "robot_head.3mf"
    assert tmf_file.format == FileFormat.THREE_MF

    txt_file = model.files[2]
    assert txt_file.name == "readme.txt"
    assert txt_file.format == FileFormat.OTHER

    # Images
    assert len(model.images) == 2
    assert model.images[0] == "https://cdn.myminifactory.com/thumb1.jpg"
    assert model.images[1] == "https://cdn.myminifactory.com/thumb2.jpg"


@pytest.mark.asyncio
async def test_get_raises_when_no_key():
    """get raises ValueError with a helpful message when api_key is None."""
    source = MyMiniFactorySource()
    source.api_key = None

    with pytest.raises(ValueError, match="STLHUNT_MMF_API_KEY not configured"):
        await source.get("12345")


@pytest.mark.asyncio
async def test_get_no_files(httpx_mock):
    """get handles an object with no files gracefully."""
    response = {**MMF_OBJECT_RESPONSE, "files": []}
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/objects/12345?key=test-key",
        method="GET",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    model = await source.get("12345")
    assert model.files == []


# ---------------------------------------------------------------------------
# File format detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "filename, expected_format",
    [
        ("model.stl", FileFormat.STL),
        ("model.STL", FileFormat.STL),
        ("part.obj", FileFormat.OBJ),
        ("assembly.step", FileFormat.STEP),
        ("assembly.stp", FileFormat.STEP),
        ("print.3mf", FileFormat.THREE_MF),
        ("scan.ply", FileFormat.PLY),
        ("readme.txt", FileFormat.OTHER),
        ("archive.zip", FileFormat.OTHER),
        ("no_extension", FileFormat.OTHER),
        ("", FileFormat.OTHER),
    ],
)
def test_detect_format(filename: str, expected_format: FileFormat):
    """_detect_format correctly identifies file formats from extensions."""
    assert _detect_format(filename) == expected_format


# ---------------------------------------------------------------------------
# source_id helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_result_source_id(httpx_mock):
    """SearchResult.source_id() returns 'mmf:<id>'."""
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/v2/search?q=robot&key=test-key&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(MMF_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = MyMiniFactorySource()
    source.api_key = "test-key"

    results = await source.search("robot", limit=10)
    assert results[0].source_id() == "mmf:12345"


# ---------------------------------------------------------------------------
# Website session fallback (headless login cookies, no API key)
# ---------------------------------------------------------------------------

SITE_HTML = """<!doctype html><html><head>
<title>3D Printable BEN the floating BENCHMARK (Benchy)</title>
<link rel="canonical" href="https://www.myminifactory.com/object/3d-print-benchy-12345">
<script type="application/ld+json">
{"@context":"http://schema.org/","@type":"CreativeWork",
 "name":"BEN the floating BENCHMARK (Benchy)",
 "image":["https://images.myminifactory.com/bench1.jpg","https://images.myminifactory.com/bench2.jpg"],
 "description":"<p>A floating &amp; printable benchmark.</p>",
 "url":"https://www.myminifactory.com/object/3d-print-benchy-12345"}
</script></head><body>
<h1 class="obj-title">BEN the floating BENCHMARK (Benchy)</h1>
<a href="/users/vandragon" class="under-hover">vandragon</a>
<div class="container-file"><form method="get" action="/download/57149">
<input type="hidden" value="57149" /></form></div>
<script>
state.filesInfo[153551] = { "name": "ben-kids-friendly.stl" }
state.filesInfo[153552] = { "name": "ben-floating-benchmark.stl" }
</script></body></html>"""


@pytest.fixture
def source_with_session(monkeypatch):
    from stlhunt.config import get_config

    monkeypatch.delenv("STLHUNT_MMF_API_KEY", raising=False)
    monkeypatch.setenv("STLHUNT_MMF_SESSION_COOKIE", "PHPSESSID=test-session")
    get_config(reload=True)
    yield MyMiniFactorySource()
    get_config(reload=True)


@pytest.mark.asyncio
async def test_is_available_true_with_session_cookie(source_with_session):
    assert source_with_session.api_key is None
    assert await source_with_session.is_available() is True


@pytest.mark.asyncio
async def test_web_search_maps_results_and_pricing(httpx_mock, source_with_session):
    response = {
        "objectResults": [
            {
                "id": "57149",
                "name": "BEN the floating BENCHMARK (Benchy)",
                "description": "A floating benchmark",
                "absolute_url": "https://www.myminifactory.com/object/3d-print-benchy-57149",
                "obj_img": "https://dl2.myminifactory.com/thumb.jpg",
                "user_username": "vandragon",
                "user_name": "Van Dragon",
                "likes": 42,
                "visits": 1234,
                "category_name": ["Toys"],
                "price": {"value": 0, "currency": "USD", "symbol": "$"},
            },
            {
                "id": "222",
                "name": "Paid Gear",
                "absolute_url": "https://www.myminifactory.com/object/3d-print-222",
                "price": {"value": "4.90", "currency": "USD", "symbol": "$"},
            },
        ],
        "totalObjects": 2,
    }
    httpx_mock.add_response(
        url="https://www.myminifactory.com/api/search?object=1&query=robot&sortBy=relevance&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )
    results = await source_with_session.search("robot", limit=10)
    assert len(results) == 2
    first = results[0]
    assert first.id == "57149"
    assert first.title == "BEN the floating BENCHMARK (Benchy)"
    assert first.creator == "vandragon"
    assert first.url.startswith("https://www.myminifactory.com/object/")
    assert first.thumbnail_url == "https://dl2.myminifactory.com/thumb.jpg"
    assert first.likes == 42 and first.downloads == 1234
    assert first.tags == ["Toys"]
    assert first.price == 0.0 and first.currency == "USD" and first.is_free is True
    second = results[1]
    assert second.is_free is False and second.price == 4.9


@pytest.mark.asyncio
async def test_web_get_parses_object_page_and_zip_download(httpx_mock, source_with_session):
    httpx_mock.add_response(
        url="https://www.myminifactory.com/object/57149",
        method="GET",
        status_code=200,
        text=SITE_HTML,
        headers={"Content-Type": "text/html; charset=utf-8"},
    )
    model = await source_with_session.get("57149")
    assert model.id == "57149"
    assert model.source == SourceName.MYMINIFACTORY
    assert model.title == "BEN the floating BENCHMARK (Benchy)"
    assert model.description == "A floating & printable benchmark."
    assert model.url == "https://www.myminifactory.com/object/3d-print-benchy-12345"
    assert model.creator == "vandragon"
    assert model.thumbnail_url == "https://images.myminifactory.com/bench1.jpg"
    assert len(model.images) == 2
    assert len(model.files) == 1
    assert model.files[0].name == "mmf_57149.zip"
    assert model.files[0].url == "https://www.myminifactory.com/download/57149"
    assert model.metadata["included_files"] == [
        "ben-kids-friendly.stl",
        "ben-floating-benchmark.stl",
    ]


def test_parse_web_object_page_handles_empty_html():
    from stlhunt.sources.myminifactory import _parse_web_object_page

    parsed = _parse_web_object_page("", "123")
    assert parsed["title"] is None
    assert parsed["files"] == []
    assert parsed["images"] == []
