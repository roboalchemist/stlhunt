"""Unit tests for stlhunt.sources.printables."""

from __future__ import annotations

import json

import httpx
import pytest

from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources.printables import (
    GRAPHQL_URL,
    PrintablesSource,
    _detect_format,
    _model_url,
    _resolve_file_url,
    _thumbnail_url,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


SEARCH_RESPONSE = {
    "data": {
        "searchPrints2": {
            "items": [
                {
                    "id": "123456",
                    "name": "Cool Vase",
                    "slug": "cool-vase",
                    "summary": "A cool vase for flowers",
                    "image": {"filePath": "cache/preview/abc/thumbnail.jpg"},
                    "user": {"publicUsername": "maker123"},
                    "likesCount": 42,
                    "downloadCount": 150,
                    "stls": [{"name": "vase.stl"}, {"name": "lid.stl"}],
                    "tags": [{"name": "vase"}, {"name": "home"}],
                },
                {
                    "id": "789",
                    "name": "Simple Bracket",
                    "slug": "simple-bracket",
                    "summary": None,
                    "image": None,
                    "user": {"publicUsername": "engineer42"},
                    "likesCount": 5,
                    "downloadCount": 20,
                    "stls": [],
                    "tags": [],
                },
            ]
        }
    }
}

GET_RESPONSE = {
    "data": {
        "print": {
            "id": "123456",
            "name": "Cool Vase",
            "slug": "cool-vase",
            "summary": "A cool vase for flowers",
            "description": "A detailed description of the cool vase model.",
            "images": [
                {"filePath": "cache/preview/abc/thumb1.jpg"},
                {"filePath": "cache/preview/abc/thumb2.jpg"},
            ],
            "user": {"publicUsername": "maker123"},
            "likesCount": 42,
            "downloadCount": 150,
            "stls": [
                {
                    "name": "vase.stl",
                    "filePreviewPath": "media/prints/123456/stls/339222_abc/vase_preview.png",
                    "fileSize": 204800,
                },
                {
                    "name": "lid.3mf",
                    "filePreviewPath": "",
                    "fileSize": None,
                },
            ],
            "tags": [{"name": "vase"}, {"name": "home"}, {"name": "decor"}],
        }
    }
}


# ---------------------------------------------------------------------------
# URL helpers
# ---------------------------------------------------------------------------


class TestThumbnailUrl:
    def test_relative_path(self) -> None:
        result = _thumbnail_url("cache/preview/abc/thumb.jpg")
        assert result == "https://media.printables.com/cache/preview/abc/thumb.jpg"

    def test_leading_slash_stripped(self) -> None:
        result = _thumbnail_url("/cache/preview/abc/thumb.jpg")
        assert result == "https://media.printables.com/cache/preview/abc/thumb.jpg"

    def test_already_absolute(self) -> None:
        result = _thumbnail_url("https://media.printables.com/some/path.jpg")
        assert result == "https://media.printables.com/some/path.jpg"

    def test_none_returns_none(self) -> None:
        assert _thumbnail_url(None) is None

    def test_empty_string_returns_none(self) -> None:
        assert _thumbnail_url("") is None


class TestModelUrl:
    def test_with_slug(self) -> None:
        result = _model_url("123456", "cool-vase")
        assert result == "https://www.printables.com/model/123456-cool-vase"

    def test_without_slug(self) -> None:
        result = _model_url("789", None)
        assert result == "https://www.printables.com/model/789"

    def test_empty_slug_treated_as_no_slug(self) -> None:
        # empty string is falsy
        result = _model_url("100", "")
        assert result == "https://www.printables.com/model/100"


class TestDetectFormat:
    def test_stl(self) -> None:
        assert _detect_format("model.stl") == FileFormat.STL

    def test_stl_uppercase(self) -> None:
        assert _detect_format("MODEL.STL") == FileFormat.STL

    def test_obj(self) -> None:
        assert _detect_format("model.obj") == FileFormat.OBJ

    def test_step(self) -> None:
        assert _detect_format("design.step") == FileFormat.STEP

    def test_stp(self) -> None:
        assert _detect_format("design.stp") == FileFormat.STEP

    def test_three_mf(self) -> None:
        assert _detect_format("model.3mf") == FileFormat.THREE_MF

    def test_ply(self) -> None:
        assert _detect_format("scan.ply") == FileFormat.PLY

    def test_unknown(self) -> None:
        assert _detect_format("model.gcode") == FileFormat.OTHER

    def test_no_extension(self) -> None:
        assert _detect_format("noextension") == FileFormat.OTHER


class TestResolveFileUrl:
    """Regression tests: never use the preview PNG as the model file URL."""

    def test_preview_path_to_3mf(self) -> None:
        preview = (
            "media/prints/3119/stls/339223_f1e77d46-5e98-42a3-952a-68c77df9a101/"
            "gear_bearing_preview.png"
        )
        assert _resolve_file_url(preview, "gear_bearing.3mf") == (
            "https://media.printables.com/media/prints/3119/stls/"
            "339223_f1e77d46-5e98-42a3-952a-68c77df9a101/gear_bearing.3mf"
        )

    def test_preview_path_slug_differs_from_filename(self) -> None:
        preview = "media/prints/550127/stls/4464565_uuid/frame-125_preview.png"
        assert _resolve_file_url(preview, "Frame 125% size  2x.stl") == (
            "https://media.printables.com/media/prints/550127/stls/4464565_uuid/frame-125.stl"
        )

    def test_opaque_preview_hash_is_unresolvable(self) -> None:
        preview = "media/prints/550127/previews/2f8745c1641ff2d5e43b136f1ed764a6cf80b248.png"
        assert _resolve_file_url(preview, "Frame 100% 2X.stl") == ""

    def test_raw_image_preview_path_is_not_used(self) -> None:
        assert _resolve_file_url("media/prints/1/previews/thumb.png", "part.stl") == ""

    def test_raw_model_path_preserved(self) -> None:
        assert _resolve_file_url("stls/vase.stl", "vase.stl") == (
            "https://media.printables.com/stls/vase.stl"
        )

    def test_absolute_url(self) -> None:
        assert (
            _resolve_file_url(
                "https://media.printables.com/media/prints/1/stls/x/part_preview.png",
                "part.stl",
            )
            == "https://media.printables.com/media/prints/1/stls/x/part.stl"
        )

    def test_empty_returns_empty(self) -> None:
        assert _resolve_file_url(None, "part.stl") == ""
        assert _resolve_file_url("", "part.stl") == ""

    def test_absolute_preview_url_without_suffix_is_rejected(self) -> None:
        assert (
            _resolve_file_url(
                "https://media.printables.com/media/prints/1/previews/abc123.png",
                "part.stl",
            )
            == ""
        )

    def test_preview_suffix_case_insensitive(self) -> None:
        preview = "media/prints/1/stls/x/Part_PREVIEW.PNG"
        assert _resolve_file_url(preview, "Part.STL") == (
            "https://media.printables.com/media/prints/1/stls/x/Part.stl"
        )

    def test_preview_with_query_string_resolves_without_query(self) -> None:
        preview = "media/prints/1/stls/x/part_preview.png?token=abc"
        assert _resolve_file_url(preview, "part.stl") == (
            "https://media.printables.com/media/prints/1/stls/x/part.stl"
        )

    def test_filename_without_extension_is_not_resolved_to_png(self) -> None:
        assert _resolve_file_url("media/prints/1/stls/x/part_preview.png", "part") == ""

    def test_image_filename_extension_is_rejected(self) -> None:
        assert _resolve_file_url("media/prints/1/stls/x/part_preview.png", "part.png") == ""

    @pytest.mark.parametrize(
        ("filename", "expected_ext"),
        [
            ("model.3mf", "3mf"),
            ("model.step", "step"),
            ("model.obj", "obj"),
            ("archive.zip", "zip"),
        ],
    )
    def test_resolves_non_stl_model_extensions(self, filename: str, expected_ext: str) -> None:
        preview = "media/prints/1/stls/x/model_preview.png"
        assert _resolve_file_url(preview, filename) == (
            f"https://media.printables.com/media/prints/1/stls/x/model.{expected_ext}"
        )


# ---------------------------------------------------------------------------
# is_available
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_is_available() -> None:
    """PrintablesSource is always available (no auth required)."""
    source = PrintablesSource()
    assert await source.is_available() is True


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_search_returns_results(httpx_mock) -> None:
    """search() parses a well-formed GraphQL response into SearchResult objects."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    results = await source.search("vase", limit=10)

    assert len(results) == 2

    first = results[0]
    assert isinstance(first, SearchResult)
    assert first.id == "123456"
    assert first.source == SourceName.PRINTABLES
    assert first.title == "Cool Vase"
    assert first.description == "A cool vase for flowers"
    assert first.url == "https://www.printables.com/model/123456-cool-vase"
    assert first.thumbnail_url == "https://media.printables.com/cache/preview/abc/thumbnail.jpg"
    assert first.creator == "maker123"
    assert first.likes == 42
    assert first.downloads == 150
    assert first.tags == ["vase", "home"]

    second = results[1]
    assert second.id == "789"
    assert second.title == "Simple Bracket"
    assert second.description is None
    assert second.thumbnail_url is None
    assert second.tags == []


@pytest.mark.asyncio
async def test_search_empty_results(httpx_mock) -> None:
    """search() returns empty list when the API returns no items."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"data": {"searchPrints2": {"items": []}}}),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    results = await source.search("nonexistent query xyz")
    assert results == []


@pytest.mark.asyncio
async def test_search_http_error_returns_empty(httpx_mock) -> None:
    """search() returns empty list on HTTP 500 (unofficial API can break anytime).

    The HTTPClient retries 500s up to 3 times, so we register 3 responses.
    """
    for _ in range(3):
        httpx_mock.add_response(
            url=GRAPHQL_URL,
            method="POST",
            status_code=500,
            content=b"Internal Server Error",
        )

    source = PrintablesSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_network_error_returns_empty(httpx_mock) -> None:
    """search() returns empty list on connection/network failure."""
    httpx_mock.add_exception(httpx.ConnectError("connection refused"))

    source = PrintablesSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_malformed_response_returns_empty(httpx_mock) -> None:
    """search() returns empty list if the response shape is unexpected."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"unexpected": "shape"}),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    results = await source.search("robot")
    assert results == []


@pytest.mark.asyncio
async def test_search_source_id_format(httpx_mock) -> None:
    """search() results expose the correct source_id() format."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(SEARCH_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    results = await source.search("vase")
    assert results[0].source_id() == "printables:123456"


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_get_returns_model_detail(httpx_mock) -> None:
    """get() parses a well-formed GraphQL response into a ModelDetail."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    detail = await source.get("123456")

    assert isinstance(detail, ModelDetail)
    assert detail.id == "123456"
    assert detail.source == SourceName.PRINTABLES
    assert detail.title == "Cool Vase"
    assert detail.url == "https://www.printables.com/model/123456-cool-vase"
    assert detail.creator == "maker123"
    assert detail.likes == 42
    assert detail.downloads == 150
    assert detail.tags == ["vase", "home", "decor"]


@pytest.mark.asyncio
async def test_get_images(httpx_mock) -> None:
    """get() populates image URLs from the images array."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    detail = await source.get("123456")

    assert len(detail.images) == 2
    assert detail.images[0] == "https://media.printables.com/cache/preview/abc/thumb1.jpg"
    assert detail.images[1] == "https://media.printables.com/cache/preview/abc/thumb2.jpg"


@pytest.mark.asyncio
async def test_get_files(httpx_mock) -> None:
    """get() populates files with correct SourceFile instances."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    detail = await source.get("123456")

    assert len(detail.files) == 2

    stl_file = detail.files[0]
    assert stl_file.name == "vase.stl"
    assert stl_file.url == (
        "https://media.printables.com/media/prints/123456/stls/339222_abc/vase.stl"
    )
    assert "preview" not in stl_file.url.lower()
    assert stl_file.size_bytes == 204800
    assert stl_file.format == FileFormat.STL

    mf_file = detail.files[1]
    assert mf_file.name == "lid.3mf"
    assert mf_file.url == ""
    assert mf_file.format == FileFormat.THREE_MF
    assert mf_file.size_bytes is None


@pytest.mark.asyncio
async def test_get_opaque_preview_path_leaves_url_empty(httpx_mock) -> None:
    """Opaque preview hashes never leak the preview image URL as the model URL."""
    response = {
        "data": {
            "print": {
                "id": "550127",
                "name": "Gear fidget",
                "slug": "gear-fidget",
                "summary": None,
                "description": None,
                "images": [],
                "user": {"publicUsername": "maker"},
                "likesCount": 0,
                "downloadCount": 0,
                "stls": [
                    {
                        "name": "Frame 100% 2X.stl",
                        "filePreviewPath": "media/prints/550127/previews/abcdef123.png",
                        "fileSize": 1234,
                    }
                ],
                "tags": [],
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

    detail = await PrintablesSource().get("550127")
    assert len(detail.files) == 1
    assert detail.files[0].url == ""
    assert "preview" not in detail.files[0].url.lower()


@pytest.mark.asyncio
async def test_get_http_error_raises(httpx_mock) -> None:
    """get() raises ValueError on HTTP error."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=404,
        content=b"Not Found",
    )

    source = PrintablesSource()
    with pytest.raises(ValueError, match="Printables get"):
        await source.get("999999")


