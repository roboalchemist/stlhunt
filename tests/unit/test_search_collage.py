"""Tests for search thumbnail collage generation."""

from __future__ import annotations

import io
import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from PIL import Image

from stlhunt.main import _default_search_page_dir, app
from stlhunt.models import SearchResult, SourceName
from tests.helpers import cli_runner, combined_output

runner = cli_runner()


def _png_bytes(color: str = "red", size: tuple[int, int] = (64, 48)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return buf.getvalue()


def _result(
    id: str,
    *,
    source: SourceName = SourceName.GRABCAD,
    title: str = "NEMA 17 Mount",
    thumbnail_url: str | None = "https://img.test/1.png",
) -> SearchResult:
    return SearchResult(
        id=id,
        source=source,
        title=title,
        url=f"https://example.com/{id}",
        thumbnail_url=thumbnail_url,
        creator="maker",
    )


def test_search_collage_generates_png_and_numbered_manifest(tmp_path: Path, httpx_mock) -> None:
    httpx_mock.add_response(url="https://img.test/1.png", content=_png_bytes("red"))
    httpx_mock.add_response(url="https://img.test/2.png", content=_png_bytes("blue"))
    results = [
        _result("a-1", title="First Model", thumbnail_url="https://img.test/1.png"),
        _result(
            "b-2",
            source=SourceName.PRINTABLES,
            title="Second Model",
            thumbnail_url="https://img.test/2.png",
        ),
    ]
    out = tmp_path / "nema17.png"
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=results)):
        result = runner.invoke(
            app,
            [
                "search",
                "NEMA17",
                "--source",
                "grabcad",
                "--limit",
                "2",
                "--format",
                "json",
                "--collage",
                str(out),
                "--collage-cols",
                "2",
                "--collage-size",
                "64",
            ],
        )
    assert result.exit_code == 0, result.output
    assert out.exists()
    manifest_path = tmp_path / "nema17_manifest.json"
    assert manifest_path.exists()
    manifest = json.loads(manifest_path.read_text())
    assert manifest["query"] == "NEMA17"
    assert manifest["result_count"] == 2
    assert [r["number"] for r in manifest["results"]] == [1, 2]
    assert manifest["results"][0]["id"] == "a-1"
    assert manifest["results"][0]["has_thumbnail"] is True
    assert manifest["results"][1]["source"] == "printables"
    img = Image.open(out)
    # 2 cols x 1 row with tight packing: width 2*(64+10)+3*8 = 172
    assert img.width == 172
    assert img.height < 106
    img.close()
    # JSON stdout remains valid JSON; collage path is reported on stderr/output
    stdout = getattr(result, "stdout", result.output)
    data = json.loads(stdout[stdout.index("[") : stdout.rindex("]") + 1])
    assert len(data) == 2


def test_search_collage_handles_missing_thumbnail_with_placeholder(
    tmp_path: Path, httpx_mock
) -> None:
    httpx_mock.add_response(url="https://img.test/1.png", content=_png_bytes("green"))
    results = [
        _result("no-thumb", thumbnail_url=None),
        _result("with-thumb", thumbnail_url="https://img.test/1.png"),
    ]
    out = tmp_path / "partial.png"
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=results)):
        result = runner.invoke(
            app,
            ["search", "NEMA17", "--source", "grabcad", "--collage", str(out)],
        )
    assert result.exit_code == 0, result.output
    assert out.exists()
    manifest = json.loads((tmp_path / "partial_manifest.json").read_text())
    assert manifest["results"][0]["has_thumbnail"] is False
    assert manifest["results"][0]["error"] == "no thumbnail_url"
    assert manifest["results"][1]["has_thumbnail"] is True
    assert "Collage:" in result.output
    # table includes matching row numbers
    assert "1" in result.output and "2" in result.output


def test_search_collage_no_results_does_not_create_file(tmp_path: Path) -> None:
    out = tmp_path / "none.png"
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[])):
        result = runner.invoke(
            app,
            ["search", "NEMA17", "--source", "grabcad", "--collage", str(out)],
        )
    assert result.exit_code == 0
    assert not out.exists()
    assert "No results" in combined_output(result)


@pytest.mark.asyncio
async def test_display_results_table_has_number_column() -> None:
    import typer
    from typer.testing import CliRunner as _CliRunner

    from stlhunt.main import _display_results

    tapp = typer.Typer()

    @tapp.command()
    def cmd() -> None:
        _display_results([_result("a-1")], "table")

    res = _CliRunner().invoke(tapp, [])
    assert res.exit_code == 0
    assert "1" in res.output
    assert "grabcad" in res.output


@pytest.mark.parametrize("source", list(SourceName))
def test_search_collage_generates_for_every_source(
    tmp_path: Path, httpx_mock, source: SourceName
) -> None:
    """Collage generation works for a SearchResult from every source site."""
    image_url = f"https://img.test/{source.value}.png"
    httpx_mock.add_response(url=image_url, content=_png_bytes("red"))
    result_item = _result(
        f"{source.value}-1",
        source=source,
        title=f"{source.value} model",
        thumbnail_url=image_url,
    )
    out = tmp_path / f"{source.value}.png"
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[result_item])):
        result = runner.invoke(
            app,
            [
                "search",
                "model",
                "--source",
                source.value,
                "--limit",
                "1",
                "--format",
                "json",
                "--collage",
                str(out),
                "--collage-cols",
                "1",
                "--collage-size",
                "64",
            ],
        )
    assert result.exit_code == 0, result.output
    assert out.exists()
    manifest = json.loads((tmp_path / f"{source.value}_manifest.json").read_text())
    assert manifest["result_count"] == 1
    assert manifest["results"][0]["source"] == source.value
    assert manifest["results"][0]["has_thumbnail"] is True
    assert manifest["results"][0]["error"] is None
    img = Image.open(out)
    assert img.width > 0 and img.height > 0
    img.close()


