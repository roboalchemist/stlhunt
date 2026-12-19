"""Unit tests for the stlhunt download command."""

from __future__ import annotations

import json
import struct
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from typer.testing import CliRunner

from stlhunt.main import _parse_ref, app
from stlhunt.models import FileFormat, ModelDetail, SourceFile, SourceName
from tests.helpers import combined_output

runner = CliRunner()

# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------


def _make_detail(
    *,
    source: SourceName = SourceName.THINGIVERSE,
    id: str = "12345",
    title: str = "Test Widget",
    files: list[SourceFile] | None = None,
    images: list[str] | None = None,
) -> ModelDetail:
    return ModelDetail(
        id=id,
        source=source,
        title=title,
        url=f"https://example.com/{id}",
        files=files or [],
        images=images or [],
    )


def _make_file(name: str = "model.stl", url: str = "https://example.com/model.stl") -> SourceFile:
    return SourceFile(name=name, url=url, format=FileFormat.STL)


def _binary_stl_bytes() -> bytes:
    """Minimal valid binary STL: 80-byte header, 1 triangle, 50-byte record."""
    return b"stlhunt-test".ljust(80, b"\0") + struct.pack("<I", 1) + b"\0" * 50


# ---------------------------------------------------------------------------
# _parse_ref
# ---------------------------------------------------------------------------


def test_parse_ref_source_id_format() -> None:
    """_parse_ref parses 'source:id' correctly."""
    source, model_id = _parse_ref("thingiverse:12345")
    assert source == SourceName.THINGIVERSE
    assert model_id == "12345"


def test_parse_ref_mmf() -> None:
    """_parse_ref handles mmf source shorthand."""
    source, model_id = _parse_ref("mmf:99")
    assert source == SourceName.MYMINIFACTORY
    assert model_id == "99"


def test_parse_ref_unknown_source_exits_1(tmp_path: Path) -> None:
    """_parse_ref with unknown source makes download exit 1."""
    result = runner.invoke(app, ["download", "unknown_source:123", "--dest", str(tmp_path)])
    assert result.exit_code == 1


def test_parse_ref_thingiverse_url() -> None:
    """_parse_ref parses thingiverse URL."""
    source, model_id = _parse_ref("https://www.thingiverse.com/thing:12345")
    assert source == SourceName.THINGIVERSE
    assert model_id == "12345"


def test_parse_ref_printables_url() -> None:
    """_parse_ref parses printables URL and extracts numeric id."""
    source, model_id = _parse_ref("https://www.printables.com/model/777-test")
    assert source == SourceName.PRINTABLES
    assert model_id == "777"


# ---------------------------------------------------------------------------
# download --no-stl skips STL files
# ---------------------------------------------------------------------------


def test_download_no_stl_skips_stl_files(tmp_path: Path) -> None:
    """--no-stl flag prevents STL files from being downloaded."""
    detail = _make_detail(files=[_make_file("part.stl")])

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file") as mock_dl:
            result = runner.invoke(
                app,
                ["download", "thingiverse:12345", "--dest", str(tmp_path), "--no-stl"],
            )

    assert result.exit_code == 0
    mock_dl.assert_not_called()
    # Should report no files downloaded
    assert "No files downloaded." in result.output or "0 file" in result.output


# ---------------------------------------------------------------------------
# download --no-images skips image files
# ---------------------------------------------------------------------------


def test_download_no_images_skips_images(tmp_path: Path) -> None:
    """--no-images flag prevents images from being downloaded."""
    detail = _make_detail(images=["https://example.com/img1.jpg", "https://example.com/img2.jpg"])

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file") as mock_dl:
            result = runner.invoke(
                app,
                ["download", "thingiverse:12345", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 0
    mock_dl.assert_not_called()


# ---------------------------------------------------------------------------
# download creates destination directory
# ---------------------------------------------------------------------------


def test_download_creates_dest_directory(tmp_path: Path) -> None:
    """download creates dest/<source>_<id>/ directory."""
    dest = tmp_path / "my_downloads"
    detail = _make_detail(source=SourceName.THINGIVERSE, id="42")

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            ["download", "thingiverse:42", "--dest", str(dest), "--no-stl", "--no-images"],
        )

    assert result.exit_code == 0
    expected_dir = dest / "thingiverse_42"
    assert expected_dir.exists()
    assert expected_dir.is_dir()


# ---------------------------------------------------------------------------
# download JSON output format
# ---------------------------------------------------------------------------


def test_download_json_format(tmp_path: Path) -> None:
    """--format json outputs valid JSON with 'downloaded' key."""
    detail = _make_detail()

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            [
                "download",
                "thingiverse:12345",
                "--dest",
                str(tmp_path),
                "--no-stl",
                "--no-images",
                "--format",
                "json",
            ],
        )

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "downloaded" in data
    assert isinstance(data["downloaded"], list)


