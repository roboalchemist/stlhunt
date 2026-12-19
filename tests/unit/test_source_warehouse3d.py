"""Unit tests for stlhunt.sources.warehouse3d (SketchUp 3D Warehouse)."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime

import httpx
import pytest

from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceName
from stlhunt.sources import SOURCES, get_source
from stlhunt.sources.warehouse3d import (
    ENTITIES_URL,
    MODEL_BASE,
    NO_FILES_NOTE,
    ThreeDWarehouseSource,
    Warehouse3DSource,
    _clean_description,
    _model_url,
    _normalize_model_id,
    _parse_datetime,
)

SEARCH_PATTERN = re.compile(rf"^{re.escape(ENTITIES_URL)}\?.*$")
DETAIL_PATTERN = re.compile(rf"^{re.escape(ENTITIES_URL)}/[^?]+\?.*$")

MODEL_ID = "016e4c1d-8a8b-4621-a596-6808d2f79e76"
MODEL_ID_TWO = "114dc851052b3a5117a9c73bc17b0072"


def _binary(name: str, ext: str = "jpeg", *, public: bool = True, size: int = 1234) -> dict:
    path = "public" if public else "restricted"
    return {
        "id": f"bin-{name}",
        "contentUrl": f"https://download-warehouse.sketchup.com/warehouse/v1.0/content/{path}/{name}",
        "url": f"{ENTITIES_URL}/{MODEL_ID}/binaries/{name}?download=true",
        "ext": ext,
        "fileSize": size,
        "name": name,
        "originalFileName": name if name.lower().endswith(f".{ext}") else f"{name}.{ext}",
        "isMetadata": False,
    }


SEARCH_RESPONSE = {
    "entries": [
        {
            "id": MODEL_ID,
            "title": "Organic Chair",
            "description": "Made with <b>Artisan</b><br>and SketchUp",
            "creator": {"id": "u1", "displayName": "Arian ULLAH"},
            "createTime": "2017-03-16 18:25:14.000",
            "downloads": 48388,
            "reviewCount": 142,
            "views": 30959,
            "tags": ["chair", "furniture", "chair"],
            "binaries": {
                "bot_st": _binary("small.jpg", size=9628),
                "bot_st_wp": _binary("small.webp", size=5308),
                "bot_lt_wp": _binary("large.webp", size=14092),
                "s21": _binary("model.skp", "skp", public=False, size=2163236),
            },
        },
        {
            "id": MODEL_ID_TWO,
            "title": "Simple Table",
            "creator": None,
            "binaries": None,
            "tags": None,
            "likeCount": 27,
        },
        {
            # Missing id -> skipped
            "title": "Broken entry",
        },
    ],
    "startRow": 1,
    "total": 2,
    "endRow": 2,
}


DETAIL_RESPONSE = {
    "id": MODEL_ID,
    "title": "Organic Chair",
    "description": "Made with Artisan and SketchUp UV",
    "creator": {"id": "u1", "displayName": "Arian ULLAH"},
    "createTime": "2017-03-16 18:25:14.000",
    "modifyTime": "2017-07-01 20:56:49.000",
    "contentType": "3dw",
    "type": "SKETCHUP_MODEL",
    "downloads": 48388,
    "views": 30959,
    "reviewCount": 142,
    "commentCount": 3,
    "materialCount": 1,
    "copyright": "© Arian ULLAH",
    "tags": ["chair", "furniture"],
    "attributes": {
        "skp": {
            "polygons": {"dataType": "int", "value": 4040},
            "clientVersion": {"dataType": "string", "value": "p17.2.2555"},
        },
        "categories": {
            "domain": {"dataType": "string", "value": "Furniture"},
            "subdomain": {"dataType": "string", "value": "Residential"},
        },
    },
    "binaries": {
        "bot_st_wp": _binary("small.webp"),
        "bot_lt_wp": _binary("large.webp"),
        "custom_st": _binary("custom.jpg"),
        "bot_st_wp_or45_x": _binary("orbit45.jpg"),
        "bot_st_wp_or0_x": _binary("orbit0.jpg"),
        "s21": _binary("Organic+chair.skp", "skp", public=False, size=2163236),
        "source_skp": _binary("Organic+chair.skp", "skp", public=False, size=2227955),
        "zip": _binary("Organic+chair.zip", "zip", public=False, size=390346),
        "glb": _binary("Organic+chair.glb", "glb", public=True, size=192860),
        "usdz": _binary("Organic+chair.usdz", "usdz", public=True, size=451246),
        "custom_ft": _binary("featured.jpg"),
    },
}


class TestHelpers:
    def test_model_url(self) -> None:
        assert _model_url(MODEL_ID) == f"{MODEL_BASE}/{MODEL_ID}"

    def test_clean_description(self) -> None:
        assert _clean_description("Made with <b>Artisan</b><br>and SketchUp") == (
            "Made with Artisan\nand SketchUp"
        )
        assert _clean_description("<div>Hi &amp; bye</div>") == "Hi & bye"
        assert _clean_description(None) is None
        assert _clean_description("  ") is None

    def test_parse_datetime(self) -> None:
        assert _parse_datetime("2017-03-16 18:25:14.000") == datetime(
            2017, 3, 16, 18, 25, 14, tzinfo=UTC
        )
        assert _parse_datetime("2020-07-13T02:25:55.387Z") == datetime(
            2020, 7, 13, 2, 25, 55, 387000, tzinfo=UTC
        )
        assert _parse_datetime("not-a-date") is None
        assert _parse_datetime(None) is None

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            (MODEL_ID, MODEL_ID),
            (f"3dwarehouse:{MODEL_ID}", MODEL_ID),
            (f"{MODEL_BASE}/{MODEL_ID}", MODEL_ID),
            (f"{MODEL_BASE}/{MODEL_ID}/organic-chair?foo=1", MODEL_ID),
            (f"https://3dwarehouse.sketchup.com/details?mid={MODEL_ID}", MODEL_ID),
            (f"https://3dwarehouse.sketchup.com/en/embed?mid={MODEL_ID}", MODEL_ID),
        ],
    )
    def test_normalize_model_id(self, value: str, expected: str) -> None:
        assert _normalize_model_id(value) == expected

    @pytest.mark.parametrize(
        "value", ["", "   ", "3dwarehouse:", "https://3dwarehouse.sketchup.com/model/"]
    )
    def test_normalize_model_id_invalid(self, value: str) -> None:
        with pytest.raises(ValueError, match="Invalid 3D Warehouse model id"):
            _normalize_model_id(value)


class TestAvailabilityAndRegistry:
    def test_registered_and_page_sizes(self) -> None:
        assert SOURCES[SourceName.WAREHOUSE3D] is Warehouse3DSource
        assert ThreeDWarehouseSource is Warehouse3DSource
        assert SourceName("3dwarehouse") is SourceName.WAREHOUSE3D
        src = get_source(SourceName.WAREHOUSE3D)
        assert isinstance(src, Warehouse3DSource)
        assert src.default_page_size == 64
        assert src.max_page_size == 1000
        assert src.resolve_limit(None) == 64
        assert src.resolve_limit(5) == 5
        assert src.request_page_size(None) == 64
        assert src.request_page_size(100) == 100
        assert src.request_page_size(5000) == 1000

    @pytest.mark.asyncio
    async def test_is_available(self) -> None:
        assert await Warehouse3DSource().is_available() is True


class TestSearch:
    @pytest.mark.asyncio
    async def test_search_parses_results(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_PATTERN,
            status_code=200,
            content=json.dumps(SEARCH_RESPONSE).encode(),
            headers={"Content-Type": "application/json"},
        )

        results = await Warehouse3DSource().search("chair")

        assert len(results) == 2
        first = results[0]
        assert isinstance(first, SearchResult)
        assert first.id == MODEL_ID
        assert first.source == SourceName.WAREHOUSE3D
        assert first.title == "Organic Chair"
        assert first.description == "Made with Artisan\nand SketchUp"
        assert first.url == f"{MODEL_BASE}/{MODEL_ID}"
        assert first.thumbnail_url == (
            "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/small.webp"
        )
        assert first.creator == "Arian ULLAH"
        assert first.likes == 0
        assert first.downloads == 48388
        assert first.created_at == datetime(2017, 3, 16, 18, 25, 14, tzinfo=UTC)
        assert first.tags == ["chair", "furniture"]
        assert first.source_id() == f"3dwarehouse:{MODEL_ID}"

        second = results[1]
        assert second.id == MODEL_ID_TWO
        assert second.title == "Simple Table"
        assert second.thumbnail_url is None
        assert second.creator is None
        assert second.likes == 27
        assert second.tags == []
        assert second.description is None

    @pytest.mark.asyncio
    async def test_search_request_params(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_PATTERN,
            status_code=200,
            json={"entries": [], "total": 0},
        )

        await Warehouse3DSource().search("chair")

        request = httpx_mock.get_requests()[0]
        params = request.url.params
        assert str(request.url).split("?")[0] == ENTITIES_URL
        assert params["q"] == "chair"
        assert params["contentType"] == "3dw"
        assert params["offset"] == "0"
        assert params["count"] == "64"
        assert params["showBinaryMetadata"] == "true"
        assert params["recordEvent"] == "false"
        assert request.headers["Accept"] == "application/json, text/plain, */*"
        assert request.headers["Referer"] == "https://3dwarehouse.sketchup.com/"

    @pytest.mark.asyncio
    async def test_search_explicit_limit_sets_count(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json={"entries": []})
        await Warehouse3DSource().search("vase", limit=100)
        assert httpx_mock.get_requests()[0].url.params["count"] == "100"

    @pytest.mark.asyncio
    async def test_search_limit_capped_at_server_max(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json={"entries": []})
        await Warehouse3DSource().search("vase", limit=5000)
        assert httpx_mock.get_requests()[0].url.params["count"] == "1000"

    @pytest.mark.asyncio
    async def test_search_slices_to_limit(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json=SEARCH_RESPONSE)
        results = await Warehouse3DSource().search("chair", limit=1)
        assert [r.id for r in results] == [MODEL_ID]

    @pytest.mark.asyncio
    @pytest.mark.parametrize("limit", [0, -5])
    async def test_search_zero_or_negative_limit_no_request(self, httpx_mock, limit) -> None:
        assert await Warehouse3DSource().search("chair", limit=limit) == []
        assert httpx_mock.get_requests() == []

    @pytest.mark.asyncio
    async def test_search_empty_query_no_request(self, httpx_mock) -> None:
        assert await Warehouse3DSource().search("   ") == []
        assert httpx_mock.get_requests() == []

    @pytest.mark.asyncio
    async def test_search_paginates_using_offset(self, httpx_mock, monkeypatch) -> None:
        monkeypatch.setattr(Warehouse3DSource, "max_page_size", 2)
        page1 = {
            "entries": [
                {"id": "id-1", "title": "One"},
                {"id": "id-2", "title": "Two"},
            ],
            "total": 4,
        }
        page2 = {
            "entries": [
                {"id": "id-3", "title": "Three"},
                {"id": "id-4", "title": "Four"},
            ],
            "total": 4,
        }
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json=page1)
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json=page2)

        results = await Warehouse3DSource().search("part", limit=4)

        assert [r.id for r in results] == ["id-1", "id-2", "id-3", "id-4"]
        requests = httpx_mock.get_requests()
        assert len(requests) == 2
        assert requests[0].url.params["offset"] == "0"
        assert requests[1].url.params["offset"] == "2"
        assert requests[1].url.params["count"] == "2"

    @pytest.mark.asyncio
    async def test_search_stops_on_short_page(self, httpx_mock, monkeypatch) -> None:
        monkeypatch.setattr(Warehouse3DSource, "max_page_size", 10)
        httpx_mock.add_response(
            url=SEARCH_PATTERN,
            status_code=200,
            json={"entries": [{"id": "id-1", "title": "One"}], "total": 99},
        )
        results = await Warehouse3DSource().search("rare", limit=20)
        assert [r.id for r in results] == ["id-1"]
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    async def test_search_stops_at_total(self, httpx_mock, monkeypatch) -> None:
        monkeypatch.setattr(Warehouse3DSource, "max_page_size", 2)
        httpx_mock.add_response(
            url=SEARCH_PATTERN,
            status_code=200,
            json={
                "entries": [{"id": "id-1"}, {"id": "id-2"}],
                "total": 2,
            },
        )
        results = await Warehouse3DSource().search("part", limit=4)
        assert [r.id for r in results] == ["id-1", "id-2"]
        assert len(httpx_mock.get_requests()) == 1

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body",
        [
            [],
            {"entries": "not-a-list"},
            {"entries": []},
            {"entries": [None, {"id": "ok-1"}]},
        ],
    )
    async def test_search_malformed_shapes(self, httpx_mock, body) -> None:
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=200, json=body)
        results = await Warehouse3DSource().search("chair")
        if isinstance(body, dict) and body.get("entries") == [None, {"id": "ok-1"}]:
            assert [r.id for r in results] == ["ok-1"]
        else:
            assert results == []

    @pytest.mark.asyncio
    async def test_search_http_error_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_PATTERN, status_code=403, text="Forbidden")
        assert await Warehouse3DSource().search("chair") == []

    @pytest.mark.asyncio
    async def test_search_http_500_retries_then_empty(self, httpx_mock) -> None:
        for _ in range(3):
            httpx_mock.add_response(url=SEARCH_PATTERN, status_code=500, text="Server Error")
        assert await Warehouse3DSource().search("chair") == []
        assert len(httpx_mock.get_requests()) == 3

    @pytest.mark.asyncio
    async def test_search_network_error_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_exception(httpx.ConnectError("connection refused"))
        assert await Warehouse3DSource().search("chair") == []


class TestGet:
    @pytest.mark.asyncio
    async def test_get_parses_detail(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_PATTERN,
            status_code=200,
            content=json.dumps(DETAIL_RESPONSE).encode(),
            headers={"Content-Type": "application/json"},
        )

        detail = await Warehouse3DSource().get(MODEL_ID)

        assert isinstance(detail, ModelDetail)
        assert detail.id == MODEL_ID
        assert detail.source == SourceName.WAREHOUSE3D
        assert detail.title == "Organic Chair"
        assert detail.url == f"{MODEL_BASE}/{MODEL_ID}"
        assert detail.creator == "Arian ULLAH"
        assert detail.likes == 0
        assert detail.downloads == 48388
        assert detail.tags == ["chair", "furniture"]
        assert detail.created_at == datetime(2017, 3, 16, 18, 25, 14, tzinfo=UTC)
        assert detail.description is not None
        assert detail.description.startswith("Made with Artisan and SketchUp UV")
        assert NO_FILES_NOTE in detail.description
        assert [f.name for f in detail.files] == ["Organic+chair.glb", "Organic+chair.usdz"]
        assert detail.files[0].url == (
            "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/Organic+chair.glb"
        )
        assert detail.files[0].size_bytes == 192860
        assert detail.files[0].format == FileFormat.OTHER
        assert detail.files[1].url == (
            "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/Organic+chair.usdz"
        )
        assert detail.files[1].size_bytes == 451246
        # Restricted SKP/ZIP binaries are not exposed as downloadable files.
        assert all("/restricted/" not in f.url for f in detail.files)
        assert detail.categories == ["Furniture", "Residential"]
        assert detail.thumbnail_url == (
            "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/featured.jpg"
        )
        # custom_ft/custom_st/large/orbit images are deduplicated and ordered.
        assert detail.images[0].endswith("/public/featured.jpg")
        assert any(url.endswith("/public/large.webp") for url in detail.images)
        assert any(url.endswith("/public/orbit0.jpg") for url in detail.images)
        assert detail.metadata["review_count"] == 142
        assert detail.metadata["views"] == 30959
        assert detail.metadata["comment_count"] == 3
        assert detail.metadata["material_count"] == 1
        assert detail.metadata["copyright"] == "© Arian ULLAH"
        assert detail.metadata["polygons"] == 4040
        assert detail.metadata["sketchup_client_version"] == "p17.2.2555"
        binary_names = [b["name"] for b in detail.metadata["binaries"]]
        assert "s21" in binary_names
        assert "glb" in binary_names
        assert "usdz" in binary_names
        assert "bot_st_wp" not in binary_names
        glb = next(b for b in detail.metadata["binaries"] if b["name"] == "glb")
        assert glb["is_public"] is True
        skp = next(b for b in detail.metadata["binaries"] if b["name"] == "s21")
        assert skp["is_public"] is False

        request = httpx_mock.get_requests()[0]
        assert str(request.url).split("?")[0] == f"{ENTITIES_URL}/{MODEL_ID}"
        assert request.url.params["show"] == "all"
        assert request.url.params["showAttributes"] == "true"
        assert request.url.params["showBinaryMetadata"] == "true"

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "ref",
        [
            f"3dwarehouse:{MODEL_ID}",
            f"{MODEL_BASE}/{MODEL_ID}",
            f"{MODEL_BASE}/{MODEL_ID}/organic-chair",
            f"https://3dwarehouse.sketchup.com/details?mid={MODEL_ID}",
        ],
    )
    async def test_get_accepts_refs(self, httpx_mock, ref: str) -> None:
        httpx_mock.add_response(url=DETAIL_PATTERN, status_code=200, json=DETAIL_RESPONSE)
        detail = await Warehouse3DSource().get(ref)
        assert detail.id == MODEL_ID
        assert httpx_mock.get_requests()[0].url.path.endswith(f"/entities/{MODEL_ID}")

    @pytest.mark.asyncio
    async def test_get_minimal_entity_uses_defaults(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_PATTERN,
            status_code=200,
            json={"id": "abc", "title": "", "binaries": {}, "attributes": {}},
        )
        detail = await Warehouse3DSource().get("abc")
        assert detail.id == "abc"
        assert detail.title == ""
        assert detail.creator is None
        assert detail.likes == 0
        assert detail.tags == []
        assert detail.categories == []
        assert detail.images == []
        assert detail.thumbnail_url is None
        assert detail.description == NO_FILES_NOTE
        assert detail.metadata["binaries"] == []
        assert detail.metadata["review_count"] == 0
        assert detail.files == []

    @pytest.mark.asyncio
    async def test_get_files_ignores_restricted_and_image_binaries(self, httpx_mock) -> None:
        response = {
            "id": "model-1",
            "title": "Only Restricted",
            "binaries": {
                "bot_st_wp": _binary("small.webp"),
                "custom_ft": _binary("featured.jpg"),
                "s21": _binary("part.skp", "skp", public=False, size=10),
                "zip": _binary("part.zip", "zip", public=False, size=20),
                "trimBim": _binary("part.trb", "trb", public=False, size=30),
                "glb": _binary("part.glb", "glb", public=True, size=40),
                "usdz": _binary("part.usdz", "usdz", public=True, size=50),
                "stl": _binary("part.stl", "stl", public=True, size=60),
            },
        }
        httpx_mock.add_response(url=DETAIL_PATTERN, status_code=200, json=response)

        detail = await Warehouse3DSource().get("model-1")

        assert [f.name for f in detail.files] == ["part.glb", "part.usdz", "part.stl"]
        assert [f.size_bytes for f in detail.files] == [40, 50, 60]
        assert detail.files[2].format == FileFormat.STL

    @pytest.mark.asyncio
    async def test_get_files_fallback_names_when_original_missing(self, httpx_mock) -> None:
        response = {
            "id": "fallback-id",
            "title": "No Original Name",
            "binaries": {
                "glb": {
                    "ext": "glb",
                    "contentUrl": "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/glb-1",
                    "fileSize": 0,
                },
            },
        }
        httpx_mock.add_response(url=DETAIL_PATTERN, status_code=200, json=response)

        detail = await Warehouse3DSource().get("fallback-id")

        assert len(detail.files) == 1
        assert detail.files[0].name == "fallback-id.glb"
        assert detail.files[0].size_bytes is None

    @pytest.mark.asyncio
    async def test_get_not_found_404_raises(self, httpx_mock) -> None:
        httpx_mock.add_response(url=DETAIL_PATTERN, status_code=404, text="Not Found")
        with pytest.raises(ValueError, match="not found"):
            await Warehouse3DSource().get(MODEL_ID)

    @pytest.mark.asyncio
    async def test_get_missing_id_body_raises(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_PATTERN,
            status_code=200,
            json={"message": "Entity does not exist", "errorId": "OBJECT_DOES_NOT_EXIST"},
        )
        with pytest.raises(ValueError, match="not found"):
            await Warehouse3DSource().get(MODEL_ID)

    @pytest.mark.asyncio
    async def test_get_http_500_retries_and_raises(self, httpx_mock) -> None:
        for _ in range(3):
            httpx_mock.add_response(url=DETAIL_PATTERN, status_code=500, text="Server Error")
        with pytest.raises(ValueError, match="3D Warehouse get"):
            await Warehouse3DSource().get(MODEL_ID)
        assert len(httpx_mock.get_requests()) == 3

    @pytest.mark.asyncio
    async def test_get_network_error_raises(self, httpx_mock) -> None:
        httpx_mock.add_exception(httpx.ConnectError("connection refused"))
        with pytest.raises(ValueError, match="3D Warehouse get"):
            await Warehouse3DSource().get(MODEL_ID)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("body", [[], "not-a-dict", None])
    async def test_get_malformed_response_raises(self, httpx_mock, body) -> None:
        httpx_mock.add_response(url=DETAIL_PATTERN, status_code=200, json=body)
        with pytest.raises(ValueError):
            await Warehouse3DSource().get(MODEL_ID)

    @pytest.mark.asyncio
    async def test_get_invalid_id_raises_without_request(self, httpx_mock) -> None:
        with pytest.raises(ValueError, match="Invalid 3D Warehouse model id"):
            await Warehouse3DSource().get("")
        assert httpx_mock.get_requests() == []


class TestCliDownload:
    def test_download_public_warehouse3d_files(self, httpx_mock, tmp_path) -> None:
        from typer.testing import CliRunner

        from stlhunt.main import app

        httpx_mock.add_response(
            url=DETAIL_PATTERN,
            status_code=200,
            content=json.dumps(DETAIL_RESPONSE).encode(),
            headers={"Content-Type": "application/json"},
        )
        glb_url = "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/Organic+chair.glb"
        usdz_url = "https://download-warehouse.sketchup.com/warehouse/v1.0/content/public/Organic+chair.usdz"
        httpx_mock.add_response(url=glb_url, status_code=200, content=b"glTF-bytes")
        httpx_mock.add_response(url=usdz_url, status_code=200, content=b"usdz-bytes")

        runner = CliRunner()
        result = runner.invoke(
            app,
            [
                "download",
                f"3dwarehouse:{MODEL_ID}",
                "--dest",
                str(tmp_path),
                "--no-images",
                "--format",
                "json",
            ],
        )

        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        names = sorted(path.rsplit("/", 1)[-1] for path in payload["downloaded"])
        assert names == ["Organic+chair.glb", "Organic+chair.usdz"]
        model_dir = tmp_path / f"3dwarehouse_{MODEL_ID}"
        assert (model_dir / "Organic+chair.glb").read_bytes() == b"glTF-bytes"
        assert (model_dir / "Organic+chair.usdz").read_bytes() == b"usdz-bytes"
        # Only public binaries plus the detail endpoint were requested.
        assert len(httpx_mock.get_requests()) == 3


class TestCliRefParsing:
    def test_parse_model_url(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref(f"{MODEL_BASE}/{MODEL_ID}/organic-chair")
        assert source_name == SourceName.WAREHOUSE3D
        assert model_id == MODEL_ID

    def test_parse_legacy_mid_url(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref(
            f"https://3dwarehouse.sketchup.com/details?mid={MODEL_ID}&foo=bar"
        )
        assert source_name == SourceName.WAREHOUSE3D
        assert model_id == MODEL_ID

    def test_parse_source_id(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref(f"3dwarehouse:{MODEL_ID}")
        assert source_name == SourceName.WAREHOUSE3D
        assert model_id == MODEL_ID
