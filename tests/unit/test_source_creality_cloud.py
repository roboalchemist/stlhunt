"""Unit tests for stlhunt.sources.creality_cloud."""

from __future__ import annotations

import json
from datetime import UTC, datetime

import httpx
import pytest

from stlhunt.models import ModelDetail, SearchResult, SourceName
from stlhunt.sources import SOURCES, get_source
from stlhunt.sources.creality_cloud import (
    DETAIL_URL,
    NO_FILES_NOTE,
    SEARCH_URL,
    CrealityCloudSource,
    _clean_description,
    _model_url,
)


def _json_bytes(data: dict) -> bytes:
    return json.dumps(data).encode()


SEARCH_RESPONSE = {
    "code": 0,
    "msg": "success",
    "reqId": "test-req",
    "result": {
        "list": [
            {
                "id": "6619164e408e4e7ff6985997",
                "groupName": "Test boat",
                "urlAlias": "test-boat",
                "createTime": 1712920142,
                "likeCount": 2796,
                "downloadCount": 54156,
                "license": "CC BY",
                "covers": [
                    {
                        "url": "https://pic2-cdn.creality.com/comp/model/cover.webp",
                        "originUrl": "https://pic2-cdn.creality.com/model/cover.jpg",
                    }
                ],
                "userInfo": {"userId": 123, "nickName": "Banana1man0"},
                "categoryName": "Test Models",
                "tags": [{"name": "water"}, {"name": "fun"}],
            },
            {
                "id": "67fea18283894a7c1791a4e9",
                "groupName": "one piece benchy",
                "urlAlias": "one-piece-benchy",
                "createTime": 1744740738,
                "likeCount": 1320,
                "downloadCount": 0,
                "covers": None,
                "userInfo": None,
                "tags": None,
            },
            {
                "id": "ad-1",
                "groupName": "Sponsored product",
                "isProductAd": True,
            },
            {
                "id": "bad-item",
                "groupName": "broken",
                "covers": "not-a-list",
                "userInfo": "not-a-dict",
            },
        ],
        "count": 1000,
    },
}

DETAIL_RESPONSE = {
    "code": 0,
    "msg": "ok",
    "reqId": "test-req",
    "result": {
        "groupItem": {
            "id": "6619164e408e4e7ff6985997",
            "groupName": "Test boat",
            "urlAlias": "test-boat",
            "createTime": 1712920142,
            "likeCount": 2796,
            "downloadCount": 54156,
            "license": "CC BY",
            "groupDesc": (
                '<div class="editor-item">This is her to test your 3D printer'
                "<br/>Line two &amp; more</div>"
            ),
            "covers": [
                {"url": "https://pic2-cdn.creality.com/model/cover1.webp"},
                {"url": "https://pic2-cdn.creality.com/model/cover2.webp"},
                {"url": "https://pic2-cdn.creality.com/model/cover1.webp"},
            ],
            "userInfo": {"userId": 123, "nickName": "Banana1man0"},
            "categoryName": "Test Models",
            "categories": [
                {"id": "1645", "name": "Test Models", "enName": "Test Models"},
                {"id": "1731", "name": "3D Printers", "enName": "3D Printers"},
            ],
            "tags": [{"name": "water"}, {"name": "fun"}, {"name": "water"}],
            "model3mfCount": 115,
            "modelCount": 1,
            "printCountTotal": 18708,
            "pv": 197153,
            "shareId": "72631647",
            "isPay": False,
            "model3mfList": [
                {"id": "3mf-1", "thumbnail": "https://pic2-cdn.creality.com/pic/thumb.png"}
            ],
        },
        "modelList": [],
        "secondModelList": [
            {
                "id": "68e6fa4d205482247d52034f",
                "groupName": "Half A Benchy",
                "urlAlias": "half-a-benchy",
            },
            {"id": "missing-title"},
        ],
    },
}