def test_download_json_format_lists_files(tmp_path: Path) -> None:
    """JSON output lists downloaded file paths."""
    stl_file = _make_file("widget.stl", "https://example.com/widget.stl")
    detail = _make_detail(files=[stl_file])

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    # Patch download_file to write a valid minimal STL
    async def fake_download(url: str, dest_path: Path, **kwargs: object) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(_binary_stl_bytes())
        return dest_path

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file", side_effect=fake_download):
            result = runner.invoke(
                app,
                [
                    "download",
                    "thingiverse:12345",
                    "--dest",
                    str(tmp_path),
                    "--no-images",
                    "--format",
                    "json",
                ],
            )

    assert result.exit_code == 0
    data = json.loads(result.output)
    assert len(data["downloaded"]) == 1
    assert "widget.stl" in data["downloaded"][0]


# ---------------------------------------------------------------------------
# download with unavailable source exits 1
# ---------------------------------------------------------------------------


def test_download_unavailable_source_exits_1(tmp_path: Path) -> None:
    """download exits 1 when source is not available (no API key etc)."""
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=False)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            ["download", "mmf:555", "--dest", str(tmp_path)],
        )

    assert result.exit_code == 1


def test_download_none_source_exits_1(tmp_path: Path) -> None:
    """download exits 1 when get_source returns None."""
    with patch("stlhunt.sources.get_source", return_value=None):
        result = runner.invoke(
            app,
            ["download", "thingiverse:12345", "--dest", str(tmp_path)],
        )

    assert result.exit_code == 1


# ---------------------------------------------------------------------------
# download --help
# ---------------------------------------------------------------------------


def test_download_help_exits_0() -> None:
    """stlhunt download --help exits 0."""
    result = runner.invoke(app, ["download", "--help"])
    assert result.exit_code == 0


def test_download_help_mentions_options() -> None:
    """stlhunt download --help shows key options."""
    result = runner.invoke(app, ["download", "--help"])
    assert "--no-stl" in result.output
    assert "--no-images" in result.output
    assert "--dest" in result.output or "-d" in result.output


# ---------------------------------------------------------------------------
# download success path — table format
# ---------------------------------------------------------------------------


