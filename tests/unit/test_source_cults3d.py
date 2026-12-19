"""Unit tests for stlhunt.sources.cults3d."""

from __future__ import annotations

import base64
import json

import pytest

from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources.cults3d import GRAPHQL_URL, Cults3DSource, _price_metadata

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


def _make_source(username: str = "testuser", api_key: str = "testapikey") -> Cults3DSource:
    """Return a Cults3DSource with injected credentials (bypasses config)."""
    src = Cults3DSource.__new__(Cults3DSource)
    src.username = username
    src.api_key = api_key
    return src


_SEARCH_RESPONSE = {
    "data": {
        "creationsSearchBatch": {
            "total": 2,
            "results": [
                {
                    "id": "Q3JlYXRpb24vY29vbC1yb2JvdA==",
                    "slug": "cool-robot",
                    "name": "Cool Robot",
                    "description": "A cool robot model",
                    "url": "https://cults3d.com/en/3d-model/art/cool-robot",
                    "creator": {"nick": "maker_joe"},
                    "illustrationImageUrl": "https://images.cults3d.com/thumb.jpg",
                    "tags": ["robot", "sci-fi"],
                    "likesCount": 42,
                    "price": {
                        "cents": 0,
                        "currency": "EUR",
                        "formatted": "€ 0",
                        "value": 0.0,
                    },
                    "openPriced": False,
                },
                {
                    "id": "Q3JlYXRpb24vbWluaS12YXNl",
                    "slug": "mini-vase",
                    "name": "Mini Vase",
                    "description": None,
                    "url": "https://cults3d.com/en/3d-model/home/mini-vase",
                    "creator": {"nick": "vasemaker"},
                    "illustrationImageUrl": None,
                    "tags": [],
                    "likesCount": 7,
                    "price": {
                        "cents": 500,
                        "currency": "EUR",
                        "formatted": "€ 5",
                        "value": 5.0,
                    },
                    "openPriced": True,
                },
            ],
        }
    }
}

_GET_RESPONSE = {
    "data": {
        "creation": {
            "id": "Q3JlYXRpb24vY29vbC1yb2JvdA==",
            "slug": "cool-robot",
            "name": "Cool Robot",
            "description": "A cool robot model",
            "url": "https://cults3d.com/en/3d-model/art/cool-robot",
            "creator": {"nick": "maker_joe"},
            "illustrationImageUrl": "https://images.cults3d.com/thumb.jpg",
            "illustrations": [
                {"imageUrl": "https://images.cults3d.com/img1.jpg"},
                {"imageUrl": "https://images.cults3d.com/img2.jpg"},
            ],
            "tags": ["robot", "sci-fi"],
            "likesCount": 42,
            "downloadsCount": 150,
            "price": {
                "cents": 0,
                "currency": "EUR",
                "formatted": "€ 0",
                "value": 0.0,
            },
            "openPriced": False,
        }
    }
}


# ---------------------------------------------------------------------------
# is_available tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available_true_when_both_credentials_set():
    src = _make_source(username="user", api_key="key")
    assert await src.is_available() is True


@pytest.mark.asyncio
async def test_is_available_false_when_no_api_key():
    src = _make_source()
    src.api_key = None
    assert await src.is_available() is False


@pytest.mark.asyncio
async def test_is_available_false_when_no_username():
    src = _make_source()
    src.username = None
    assert await src.is_available() is False


@pytest.mark.asyncio
async def test_is_available_false_when_both_missing():
    src = _make_source()
    src.api_key = None
    src.username = None
    assert await src.is_available() is False


# ---------------------------------------------------------------------------
# Auth header tests
# ---------------------------------------------------------------------------


def test_auth_header_is_base64_basic():
    """_auth_header returns correctly base64-encoded Basic credentials."""
    src = _make_source(username="alice", api_key="secretkey123")
    header = src._auth_header()

    assert header.startswith("Basic ")
    encoded_part = header[len("Basic ") :]
    decoded = base64.b64decode(encoded_part).decode()
    assert decoded == "alice:secretkey123"


def test_auth_header_special_characters():
    """_auth_header handles usernames/keys with special chars."""
    src = _make_source(username="user@example.com", api_key="key/with+special=chars")
    header = src._auth_header()

    encoded_part = header[len("Basic ") :]
    decoded = base64.b64decode(encoded_part).decode()
    assert decoded == "user@example.com:key/with+special=chars"


# ---------------------------------------------------------------------------
# search() tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_search_results(httpx_mock):
    """search() returns a list of SearchResult with correct fields."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("robot", limit=10)

    assert len(results) == 2
    assert all(isinstance(r, SearchResult) for r in results)


@pytest.mark.asyncio
async def test_search_result_fields(httpx_mock):
    """search() maps GraphQL response fields to SearchResult correctly."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("robot")

    first = results[0]
    assert first.id == "cool-robot"
    assert first.source == SourceName.CULTS3D
    assert first.title == "Cool Robot"
    assert first.description == "A cool robot model"
    assert first.url == "https://cults3d.com/en/3d-model/art/cool-robot"
    assert first.creator == "maker_joe"
    assert first.thumbnail_url == "https://images.cults3d.com/thumb.jpg"
    assert first.likes == 42
    assert set(first.tags) == {"robot", "sci-fi"}


