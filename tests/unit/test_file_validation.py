"""Unit tests for stlhunt.file_validation."""

from __future__ import annotations

import struct
from pathlib import Path

import pytest

from stlhunt.file_validation import is_preview_image_url, validate_model_file

PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 64
GIF_BYTES = b"GIF89a" + b"\x00" * 64
WEBP_BYTES = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 64


def _binary_stl(triangles: int = 1) -> bytes:
    return b"stlhunt-test".ljust(80, b"\0") + struct.pack("<I", triangles) + b"\0" * 50 * triangles


class TestIsPreviewImageUrl:
    @pytest.mark.parametrize(
        "url",
        [
            "https://media.printables.com/media/prints/1/stls/x/part_preview.png",
            "https://media.printables.com/media/prints/1/previews/abc.png",
            "https://media.printables.com/cache/preview/abc/thumb.jpg",
            "https://example.com/thumb.JPG",
        ],
    )
    def test_preview_urls_detected(self, url: str) -> None:
        assert is_preview_image_url(url, "part.stl") is True

    @pytest.mark.parametrize(
        "url",
        [
            "https://media.printables.com/media/prints/1/stls/x/part.stl",
            "https://media.printables.com/media/prints/1/stls/x/model.3mf",
            "https://media.printables.com/media/prints/1/stls/preview_stand.stl",
            "",
            None,
        ],
    )
    def test_real_model_urls_allowed(self, url: str | None) -> None:
        assert is_preview_image_url(url, "part.stl") is False


class TestValidateModelFile:
    @pytest.mark.parametrize("data", [PNG_BYTES, JPEG_BYTES, GIF_BYTES, WEBP_BYTES])
    def test_rejects_image_bytes_for_model_file(self, tmp_path: Path, data: bytes) -> None:
        path = tmp_path / "model.stl"
        path.write_bytes(data)
        with pytest.raises(ValueError, match="image data"):
            validate_model_file(path, "model.stl")

    def test_rejects_html_page(self, tmp_path: Path) -> None:
        path = tmp_path / "model.stl"
        path.write_bytes(b"<!DOCTYPE html><html><body>Attention Required!</body></html>")
        with pytest.raises(ValueError, match="HTML"):
            validate_model_file(path, "model.stl")

    def test_rejects_empty_file(self, tmp_path: Path) -> None:
        path = tmp_path / "model.stl"
        path.write_bytes(b"")
        with pytest.raises(ValueError, match="empty"):
            validate_model_file(path, "model.stl")

    def test_accepts_binary_stl(self, tmp_path: Path) -> None:
        path = tmp_path / "model.stl"
        path.write_bytes(_binary_stl())
        validate_model_file(path, "model.stl")

    def test_accepts_ascii_stl(self, tmp_path: Path) -> None:
        path = tmp_path / "model.stl"
        path.write_text(
            "solid test\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\n"
            "vertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid test\n"
        )
        validate_model_file(path, "model.stl")

    def test_rejects_invalid_stl(self, tmp_path: Path) -> None:
        path = tmp_path / "model.stl"
        path.write_bytes(b"this is not an stl file at all")
        with pytest.raises(ValueError, match="not a valid STL"):
            validate_model_file(path, "model.stl")

    @pytest.mark.parametrize("filename", ["model.3mf", "archive.zip"])
    def test_accepts_zip_based_formats(self, tmp_path: Path, filename: str) -> None:
        path = tmp_path / filename
        path.write_bytes(b"PK\x03\x04" + b"zip-data")
        validate_model_file(path, filename)

    @pytest.mark.parametrize("filename", ["model.3mf", "archive.zip"])
    def test_rejects_non_zip_for_zip_formats(self, tmp_path: Path, filename: str) -> None:
        path = tmp_path / filename
        path.write_bytes(b"not a zip archive")
        with pytest.raises(ValueError, match="ZIP magic"):
            validate_model_file(path, filename)

    def test_accepts_step_and_stp(self, tmp_path: Path) -> None:
        for filename in ("model.step", "model.stp"):
            path = tmp_path / filename
            path.write_bytes(b"ISO-10303-21;\nHEADER;\nENDSEC;\n")
            validate_model_file(path, filename)

    def test_rejects_invalid_step(self, tmp_path: Path) -> None:
        path = tmp_path / "model.step"
        path.write_bytes(b"not a step file")
        with pytest.raises(ValueError, match="STEP"):
            validate_model_file(path, "model.step")

    def test_accepts_obj(self, tmp_path: Path) -> None:
        path = tmp_path / "model.obj"
        path.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nf 1 2 3\n")
        validate_model_file(path, "model.obj")

    def test_rejects_invalid_obj(self, tmp_path: Path) -> None:
        path = tmp_path / "model.obj"
        path.write_text("not an obj file\n")
        with pytest.raises(ValueError, match="OBJ"):
            validate_model_file(path, "model.obj")

    def test_accepts_ply(self, tmp_path: Path) -> None:
        path = tmp_path / "scan.ply"
        path.write_text("ply\nformat ascii 1.0\nend_header\n")
        validate_model_file(path, "scan.ply")

    def test_rejects_invalid_ply(self, tmp_path: Path) -> None:
        path = tmp_path / "scan.ply"
        path.write_text("not a ply file\n")
        with pytest.raises(ValueError, match="PLY"):
            validate_model_file(path, "scan.ply")

    def test_accepts_7z_and_rar_magic(self, tmp_path: Path) -> None:
        path7z = tmp_path / "archive.7z"
        path7z.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 10)
        validate_model_file(path7z, "archive.7z")
        pathrar = tmp_path / "archive.rar"
        pathrar.write_bytes(b"Rar!" + b"\x00" * 10)
        validate_model_file(pathrar, "archive.rar")
        bad7z = tmp_path / "bad.7z"
        bad7z.write_bytes(b"nope")
        with pytest.raises(ValueError, match="7z"):
            validate_model_file(bad7z, "bad.7z")
        badrar = tmp_path / "bad.rar"
        badrar.write_bytes(b"nope")
        with pytest.raises(ValueError, match="RAR"):
            validate_model_file(badrar, "bad.rar")

    def test_accepts_other_non_image_model_data(self, tmp_path: Path) -> None:
        path = tmp_path / "part.gcode"
        path.write_text("G28\nG1 X0 Y0\n")
        validate_model_file(path, "part.gcode")
