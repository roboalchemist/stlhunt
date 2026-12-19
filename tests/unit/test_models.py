"""Unit tests for stlhunt.models."""

from __future__ import annotations

import json

from stlhunt.models import FileFormat, ModelDetail, SearchResult, SourceFile, SourceName


class TestSourceIdMethod:
    def test_source_id_thingiverse(self) -> None:
        result = SearchResult(
            id="12345",
            source=SourceName.THINGIVERSE,
            title="Cool Model",
            url="https://thingiverse.com/thing:12345",
        )
        assert result.source_id() == "thingiverse:12345"

    def test_source_id_printables(self) -> None:
        result = SearchResult(
            id="99",
            source=SourceName.PRINTABLES,
            title="Bracket",
            url="https://printables.com/model/99",
        )
        assert result.source_id() == "printables:99"

    def test_source_id_mmf(self) -> None:
        result = SearchResult(
            id="42",
            source=SourceName.MYMINIFACTORY,
            title="Miniature",
            url="https://myminifactory.com/object/42",
        )
        assert result.source_id() == "mmf:42"


class TestModelDetailInheritsSearchResult:
    def test_inherits_basic_fields(self) -> None:
        detail = ModelDetail(
            id="abc",
            source=SourceName.CULTS3D,
            title="My Model",
            url="https://cults3d.com/en/3d-model/abc",
            description="A great model",
            creator="designer",
            license="CC BY",
            likes=10,
            downloads=50,
        )
        assert detail.id == "abc"
        assert detail.source == SourceName.CULTS3D
        assert detail.title == "My Model"
        assert detail.description == "A great model"
        assert detail.creator == "designer"
        assert detail.license == "CC BY"
        assert detail.likes == 10
        assert detail.downloads == 50

    def test_source_id_method_inherited(self) -> None:
        detail = ModelDetail(
            id="xyz",
            source=SourceName.THANGS,
            title="Part",
            url="https://thangs.com/model/xyz",
        )
        assert detail.source_id() == "thangs:xyz"

    def test_model_detail_extra_fields(self) -> None:
        detail = ModelDetail(
            id="1",
            source=SourceName.PRINTABLES,
            title="Vase",
            url="https://printables.com/model/1",
            files=[],
            images=["https://example.com/img1.jpg"],
        )
        assert detail.files == []
        assert detail.images == ["https://example.com/img1.jpg"]

    def test_defaults(self) -> None:
        detail = ModelDetail(
            id="1",
            source=SourceName.THINGIVERSE,
            title="Thing",
            url="https://thingiverse.com/thing:1",
        )
        assert detail.files == []
        assert detail.images == []
        assert detail.tags == []
        assert detail.likes == 0
        assert detail.downloads == 0
        assert detail.created_at is None
        assert detail.price is None
        assert detail.currency is None
        assert detail.is_free is None
        assert detail.open_priced is False


class TestPriceMetadata:
    def test_search_result_price_defaults(self) -> None:
        result = SearchResult(
            id="abc",
            source=SourceName.THINGIVERSE,
            title="Thing",
            url="https://thingiverse.com/thing:abc",
        )
        assert result.price is None
        assert result.currency is None
        assert result.is_free is None
        assert result.open_priced is False

    def test_search_result_free_price_serializes(self) -> None:
        result = SearchResult(
            id="cool-robot",
            source=SourceName.CULTS3D,
            title="Cool Robot",
            url="https://cults3d.com/en/3d-model/art/cool-robot",
            price=0.0,
            currency="EUR",
            is_free=True,
            open_priced=False,
        )
        data = result.model_dump(mode="json")
        assert data["price"] == 0.0
        assert data["currency"] == "EUR"
        assert data["is_free"] is True
        assert data["open_priced"] is False

    def test_search_result_paid_price_json_round_trip(self) -> None:
        result = SearchResult(
            id="paid",
            source=SourceName.CULTS3D,
            title="Paid Model",
            url="https://cults3d.com/en/3d-model/paid",
            price=9.34,
            currency="EUR",
            is_free=False,
            open_priced=True,
        )
        raw = result.model_dump_json()
        data = json.loads(raw)
        assert data["price"] == 9.34
        assert data["currency"] == "EUR"
        assert data["is_free"] is False
        assert data["open_priced"] is True

    def test_model_detail_inherits_price_fields(self) -> None:
        detail = ModelDetail(
            id="1",
            source=SourceName.CULTS3D,
            title="Vase",
            url="https://cults3d.com/en/3d-model/vase",
            price=5.0,
            currency="EUR",
            is_free=False,
            open_priced=False,
        )
        assert detail.price == 5.0
        assert detail.currency == "EUR"
        assert detail.is_free is False
        assert detail.open_priced is False


class TestFileFormatEnum:
    def test_stl_value(self) -> None:
        assert FileFormat.STL == "stl"
        assert FileFormat.STL.value == "stl"

    def test_obj_value(self) -> None:
        assert FileFormat.OBJ == "obj"

    def test_step_value(self) -> None:
        assert FileFormat.STEP == "step"

    def test_three_mf_value(self) -> None:
        assert FileFormat.THREE_MF == "3mf"

    def test_ply_value(self) -> None:
        assert FileFormat.PLY == "ply"

    def test_other_value(self) -> None:
        assert FileFormat.OTHER == "other"

    def test_is_str_subclass(self) -> None:
        assert isinstance(FileFormat.STL, str)


class TestSourceFileModel:
    def test_minimal_construction(self) -> None:
        f = SourceFile(name="model.stl", url="https://example.com/model.stl")
        assert f.name == "model.stl"
        assert f.url == "https://example.com/model.stl"
        assert f.size_bytes is None
        assert f.format == FileFormat.OTHER

    def test_full_construction(self) -> None:
        f = SourceFile(
            name="design.3mf",
            url="https://example.com/design.3mf",
            size_bytes=1024,
            format=FileFormat.THREE_MF,
        )
        assert f.size_bytes == 1024
        assert f.format == FileFormat.THREE_MF

    def test_format_default_is_other(self) -> None:
        f = SourceFile(name="x.bin", url="https://example.com/x.bin")
        assert f.format == FileFormat.OTHER
