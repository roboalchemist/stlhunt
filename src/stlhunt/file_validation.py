"""Validation helpers for downloaded 3D model files.

Marketplace APIs occasionally hand back preview images or HTML error pages
instead of the real model asset. Writing those bytes to a ``.stl``/``.3mf``/
``.step`` path silently corrupts the download directory, so callers validate
both the URL and the downloaded content before promoting a temporary download
into place.
"""

from __future__ import annotations

import re
import struct
from pathlib import Path
from urllib.parse import urlsplit

IMAGE_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".gif",
        ".bmp",
        ".tif",
        ".tiff",
        ".avif",
        ".heic",
    }
)
_PREVIEW_MARKERS = ("_preview.", "/previews/", "/preview/", "/cache/preview/")
_ZIP_MAGIC = (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")
_OBJ_VERTEX_RE = re.compile(r"(?m)^\s*v\s+")


def is_preview_image_url(url: str | None, filename: str = "") -> bool:
    """Return True if *url* points at a preview/thumbnail image, not a model.

    Catches both explicit preview paths (``*_preview.png``, ``/previews/``) and
    image extensions regardless of the destination *filename* extension.
    """
    if not url:
        return False
    path = urlsplit(url).path.lower()
    if any(marker in path for marker in _PREVIEW_MARKERS):
        return True
    basename = path.rsplit("/", 1)[-1]
    if "." in basename:
        ext = f".{basename.rsplit('.', 1)[1]}"
        return ext in IMAGE_EXTENSIONS
    return False


def _detect_image_type(data: bytes) -> str | None:
    """Return a human-readable image type when *data* starts with image magic."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "GIF"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WebP"
    if data.startswith(b"BM"):
        return "BMP"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return "TIFF"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        brand = data[8:12]
        if brand in (b"avif", b"heic", b"heix", b"mif1"):
            return "HEIF/AVIF"
    return None


def _is_html(data: bytes) -> bool:
    stripped = data.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return stripped.startswith((b"<!doctype html", b"<html", b"<head", b"<body"))


def _strip_text_prefix(data: bytes) -> bytes:
    return data.lstrip(b"\xef\xbb\xbf \t\r\n")


def _validate_stl(path: Path, header: bytes) -> None:
    size = path.stat().st_size
    if len(header) >= 84:
        triangle_count = struct.unpack_from("<I", header, 80)[0]
        expected = 84 + 50 * triangle_count
        if triangle_count > 0 and size >= expected:
            return
    text = _strip_text_prefix(header).lower()
    if text.startswith(b"solid") and b"facet" in text and b"vertex" in text:
        return
    raise ValueError("not a valid STL file (neither binary nor ASCII STL)")


def validate_model_file(path: Path, filename: str) -> None:
    """Validate that *path* contains data matching *filename*'s model format.

    Raises :class:`ValueError` with a clear reason when the download is empty,
    an image/HTML page, or malformed for the expected extension.
    """
    path = Path(path)
    size = path.stat().st_size
    if size <= 0:
        raise ValueError("downloaded file is empty")
    with path.open("rb") as fh:
        header = fh.read(8192)

    image_type = _detect_image_type(header)
    ext = Path(filename).suffix.lower()
    if image_type is not None:
        raise ValueError(
            f"received {image_type} image data instead of a {ext or 'model'} model file "
            "(preview image?)"
        )
    if _is_html(header):
        raise ValueError("received HTML page instead of a model file")

    if ext == ".stl":
        _validate_stl(path, header)
    elif ext in {".3mf", ".zip"}:
        if not header.startswith(_ZIP_MAGIC):
            raise ValueError(f"not a valid {ext[1:].upper()} archive (missing ZIP magic)")
    elif ext in {".step", ".stp"}:
        if not _strip_text_prefix(header).upper().startswith(b"ISO-10303-21"):
            raise ValueError("not a valid STEP file (missing ISO-10303-21 header)")
    elif ext == ".obj":
        text = header.decode("utf-8", errors="ignore")
        if not _OBJ_VERTEX_RE.search(text):
            raise ValueError("not a valid OBJ file (no vertex records found)")
    elif ext == ".ply":
        if not _strip_text_prefix(header).lower().startswith(b"ply"):
            raise ValueError("not a valid PLY file (missing ply header)")
    elif ext == ".7z":
        if not header.startswith(b"7z\xbc\xaf\x27\x1c"):
            raise ValueError("not a valid 7z archive")
    elif ext == ".rar":
        if not header.startswith(b"Rar!"):
            raise ValueError("not a valid RAR archive")
    # Other model/CAD formats: non-empty and not an image/HTML page is accepted.