@pytest.mark.asyncio
async def test_search_parses_free_price_metadata(httpx_mock):
    """search() maps a zero price / explicit free model clearly."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("robot")

    first = results[0]
    assert first.price == 0.0
    assert first.currency == "EUR"
    assert first.is_free is True
    assert first.open_priced is False


@pytest.mark.asyncio
async def test_search_parses_paid_price_metadata(httpx_mock):
    """search() maps a positive price and openPriced flag."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("vase")

    second = results[1]
    assert second.price == 5.0
    assert second.currency == "EUR"
    assert second.is_free is False
    assert second.open_priced is True


@pytest.mark.asyncio
async def test_search_missing_price_is_unknown(httpx_mock):
    """search() leaves price metadata unknown when the API omits it."""
    response = {
        "data": {
            "creationsSearchBatch": {
                "results": [
                    {
                        "id": "abc",
                        "slug": "mystery-model",
                        "name": "Mystery",
                        "url": "https://cults3d.com/en/3d-model/mystery-model",
                    }
                ]
            }
        }
    }
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("mystery")

    result = results[0]
    assert result.price is None
    assert result.currency is None
    assert result.is_free is None
    assert result.open_priced is False


@pytest.mark.asyncio
async def test_search_query_requests_price_fields(httpx_mock):
    """The GraphQL search query requests price and openPriced fields."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"data": {"creationsSearchBatch": {"results": []}}}),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    await src.search("robot")

    request = httpx_mock.get_requests()[0]
    payload = json.loads(request.content)
    assert "price { cents currency formatted value }" in payload["query"]
    assert "openPriced" in payload["query"]


@pytest.mark.asyncio
async def test_search_result_none_description(httpx_mock):
    """search() handles None description gracefully."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("vase")

    second = results[1]
    assert second.id == "mini-vase"
    assert second.description is None
    assert second.thumbnail_url is None
    assert second.tags == []


@pytest.mark.asyncio
async def test_search_sends_auth_header(httpx_mock):
    """search() sends the correct Authorization header."""
    expected_token = base64.b64encode(b"alice:mykey").decode()

    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"data": {"creationsSearchBatch": {"results": []}}}),
        headers={"Content-Type": "application/json"},
        match_headers={"Authorization": f"Basic {expected_token}"},
    )

    src = _make_source(username="alice", api_key="mykey")
    results = await src.search("anything")
    assert results == []


@pytest.mark.asyncio
async def test_search_raises_when_no_credentials():
    """search() raises ValueError when credentials are missing."""
    src = _make_source()
    src.api_key = None
    src.username = None

    with pytest.raises(ValueError, match="Cults3D credentials not configured"):
        await src.search("robot")


@pytest.mark.asyncio
async def test_search_raises_when_no_api_key():
    """search() raises ValueError when only api_key is missing."""
    src = _make_source()
    src.api_key = None

    with pytest.raises(ValueError, match="Cults3D credentials not configured"):
        await src.search("robot")


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock):
    """search() returns empty list when API returns no creations."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"data": {"creationsSearchBatch": {"results": []}}}),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    results = await src.search("nonexistentxyz123")
    assert results == []


# ---------------------------------------------------------------------------
# get() tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock):
    """get() returns a ModelDetail instance."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert isinstance(detail, ModelDetail)


@pytest.mark.asyncio
async def test_get_files_list_is_empty(httpx_mock):
    """get() always returns an empty files list (API limitation)."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.files == []


@pytest.mark.asyncio
async def test_get_description_includes_manual_download_note(httpx_mock):
    """get() appends a note about manual downloads to the description."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert "(files must be downloaded manually from cults3d.com)" in (detail.description or "")


@pytest.mark.asyncio
async def test_get_description_only_note_when_no_description(httpx_mock):
    """get() sets description to just the note when API returns None."""
    response = {
        "data": {
            "creation": {
                **_GET_RESPONSE["data"]["creation"],
                "description": None,
            }
        }
    }
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.description == "(files must be downloaded manually from cults3d.com)"


@pytest.mark.asyncio
async def test_get_fields(httpx_mock):
    """get() maps all GraphQL fields correctly."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.id == "cool-robot"
    assert detail.source == SourceName.CULTS3D
    assert detail.title == "Cool Robot"
    assert detail.url == "https://cults3d.com/en/3d-model/art/cool-robot"
    assert detail.creator == "maker_joe"
    assert detail.thumbnail_url == "https://images.cults3d.com/thumb.jpg"
    assert detail.likes == 42
    assert detail.downloads == 150
    assert set(detail.tags) == {"robot", "sci-fi"}
    assert "https://images.cults3d.com/img1.jpg" in detail.images
    assert "https://images.cults3d.com/img2.jpg" in detail.images


@pytest.mark.asyncio
async def test_get_parses_free_price_metadata(httpx_mock):
    """get() exposes free pricing metadata on ModelDetail."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.price == 0.0
    assert detail.currency == "EUR"
    assert detail.is_free is True
    assert detail.open_priced is False


