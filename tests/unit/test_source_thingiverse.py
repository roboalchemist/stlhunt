"""Unit tests for the Thingiverse source adapter."""

from __future__ import annotations

import json

import pytest

from stlhunt.models import FileFormat, SourceName
from stlhunt.sources.thingiverse import ThingiverseSource

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data) -> bytes:
    return json.dumps(data).encode()


def _search_response_items() -> list[dict]:
    return [
        {
            "id": 1234567,
            "name": "Cool Robot Arm",
            "description": "A robot arm you can print at home.",
            "public_url": "https://www.thingiverse.com/thing:1234567",
            "thumbnail": "https://cdn.thingiverse.com/thing1234567.jpg",
            "creator": {"name": "maker42"},
            "like_count": 99,
            "tags": [{"name": "robot"}, {"name": "arm"}],
        },
        {
            "id": 7654321,
            "name": "Mini Robot",
            "description": None,
            "public_url": "https://www.thingiverse.com/thing:7654321",
            "thumbnail": "https://cdn.thingiverse.com/thing7654321.jpg",
            "creator": {"name": "printer99"},
            "like_count": 5,
            "tags": [],
        },
    ]


def _thing_response() -> dict:
    return {
        "id": 1234567,
        "name": "Cool Robot Arm",
        "description": "A robot arm you can print at home.",
        "public_url": "https://www.thingiverse.com/thing:1234567",
        "thumbnail": "https://cdn.thingiverse.com/thing1234567.jpg",
        "creator": {"name": "maker42"},
        "like_count": 99,
        "tags": [{"name": "robot"}, {"name": "arm"}],
    }


def _files_response() -> list[dict]:
    return [
        {
            "name": "robot_arm.stl",
            "public_url": "https://cdn.thingiverse.com/robot_arm.stl",
            "download_url": "https://cdn.thingiverse.com/robot_arm_dl.stl",
            "size": 204800,
        },
        {
            "name": "base.3mf",
            "public_url": "https://cdn.thingiverse.com/base.3mf",
            "download_url": "https://cdn.thingiverse.com/base_dl.3mf",
            "size": 51200,
        },
        {
            "name": "notes.txt",
            "public_url": "https://cdn.thingiverse.com/notes.txt",
            "download_url": "https://cdn.thingiverse.com/notes_dl.txt",
            "size": 512,
        },
    ]


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def source_with_token(monkeypatch):
    """Return a ThingiverseSource with a fake token injected via config."""
    monkeypatch.setenv("STLHUNT_THINGIVERSE_TOKEN", "fake-token-abc123")
    from stlhunt.config import get_config

    get_config(reload=True)
    src = ThingiverseSource()
    yield src
    # Reset singleton after test
    get_config(reload=True)


@pytest.fixture
def source_no_token(monkeypatch):
    """Return a ThingiverseSource with no token configured."""
    monkeypatch.delenv("STLHUNT_THINGIVERSE_TOKEN", raising=False)
    from stlhunt.config import get_config

    get_config(reload=True)
    src = ThingiverseSource()
    yield src
    get_config(reload=True)


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true(source_with_token):
    assert await source_with_token.is_available() is True


@pytest.mark.asyncio
async def test_is_available_false(source_no_token):
    assert await source_no_token.is_available() is False


# ---------------------------------------------------------------------------
# search — success
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock, source_with_token):
    """search() maps the Thingiverse list response to SearchResult objects."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/search/robot?access_token=fake-token-abc123&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(_search_response_items()),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("robot", limit=10)

    assert len(results) == 2
    first = results[0]
    assert first.id == "1234567"
    assert first.source == SourceName.THINGIVERSE
    assert first.title == "Cool Robot Arm"
    assert first.description == "A robot arm you can print at home."
    assert first.url == "https://www.thingiverse.com/thing:1234567"
    assert first.thumbnail_url == "https://cdn.thingiverse.com/thing1234567.jpg"
    assert first.creator == "maker42"
    assert first.likes == 99
    assert "robot" in first.tags
    assert "arm" in first.tags


@pytest.mark.asyncio
async def test_search_second_result(httpx_mock, source_with_token):
    """search() correctly maps a second result with no tags and None description."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/search/robot?access_token=fake-token-abc123&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes(_search_response_items()),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("robot", limit=10)

    second = results[1]
    assert second.id == "7654321"
    assert second.title == "Mini Robot"
    assert second.description is None
    assert second.tags == []
    assert second.likes == 5