class TestHelpers:
    def test_model_url_prefers_alias(self) -> None:
        assert (
            _model_url("6619164e408e4e7ff6985997", "test-boat")
            == "https://www.crealitycloud.com/model-detail/test-boat"
        )

    def test_model_url_falls_back_to_id(self) -> None:
        assert (
            _model_url("6619164e408e4e7ff6985997")
            == "https://www.crealitycloud.com/model-detail/6619164e408e4e7ff6985997"
        )

    def test_model_url_quotes_alias(self) -> None:
        assert _model_url("id", "a b/c") == "https://www.crealitycloud.com/model-detail/a%20b%2Fc"

    def test_clean_description_strips_html_and_unescapes(self) -> None:
        raw = '<div class="editor-item">Hello<br/>World &amp; friends</div>'
        assert _clean_description(raw) == "Hello\nWorld & friends"

    def test_clean_description_none_and_empty(self) -> None:
        assert _clean_description(None) is None
        assert _clean_description("") is None
        assert _clean_description("<div></div>") is None


class TestAvailabilityAndRegistry:
    def test_registered_and_page_sizes(self) -> None:
        assert SOURCES[SourceName.CREALITYCLOUD] is CrealityCloudSource
        src = get_source(SourceName.CREALITYCLOUD)
        assert isinstance(src, CrealityCloudSource)
        assert src.default_page_size == 20
        assert src.max_page_size == 1000
        assert src.resolve_limit(None) == 20
        assert src.request_page_size(None) == 20
        assert src.request_page_size(5000) == 1000

    @pytest.mark.asyncio
    async def test_is_available(self) -> None:
        assert await CrealityCloudSource().is_available() is True


class TestSearch:
    @pytest.mark.asyncio
    async def test_search_parses_results(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes(SEARCH_RESPONSE),
            headers={"Content-Type": "application/json"},
        )

        results = await CrealityCloudSource().search("benchy")

        assert len(results) == 3  # ad skipped; malformed item still parses gracefully
        first = results[0]
        assert isinstance(first, SearchResult)
        assert first.id == "6619164e408e4e7ff6985997"
        assert first.source == SourceName.CREALITYCLOUD
        assert first.title == "Test boat"
        assert first.url == "https://www.crealitycloud.com/model-detail/test-boat"
        assert first.thumbnail_url == "https://pic2-cdn.creality.com/comp/model/cover.webp"
        assert first.creator == "Banana1man0"
        assert first.likes == 2796
        assert first.downloads == 54156
        assert first.license == "CC BY"
        assert first.created_at == datetime(2024, 4, 12, 11, 9, 2, tzinfo=UTC)
        assert first.tags == ["water", "fun"]
        assert first.source_id() == "crealitycloud:6619164e408e4e7ff6985997"

        second = results[1]
        assert second.id == "67fea18283894a7c1791a4e9"
        assert second.title == "one piece benchy"
        assert second.url == "https://www.crealitycloud.com/model-detail/one-piece-benchy"
        assert second.thumbnail_url is None
        assert second.creator is None
        assert second.likes == 1320
        assert second.downloads == 0
        assert second.tags == []

    @pytest.mark.asyncio
    async def test_search_request_payload_and_headers(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes({"code": 0, "result": {"list": []}}),
        )

        await CrealityCloudSource().search("benchy")

        request = httpx_mock.get_requests()[0]
        assert str(request.url) == SEARCH_URL
        assert request.method == "POST"
        payload = json.loads(request.content)
        assert payload["keyword"] == "benchy"
        assert payload["page"] == 1
        assert payload["pageSize"] == 20
        assert payload["siteCode"] == "US"
        assert request.headers["__CXY_APP_ID_"] == "cxy-gen2"
        assert request.headers["__CXY_PLATFORM_"] == "2"
        assert request.headers["language"] == "en"

    @pytest.mark.asyncio
    async def test_search_explicit_limit_sets_page_size(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes({"code": 0, "result": {"list": []}}),
        )
        await CrealityCloudSource().search("vase", limit=50)
        payload = json.loads(httpx_mock.get_requests()[0].content)
        assert payload["pageSize"] == 50

    @pytest.mark.asyncio
    async def test_search_limit_capped_at_server_max(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes({"code": 0, "result": {"list": []}}),
        )
        await CrealityCloudSource().search("vase", limit=5000)
        payload = json.loads(httpx_mock.get_requests()[0].content)
        assert payload["pageSize"] == 1000

    @pytest.mark.asyncio
    async def test_search_slices_to_limit(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes(SEARCH_RESPONSE),
        )
        results = await CrealityCloudSource().search("benchy", limit=1)
        assert len(results) == 1
        assert results[0].id == "6619164e408e4e7ff6985997"

    @pytest.mark.asyncio
    @pytest.mark.parametrize("limit", [0, -5])
    async def test_search_zero_or_negative_limit_no_request(self, httpx_mock, limit) -> None:
        results = await CrealityCloudSource().search("benchy", limit=limit)
        assert results == []
        assert httpx_mock.get_requests() == []

    @pytest.mark.asyncio
    async def test_search_api_error_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=SEARCH_URL,
            method="POST",
            status_code=200,
            content=_json_bytes({"code": 4, "msg": "Invalid Token"}),
        )
        assert await CrealityCloudSource().search("benchy") == []

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body",
        [
            {"code": 0, "result": None},
            {"code": 0, "result": {}},
            {"code": 0, "result": {"list": "not-a-list"}},
            {"code": 0},
            {"result": {"list": []}},
        ],
    )
    async def test_search_malformed_shape_returns_empty(self, httpx_mock, body) -> None:
        httpx_mock.add_response(url=SEARCH_URL, method="POST", json=body)
        assert await CrealityCloudSource().search("benchy") == []

    @pytest.mark.asyncio
    async def test_search_non_dict_json_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_URL, method="POST", json=[])
        assert await CrealityCloudSource().search("benchy") == []

    @pytest.mark.asyncio
    async def test_search_http_403_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_response(url=SEARCH_URL, method="POST", status_code=403, text="Forbidden")
        assert await CrealityCloudSource().search("benchy") == []

    @pytest.mark.asyncio
    async def test_search_http_500_retries_then_empty(self, httpx_mock) -> None:
        for _ in range(3):
            httpx_mock.add_response(
                url=SEARCH_URL, method="POST", status_code=500, text="Server Error"
            )
        assert await CrealityCloudSource().search("benchy") == []
        assert len(httpx_mock.get_requests()) == 3

    @pytest.mark.asyncio
    async def test_search_network_error_returns_empty(self, httpx_mock) -> None:
        httpx_mock.add_exception(httpx.ConnectError("connection refused"))
        assert await CrealityCloudSource().search("benchy") == []