@pytest.mark.asyncio
async def test_get_parses_paid_price_metadata(httpx_mock):
    """get() maps paid price and openPriced metadata."""
    response = {
        "data": {
            "creation": {
                **_GET_RESPONSE["data"]["creation"],
                "price": {
                    "cents": 934,
                    "currency": "EUR",
                    "formatted": "€ 9.34",
                    "value": 9.34,
                },
                "openPriced": True,
            }
        }
    }
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.price == 9.34
    assert detail.currency == "EUR"
    assert detail.is_free is False
    assert detail.open_priced is True


@pytest.mark.asyncio
async def test_get_missing_price_is_unknown(httpx_mock):
    """get() keeps price metadata None/False when price is missing."""
    creation = dict(_GET_RESPONSE["data"]["creation"])
    creation.pop("price")
    creation.pop("openPriced")
    response = {"data": {"creation": creation}}
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(response),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert detail.price is None
    assert detail.currency is None
    assert detail.is_free is None
    assert detail.open_priced is False


@pytest.mark.asyncio
async def test_get_query_requests_price_fields(httpx_mock):
    """The GraphQL detail query requests price and openPriced fields."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    await src.get("cool-robot")

    request = httpx_mock.get_requests()[0]
    payload = json.loads(request.content)
    assert "price { cents currency formatted value }" in payload["query"]
    assert "openPriced" in payload["query"]


@pytest.mark.asyncio
async def test_get_images_list(httpx_mock):
    """get() populates images from illustrations field."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    src = _make_source()
    detail = await src.get("cool-robot")

    assert len(detail.images) == 2


@pytest.mark.asyncio
async def test_get_sends_auth_header(httpx_mock):
    """get() sends the correct Authorization header."""
    expected_token = base64.b64encode(b"bob:bobskey").decode()

    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(_GET_RESPONSE),
        headers={"Content-Type": "application/json"},
        match_headers={"Authorization": f"Basic {expected_token}"},
    )

    src = _make_source(username="bob", api_key="bobskey")
    detail = await src.get("cool-robot")
    assert detail is not None


@pytest.mark.asyncio
async def test_get_raises_when_no_credentials():
    """get() raises ValueError when credentials are missing."""
    src = _make_source()
    src.api_key = None
    src.username = None

    with pytest.raises(ValueError, match="Cults3D credentials not configured"):
        await src.get("cool-robot")


@pytest.mark.asyncio
async def test_get_raises_when_no_username():
    """get() raises ValueError when username is missing."""
    src = _make_source()
    src.username = None

    with pytest.raises(ValueError, match="Cults3D credentials not configured"):
        await src.get("cool-robot")


# ---------------------------------------------------------------------------
# Source metadata tests
# ---------------------------------------------------------------------------


def test_source_name():
    """Cults3DSource.name is SourceName.CULTS3D."""
    assert Cults3DSource.name == SourceName.CULTS3D


def test_source_id_format(httpx_mock):
    """SearchResult.source_id() returns 'cults3d:<id>'."""
    result = SearchResult(
        id="xyz789",
        source=SourceName.CULTS3D,
        title="Test",
        url="https://cults3d.com/en/3d-model/test",
    )
    assert result.source_id() == "cults3d:xyz789"


# ---------------------------------------------------------------------------
# Price metadata helper tests
# ---------------------------------------------------------------------------


def test_price_metadata_prefers_value():
    price, currency, is_free, open_priced = _price_metadata(
        {
            "price": {"cents": 934, "currency": "EUR", "value": 9.34},
            "openPriced": True,
        }
    )
    assert price == 9.34
    assert currency == "EUR"
    assert is_free is False
    assert open_priced is True


def test_price_metadata_falls_back_to_cents():
    price, currency, is_free, open_priced = _price_metadata(
        {"price": {"cents": 500, "currency": "USD"}}
    )
    assert price == 5.0
    assert currency == "USD"
    assert is_free is False
    assert open_priced is False


def test_price_metadata_zero_cents_fallback_is_free():
    price, currency, is_free, open_priced = _price_metadata(
        {"price": {"cents": 0, "currency": "EUR"}, "openPriced": False}
    )
    assert price == 0.0
    assert currency == "EUR"
    assert is_free is True
    assert open_priced is False


def test_price_metadata_null_price_is_unknown():
    assert _price_metadata({"price": None}) == (None, None, None, False)


def test_price_metadata_empty_or_malformed_price_is_unknown():
    price, currency, is_free, open_priced = _price_metadata(
        {"price": {"cents": "0", "currency": "", "value": True}}
    )
    assert price is None
    assert currency is None
    assert is_free is None
    assert open_priced is False


def test_price_metadata_non_dict_price_is_unknown():
    assert _price_metadata({"price": "free"}) == (None, None, None, False)


def test_price_metadata_open_priced_non_bool_is_false():
    price, currency, is_free, open_priced = _price_metadata(
        {"price": {"cents": 0, "currency": "EUR", "value": 0.0}, "openPriced": "yes"}
    )
    assert price == 0.0
    assert currency == "EUR"
    assert is_free is True
    assert open_priced is False