# ---------------------------------------------------------------------------
# search — empty response
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_empty_list(httpx_mock, source_with_token):
    """search() returns [] when the API returns an empty list."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/search/nonexistent?access_token=fake-token-abc123&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes([]),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("nonexistent", limit=10)
    assert results == []


# ---------------------------------------------------------------------------
# search — 401 raises ValueError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_401_raises_value_error(httpx_mock, source_with_token):
    """search() raises ValueError with a helpful message on 401."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/search/robot?access_token=fake-token-abc123&per_page=20&page=1",
        method="GET",
        status_code=401,
        content=b"Unauthorized",
    )

    with pytest.raises(ValueError, match="401 Unauthorized"):
        await source_with_token.search("robot")


# ---------------------------------------------------------------------------
# search — persistent 5xx returns empty list (don't crash)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.httpx_mock(assert_all_requests_were_expected=False)
async def test_search_persistent_5xx_returns_empty(httpx_mock, source_with_token, monkeypatch):
    """search() logs a warning and returns [] after persistent 5xx errors."""
    import asyncio as _asyncio

    # Provide enough 503 responses to cover all retry attempts
    for _ in range(5):
        httpx_mock.add_response(
            url="https://api.thingiverse.com/search/robot?access_token=fake-token-abc123&per_page=20&page=1",
            method="GET",
            status_code=503,
            content=b"Service Unavailable",
        )

    # Skip tenacity backoff sleeps (asyncio.sleep is a coroutine function)
    async def _no_sleep(_seconds):
        pass

    monkeypatch.setattr(_asyncio, "sleep", _no_sleep)

    results = await source_with_token.search("robot")

    assert results == []


# ---------------------------------------------------------------------------
# search — no token raises ValueError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_no_token_raises(source_no_token):
    """search() raises ValueError when no token is configured."""
    with pytest.raises(ValueError, match="Thingiverse token not configured"):
        await source_no_token.search("robot")


# ---------------------------------------------------------------------------
# get — success
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock, source_with_token):
    """get() fetches thing + files and assembles a ModelDetail."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_thing_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567/files?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    detail = await source_with_token.get("1234567")

    assert detail.id == "1234567"
    assert detail.source == SourceName.THINGIVERSE
    assert detail.title == "Cool Robot Arm"
    assert detail.creator == "maker42"
    assert detail.likes == 99
    assert "robot" in detail.tags
    assert len(detail.files) == 3


@pytest.mark.asyncio
async def test_get_file_formats(httpx_mock, source_with_token):
    """get() correctly assigns FileFormat based on file extension."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_thing_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567/files?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    detail = await source_with_token.get("1234567")

    formats = {f.name: f.format for f in detail.files}
    assert formats["robot_arm.stl"] == FileFormat.STL
    assert formats["base.3mf"] == FileFormat.THREE_MF
    assert formats["notes.txt"] == FileFormat.OTHER