class TestGet:
    @pytest.mark.asyncio
    async def test_get_parses_detail(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_URL,
            method="POST",
            status_code=200,
            content=_json_bytes(DETAIL_RESPONSE),
        )

        detail = await CrealityCloudSource().get("6619164e408e4e7ff6985997")

        assert isinstance(detail, ModelDetail)
        assert detail.id == "6619164e408e4e7ff6985997"
        assert detail.source == SourceName.CREALITYCLOUD
        assert detail.title == "Test boat"
        assert detail.url == "https://www.crealitycloud.com/model-detail/test-boat"
        assert detail.thumbnail_url == "https://pic2-cdn.creality.com/model/cover1.webp"
        assert detail.images == [
            "https://pic2-cdn.creality.com/model/cover1.webp",
            "https://pic2-cdn.creality.com/model/cover2.webp",
        ]
        assert detail.creator == "Banana1man0"
        assert detail.likes == 2796
        assert detail.downloads == 54156
        assert detail.license == "CC BY"
        assert detail.tags == ["water", "fun"]
        assert detail.categories == ["Test Models", "3D Printers"]
        assert detail.created_at == datetime(2024, 4, 12, 11, 9, 2, tzinfo=UTC)
        assert detail.description is not None
        assert "This is her to test your 3D printer" in detail.description
        assert "Line two & more" in detail.description
        assert NO_FILES_NOTE in detail.description
        assert detail.files == []
        assert detail.metadata["model3mf_count"] == 115
        assert detail.metadata["share_id"] == "72631647"
        assert detail.metadata["is_paid"] is False
        assert detail.related_models == [
            {
                "id": "68e6fa4d205482247d52034f",
                "title": "Half A Benchy",
                "url": "https://www.crealitycloud.com/model-detail/half-a-benchy",
            },
            {
                "id": "missing-title",
                "title": "",
                "url": "https://www.crealitycloud.com/model-detail/missing-title",
            },
        ]

        request = httpx_mock.get_requests()[0]
        assert str(request.url) == DETAIL_URL
        assert json.loads(request.content) == {"id": "6619164e408e4e7ff6985997"}
        assert request.headers["__CXY_APP_ID_"] == "cxy-gen2"

    @pytest.mark.asyncio
    async def test_get_by_alias(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_URL,
            method="POST",
            status_code=200,
            content=_json_bytes(DETAIL_RESPONSE),
        )
        detail = await CrealityCloudSource().get("test-boat")
        assert detail.id == "6619164e408e4e7ff6985997"
        assert detail.url == "https://www.crealitycloud.com/model-detail/test-boat"
        assert json.loads(httpx_mock.get_requests()[0].content) == {"id": "test-boat"}

    @pytest.mark.asyncio
    async def test_get_thumbnail_fallback_from_3mf(self, httpx_mock) -> None:
        response = {
            "code": 0,
            "result": {
                "groupItem": {
                    "id": "abc",
                    "groupName": "No cover model",
                    "covers": [],
                    "model3mfList": [
                        {"id": "x", "thumbnail": "https://pic2-cdn.creality.com/pic/thumb.png"}
                    ],
                }
            },
        }
        httpx_mock.add_response(url=DETAIL_URL, method="POST", json=response)
        detail = await CrealityCloudSource().get("abc")
        assert detail.thumbnail_url == "https://pic2-cdn.creality.com/pic/thumb.png"
        assert detail.images == ["https://pic2-cdn.creality.com/pic/thumb.png"]
        assert detail.url == "https://www.crealitycloud.com/model-detail/abc"
        assert detail.description == NO_FILES_NOTE
        assert detail.tags == []
        assert detail.categories == []
        assert detail.creator is None

    @pytest.mark.asyncio
    async def test_get_deleted_model_raises_not_found(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_URL,
            method="POST",
            status_code=200,
            json={"code": 512, "msg": "The model has been deleted"},
        )
        with pytest.raises(ValueError, match="not found"):
            await CrealityCloudSource().get("missing")

    @pytest.mark.asyncio
    async def test_get_other_api_error_raises(self, httpx_mock) -> None:
        httpx_mock.add_response(
            url=DETAIL_URL,
            method="POST",
            status_code=200,
            json={"code": 4, "msg": "Invalid Token"},
        )
        with pytest.raises(ValueError, match="API error 4"):
            await CrealityCloudSource().get("abc")

    @pytest.mark.asyncio
    async def test_get_http_404_raises_not_found(self, httpx_mock) -> None:
        httpx_mock.add_response(url=DETAIL_URL, method="POST", status_code=404, text="Not Found")
        with pytest.raises(ValueError, match="not found"):
            await CrealityCloudSource().get("abc")

    @pytest.mark.asyncio
    async def test_get_http_500_retries_and_raises(self, httpx_mock) -> None:
        for _ in range(3):
            httpx_mock.add_response(
                url=DETAIL_URL, method="POST", status_code=500, text="Server Error"
            )
        with pytest.raises(ValueError, match="Creality Cloud get"):
            await CrealityCloudSource().get("abc")
        assert len(httpx_mock.get_requests()) == 3

    @pytest.mark.asyncio
    async def test_get_network_error_raises(self, httpx_mock) -> None:
        httpx_mock.add_exception(httpx.ConnectError("connection refused"))
        with pytest.raises(ValueError, match="Creality Cloud get"):
            await CrealityCloudSource().get("abc")

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "body",
        [
            [],
            {"code": 0, "result": None},
            {"code": 0, "result": {}},
            {"code": 0, "result": {"groupItem": None}},
        ],
    )
    async def test_get_malformed_response_raises(self, httpx_mock, body) -> None:
        httpx_mock.add_response(url=DETAIL_URL, method="POST", json=body)
        with pytest.raises(ValueError):
            await CrealityCloudSource().get("abc")


class TestCliRefParsing:
    def test_parse_model_detail_url(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref(
            "https://www.crealitycloud.com/model-detail/test-boat?source=1"
        )
        assert source_name == SourceName.CREALITYCLOUD
        assert model_id == "test-boat"

    def test_parse_localized_model_detail_url(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref(
            "https://www.crealitycloud.com/en/model-detail/benchy-alias"
        )
        assert source_name == SourceName.CREALITYCLOUD
        assert model_id == "benchy-alias"

    def test_parse_source_id(self) -> None:
        from stlhunt.main import _parse_ref

        source_name, model_id = _parse_ref("crealitycloud:6619164e408e4e7ff6985997")
        assert source_name == SourceName.CREALITYCLOUD
        assert model_id == "6619164e408e4e7ff6985997"