@pytest.mark.parametrize("source", list(SourceName))
def test_search_collage_placeholder_for_every_source_without_thumbnail(
    tmp_path: Path, source: SourceName
) -> None:
    """Every source falls back to a placeholder when a result has no thumbnail."""
    result_item = _result(
        f"{source.value}-no-thumb",
        source=source,
        title=f"{source.value} missing image",
        thumbnail_url=None,
    )
    out = tmp_path / f"{source.value}_placeholder.png"
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=[result_item])):
        result = runner.invoke(
            app,
            [
                "search",
                "model",
                "--source",
                source.value,
                "--limit",
                "1",
                "--format",
                "json",
                "--collage",
                str(out),
                "--collage-cols",
                "1",
                "--collage-size",
                "64",
            ],
        )
    assert result.exit_code == 0, result.output
    assert out.exists()
    manifest = json.loads((tmp_path / f"{source.value}_placeholder_manifest.json").read_text())
    assert manifest["results"][0]["source"] == source.value
    assert manifest["results"][0]["has_thumbnail"] is False
    assert manifest["results"][0]["error"] == "no thumbnail_url"


def test_default_search_page_dir_is_unique_temp_folder(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("stlhunt.main.tempfile.gettempdir", lambda: str(tmp_path))
    p1 = _default_search_page_dir("NEMA 23 planetary")
    p2 = _default_search_page_dir("NEMA 23 planetary")
    assert p1.parent == tmp_path / "stlhunt-collages"
    assert p1 != p2
    assert p1.name.startswith("nema-23-planetary_")


@pytest.mark.parametrize("fmt", ["table", "json"])
def test_search_auto_generates_unified_temp_search_page(
    tmp_path: Path, httpx_mock, monkeypatch, fmt: str
) -> None:
    """Search auto-builds a temp folder with images + collage + manifest."""
    monkeypatch.setattr("stlhunt.main.tempfile.gettempdir", lambda: str(tmp_path))
    httpx_mock.add_response(url="https://img.test/auto1.png", content=_png_bytes("red"))
    httpx_mock.add_response(url="https://img.test/auto2.png", content=_png_bytes("blue"))
    results = [
        _result("auto-1", title="First Auto", thumbnail_url="https://img.test/auto1.png"),
        _result("auto-2", title="Second Auto", thumbnail_url="https://img.test/auto2.png"),
    ]
    with patch("stlhunt.main._search_async", new=AsyncMock(return_value=results)):
        result = runner.invoke(
            app,
            [
                "search",
                "NEMA17",
                "--source",
                "grabcad",
                "--limit",
                "2",
                "--format",
                fmt,
                "--collage-cols",
                "2",
                "--collage-size",
                "64",
            ],
        )
    assert result.exit_code == 0, result.output
    combined = combined_output(result)
    collage_match = re.search(r"Collage: (.+)", combined)
    manifest_match = re.search(r"Manifest: (.+)", combined)
    assert collage_match and manifest_match
    collage_path = Path(collage_match.group(1).strip())
    manifest_path = Path(manifest_match.group(1).strip())
    page_dir = collage_path.parent
    assert page_dir.parent == tmp_path / "stlhunt-collages"
    assert collage_path == page_dir / "collage.png"
    assert manifest_path == page_dir / "collage_manifest.json"
    assert collage_path.exists() and manifest_path.exists()
    assert sorted(p.name for p in page_dir.glob("thumb_*")) == [
        "thumb_001.png",
        "thumb_002.png",
    ]
    assert (page_dir / "thumb_001.png").read_bytes() == _png_bytes("red")
    manifest = json.loads(manifest_path.read_text())
    assert manifest["thumbnail_dir"] == str(page_dir)
    assert manifest["results"][0]["local_thumbnail"] == str(page_dir / "thumb_001.png")
    assert manifest["results"][1]["local_thumbnail"] == str(page_dir / "thumb_002.png")
    if fmt == "json":
        stdout = getattr(result, "stdout", result.output)
        data = json.loads(stdout[stdout.index("[") : stdout.rindex("]") + 1])
        assert len(data) == 2


def test_search_no_collage_skips_generation() -> None:
    """--no-collage opts out of auto collage and thumbnail downloads."""
    result_item = _result("no-collage-1", thumbnail_url="https://img.test/never.png")
    with (
        patch("stlhunt.main._search_async", new=AsyncMock(return_value=[result_item])),
        patch("stlhunt.main._generate_collage_async", new=AsyncMock()) as gen,
    ):
        result = runner.invoke(
            app,
            ["search", "NEMA17", "--source", "grabcad", "--no-collage"],
        )
    assert result.exit_code == 0, result.output
    gen.assert_not_awaited()
    assert "Collage:" not in result.output
    assert "NEMA 17 Mount" in result.output