@pytest.mark.asyncio
async def test_get_file_download_url(httpx_mock, source_with_token):
    """get() uses download_url (preferred over public_url) for file URL."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_thing_response()),
        headers={"Content-Type": "application/json"},
    )
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567/files?access_token=fake-token-abc123",
        method="GET",
        status_code=200,
        content=_json_bytes(_files_response()),
        headers={"Content-Type": "application/json"},
    )

    detail = await source_with_token.get("1234567")

    stl_file = next(f for f in detail.files if f.name == "robot_arm.stl")
    assert stl_file.url == "https://cdn.thingiverse.com/robot_arm_dl.stl"
    assert stl_file.size_bytes == 204800


# ---------------------------------------------------------------------------
# get — 401 raises ValueError
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_401_raises_value_error(httpx_mock, source_with_token):
    """get() raises ValueError with a helpful message on 401."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/things/1234567?access_token=fake-token-abc123",
        method="GET",
        status_code=401,
        content=b"Unauthorized",
    )

    with pytest.raises(ValueError, match="401 Unauthorized"):
        await source_with_token.get("1234567")


# ---------------------------------------------------------------------------
# source_id helper
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_result_source_id(httpx_mock, source_with_token):
    """SearchResult.source_id() returns 'thingiverse:<id>'."""
    httpx_mock.add_response(
        url="https://api.thingiverse.com/search/robot?access_token=fake-token-abc123&per_page=10&page=1",
        method="GET",
        status_code=200,
        content=_json_bytes([_search_response_items()[0]]),
        headers={"Content-Type": "application/json"},
    )

    results = await source_with_token.search("robot", limit=10)
    assert results[0].source_id() == "thingiverse:1234567"


# ---------------------------------------------------------------------------
# Thingiverse website v2 API (headless session JWT + imported cookies)
# ---------------------------------------------------------------------------

V2_FAKE_TOKEN = "eyJ" + "a" * 60 + "." + "b" * 110 + "." + "c" * 45


@pytest.fixture
def source_with_v2_token(monkeypatch):
    monkeypatch.setenv("STLHUNT_THINGIVERSE_TOKEN", V2_FAKE_TOKEN)
    from stlhunt.config import get_config

    get_config(reload=True)
    yield ThingiverseSource()
    get_config(reload=True)


def _v2_search_response() -> dict:
    return {
        "total": 10000,
        "hits": [
            {
                "id": 53451,
                "name": "Gear Bearing",
                "public_url": "https://www.thingiverse.com/thing:53451",
                "thumbnail": "https://cdn.thingiverse.com/gear.jpg",
                "creator": {"id": 12, "name": "emmett"},
                "like_count": 123,
                "download_count": 456,
            }
        ],
        "ad_restricted": False,
    }


def _v2_complete_response() -> dict:
    return {
        "id": 53451,
        "name": "Gear Bearing",
        "public_url": "https://www.thingiverse.com/thing:53451",
        "thumbnail": "https://cdn.thingiverse.com/thumb.jpg",
        "creator": {"name": "emmett"},
        "like_count": 123,
        "download_count": 456,
        "license": "Creative Commons - Attribution - Share Alike",
        "description_html": "<div><p>Planetary <b>gear</b> bearing.</p><p>Second line.</p></div>",
        "tags": [{"name": "gear"}, {"name": "bearing"}],
        "zip_data": {
            "files": [
                {"name": "bearing5.stl", "url": "https://cdn.thingiverse.com/assets/bearing5.stl"},
                {"name": "assembly.3mf", "url": "https://cdn.thingiverse.com/assets/assembly.3mf"},
            ],
            "images": [
                {"name": "one.jpg", "url": "https://cdn.thingiverse.com/renders/one.jpg"},
                {"name": "one-dup.jpg", "url": "https://cdn.thingiverse.com/renders/one.jpg"},
                {"name": "two.jpg", "url": "https://cdn.thingiverse.com/renders/two.jpg"},
            ],
        },
    }