def test_download_table_reports_file_count(tmp_path: Path) -> None:
    """Table format reports how many files were downloaded."""
    stl_file = _make_file("part.stl", "https://example.com/part.stl")
    detail = _make_detail(files=[stl_file])

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    async def fake_download(url: str, dest_path: Path, **kwargs: object) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(_binary_stl_bytes())
        return dest_path

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file", side_effect=fake_download):
            result = runner.invoke(
                app,
                ["download", "thingiverse:12345", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 0
    assert "Downloaded 1 file(s)" in result.output


def test_download_warns_on_failed_file(tmp_path: Path) -> None:
    """Failed individual file download prints a warning but does not exit 1."""
    stl_file = _make_file("bad.stl", "https://example.com/bad.stl")
    detail = _make_detail(files=[stl_file])

    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    async def failing_download(url: str, dest_path: Path, **kwargs: object) -> Path:
        raise OSError("network error")

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file", side_effect=failing_download):
            result = runner.invoke(
                app,
                ["download", "thingiverse:12345", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 0
    combined = combined_output(result)
    assert "warn" in combined.lower() or "Failed" in combined


# ---------------------------------------------------------------------------
# download validation: never save preview images as model files
# ---------------------------------------------------------------------------


def test_download_refuses_preview_image_url(tmp_path: Path) -> None:
    """A preview-image URL for an .stl file is rejected before any HTTP request."""
    detail = _make_detail(
        source=SourceName.PRINTABLES,
        id="750641",
        files=[
            _make_file(
                "AWU2-bumper-round.stl",
                "https://media.printables.com/media/prints/750641/stls/x/awu2_preview.png",
            )
        ],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file") as mock_dl:
            result = runner.invoke(
                app,
                ["download", "printables:750641", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 1
    mock_dl.assert_not_called()
    combined = combined_output(result)
    assert "preview" in combined.lower()
    assert not (tmp_path / "printables_750641" / "AWU2-bumper-round.stl").exists()


def test_download_missing_url_returns_clear_error(tmp_path: Path) -> None:
    """A Printables file with no resolvable URL fails clearly instead of silently skipping."""
    detail = _make_detail(
        source=SourceName.PRINTABLES,
        id="550127",
        files=[_make_file("Frame 100% 2X.stl", "")],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file") as mock_dl:
            result = runner.invoke(
                app,
                ["download", "printables:550127", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 1
    mock_dl.assert_not_called()
    combined = combined_output(result)
    assert "preview" in combined.lower()
    assert "auth" in combined.lower() or "manually" in combined.lower()


def test_download_rejects_png_bytes_saved_as_stl(tmp_path: Path) -> None:
    """PNG preview bytes served for an .stl URL are rejected and not left on disk."""
    detail = _make_detail(
        source=SourceName.PRINTABLES,
        id="42",
        files=[_make_file("part.stl", "https://media.printables.com/part.stl")],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    png_bytes = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64

    async def png_download(url: str, dest_path: Path, **kwargs: object) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(png_bytes)
        return dest_path

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file", side_effect=png_download):
            result = runner.invoke(
                app,
                ["download", "printables:42", "--dest", str(tmp_path), "--no-images"],
            )

    assert result.exit_code == 1
    combined = combined_output(result)
    assert "PNG" in combined or "preview" in combined.lower()
    out_dir = tmp_path / "printables_42"
    assert not (out_dir / "part.stl").exists()
    assert not (out_dir / ".part.stl.part").exists()


@pytest.mark.parametrize(
    ("filename", "content"),
    [
        ("model.3mf", b"PK\x03\x04" + b"fake-3mf-zip-data"),
        ("archive.zip", b"PK\x03\x04" + b"fake-zip-data"),
        ("model.step", b"ISO-10303-21;\nHEADER;\nENDSEC;\n"),
        ("model.obj", b"v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n"),
    ],
)
def test_download_accepts_valid_model_formats(
    tmp_path: Path, filename: str, content: bytes
) -> None:
    """Valid 3MF/zip/STEP/OBJ payloads pass validation and are saved."""
    detail = _make_detail(
        source=SourceName.PRINTABLES,
        id="7",
        files=[_make_file(filename, f"https://example.com/{filename}")],
    )
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(return_value=detail)

    async def fake_download(url: str, dest_path: Path, **kwargs: object) -> Path:
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        dest_path.write_bytes(content)
        return dest_path

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        with patch("stlhunt.http_client.HTTPClient.download_file", side_effect=fake_download):
            result = runner.invoke(
                app,
                [
                    "download",
                    "printables:7",
                    "--dest",
                    str(tmp_path),
                    "--no-images",
                    "--format",
                    "json",
                ],
            )

    assert result.exit_code == 0, combined_output(result)
    data = json.loads(result.output)
    out = tmp_path / "printables_7" / filename
    assert out.exists()
    assert out.read_bytes() == content
    assert data["downloaded"] == [str(out)]


# ---------------------------------------------------------------------------
# download: source get() errors fail cleanly (no traceback)
# ---------------------------------------------------------------------------


def test_download_source_get_error_exits_cleanly(tmp_path: Path) -> None:
    """A ValueError from source.get() is reported as an error, not a traceback."""
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(side_effect=ValueError("Thangs model '999' not found"))

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            ["download", "thangs:999", "--dest", str(tmp_path), "--no-images"],
        )

    assert result.exit_code == 1
    combined = result.output or ""
    assert "Error: Thangs model '999' not found" in combined
    assert "Traceback" not in combined


def test_download_source_get_unexpected_error_exits_cleanly(tmp_path: Path) -> None:
    """Unexpected exceptions from source.get() also exit 1 with a clean error."""
    mock_source = MagicMock()
    mock_source.is_available = AsyncMock(return_value=True)
    mock_source.get = AsyncMock(side_effect=RuntimeError("boom"))

    with patch("stlhunt.sources.get_source", return_value=mock_source):
        result = runner.invoke(
            app,
            ["download", "thangs:999", "--dest", str(tmp_path), "--no-images"],
        )

    assert result.exit_code == 1
    combined = result.output or ""
    assert "Error: boom" in combined
    assert "Traceback" not in combined


# Source-specific credential hints
# ---------------------------------------------------------------------------


def test_download_cgtrader_missing_credentials_hint(tmp_path: Path) -> None:
    """Download errors for CGTrader explain the cgtrader_api_token setup."""
    result = runner.invoke(app, ["download", "cgtrader:12345678", "--dest", str(tmp_path)])
    combined = result.output or ""
    assert result.exit_code == 1
    assert "cgtrader" in combined.lower()
    assert "cgtrader_api_token" in combined
    assert "cgtrader_api_key" not in combined
    assert "mmf_api_key" not in combined