@pytest.mark.asyncio
async def test_get_null_print_raises(httpx_mock) -> None:
    """get() raises ValueError when the API returns null for the print."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes({"data": {"print": None}}),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    with pytest.raises(ValueError, match="not found"):
        await source.get("999999")


@pytest.mark.asyncio
async def test_get_url_construction_no_slug(httpx_mock) -> None:
    """get() builds the model URL correctly when slug is absent."""
    response = {
        "data": {
            "print": {
                "id": "555",
                "name": "Unnamed Model",
                "slug": None,
                "summary": None,
                "description": None,
                "images": [],
                "user": {"publicUsername": "user1"},
                "likesCount": 0,
                "downloadCount": 0,
                "stls": [],
                "tags": [],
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

    source = PrintablesSource()
    detail = await source.get("555")
    assert detail.url == "https://www.printables.com/model/555"


@pytest.mark.asyncio
async def test_get_source_name(httpx_mock) -> None:
    """get() always returns source=SourceName.PRINTABLES."""
    httpx_mock.add_response(
        url=GRAPHQL_URL,
        method="POST",
        status_code=200,
        content=_json_bytes(GET_RESPONSE),
        headers={"Content-Type": "application/json"},
    )

    source = PrintablesSource()
    detail = await source.get("123456")
    assert detail.source == SourceName.PRINTABLES


# ---------------------------------------------------------------------------
# Auth: bearer token sent when printables_token configured
# ---------------------------------------------------------------------------


class TestPrintablesAuth:
    def test_search_sends_bearer_token_when_set(self, httpx_mock, monkeypatch) -> None:
        """Search includes Authorization header when printables_token is set."""

        monkeypatch.setattr(
            "stlhunt.config._config_instance",
            type(
                "C",
                (),
                {
                    "printables_token": "tok123",
                    "printables_session_cookie": None,
                    "get_proxy_url": lambda self, for_source=None: None,
                },
            )(),
        )
        httpx_mock.add_response(url=GRAPHQL_URL, json=SEARCH_RESPONSE)
        import asyncio

        results = asyncio.run(PrintablesSource().search("vase", limit=5))
        assert len(results) == 2
        request = httpx_mock.get_requests()[0]
        assert request.headers.get("authorization") == "Bearer tok123"

    def test_search_no_auth_header_when_unset(self, httpx_mock, monkeypatch) -> None:
        """Search sends no Authorization header without printables_token."""
        monkeypatch.setattr(
            "stlhunt.config._config_instance",
            type(
                "C",
                (),
                {
                    "printables_token": None,
                    "printables_session_cookie": None,
                    "get_proxy_url": lambda self, for_source=None: None,
                },
            )(),
        )
        httpx_mock.add_response(url=GRAPHQL_URL, json=SEARCH_RESPONSE)
        import asyncio

        results = asyncio.run(PrintablesSource().search("vase", limit=5))
        assert len(results) == 2
        request = httpx_mock.get_requests()[0]
        assert "authorization" not in request.headers