@pytest.mark.asyncio
async def test_v2_search_maps_hits_and_sends_bearer(httpx_mock, source_with_v2_token):
    httpx_mock.add_response(
        url=(
            "https://www.thingiverse.com/api/v2/search/things"
            "?term=robot&page=1&per_page=10&sort=relevant"
        ),
        method="GET",
        status_code=200,
        json=_v2_search_response(),
    )
    results = await source_with_v2_token.search("robot", limit=10)
    assert len(results) == 1
    first = results[0]
    assert first.id == "53451"
    assert first.title == "Gear Bearing"
    assert first.source == SourceName.THINGIVERSE
    assert first.url == "https://www.thingiverse.com/thing:53451"
    assert first.thumbnail_url == "https://cdn.thingiverse.com/gear.jpg"
    assert first.creator == "emmett"
    assert first.likes == 123
    assert first.downloads == 456
    request = httpx_mock.get_requests()[0]
    assert request.headers["authorization"] == f"Bearer {V2_FAKE_TOKEN}"
    assert request.headers["accept"] == "application/json"


@pytest.mark.asyncio
async def test_v2_get_maps_detail_files_images_and_plain_description(
    httpx_mock, source_with_v2_token
):
    httpx_mock.add_response(
        url="https://www.thingiverse.com/api/v2/things/53451/complete",
        method="GET",
        status_code=200,
        json=_v2_complete_response(),
    )
    detail = await source_with_v2_token.get("53451")
    assert detail.id == "53451"
    assert detail.title == "Gear Bearing"
    assert detail.description == "Planetary gear bearing. Second line."
    assert detail.creator == "emmett"
    assert detail.license == "Creative Commons - Attribution - Share Alike"
    assert detail.tags == ["gear", "bearing"]
    assert detail.likes == 123 and detail.downloads == 456
    assert detail.thumbnail_url == "https://cdn.thingiverse.com/thumb.jpg"
    assert [f.name for f in detail.files] == ["bearing5.stl", "assembly.3mf"]
    assert detail.files[0].format == FileFormat.STL
    assert detail.files[1].format == FileFormat.THREE_MF
    assert detail.files[0].url == "https://cdn.thingiverse.com/assets/bearing5.stl"
    assert detail.images == [
        "https://cdn.thingiverse.com/renders/one.jpg",
        "https://cdn.thingiverse.com/renders/two.jpg",
    ]


@pytest.mark.asyncio
async def test_v2_401_gives_headless_refresh_hint(httpx_mock, source_with_v2_token):
    httpx_mock.add_response(
        url="https://www.thingiverse.com/api/v2/search/things?term=robot&page=1&per_page=10&sort=relevant",
        method="GET",
        status_code=401,
        content=b'{"error":"unauthorized"}',
    )
    with pytest.raises(ValueError, match=r"thingiverse_login\.py"):
        await source_with_v2_token.search("robot", limit=10)


@pytest.mark.asyncio
async def test_v2_get_401_gives_headless_refresh_hint(httpx_mock, source_with_v2_token):
    httpx_mock.add_response(
        url="https://www.thingiverse.com/api/v2/things/53451/complete",
        method="GET",
        status_code=401,
        content=b'{"error":"unauthorized"}',
    )
    with pytest.raises(ValueError, match="unauthorized or expired"):
        await source_with_v2_token.get("53451")


def test_extract_storage_state_token_parses_json_and_raw_values():
    from stlhunt.sources.thingiverse import extract_storage_state_token

    raw = json.dumps({"data": V2_FAKE_TOKEN, "expires": "2026-12-19T00:00:00Z"})
    state = {
        "origins": [
            {
                "origin": "https://example.com",
                "localStorage": [{"name": "tv_access_token", "value": raw}],
            },
            {
                "origin": "https://www.thingiverse.com",
                "localStorage": [{"name": "tv_access_token", "value": raw}],
            },
        ]
    }
    assert extract_storage_state_token(state) == V2_FAKE_TOKEN
    raw_state = {
        "origins": [
            {
                "origin": "https://www.thingiverse.com",
                "localStorage": [{"name": "tv_access_token", "value": V2_FAKE_TOKEN}],
            }
        ]
    }
    assert extract_storage_state_token(raw_state) == V2_FAKE_TOKEN
    assert extract_storage_state_token({"origins": []}) is None
    assert extract_storage_state_token(None) is None
