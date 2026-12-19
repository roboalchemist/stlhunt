"""Unit tests for the stlhunt gallery command and gallery_gen module."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image
from typer.testing import CliRunner

from stlhunt.gallery_gen import (
    collect_images,
    create_html_gallery,
    create_image_wall,
    create_labeled_collage,
)
from stlhunt.main import app

runner = CliRunner()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_png(path: Path, size: tuple[int, int] = (64, 64), color: str = "red") -> Path:
    """Create a small solid-color PNG at the given path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    img.save(str(path))
    return path


def _make_jpg(path: Path, size: tuple[int, int] = (64, 64), color: str = "blue") -> Path:
    """Create a small solid-color JPEG at the given path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, color)
    img.save(str(path), format="JPEG")
    return path


# ---------------------------------------------------------------------------
# collect_images
# ---------------------------------------------------------------------------


def test_collect_images_finds_png(tmp_path: Path) -> None:
    """collect_images returns PNG files."""
    _make_png(tmp_path / "foo.png")
    result = collect_images(tmp_path)
    assert len(result) == 1
    assert result[0].name == "foo.png"


def test_collect_images_finds_jpg(tmp_path: Path) -> None:
    """collect_images returns JPG files."""
    _make_jpg(tmp_path / "bar.jpg")
    result = collect_images(tmp_path)
    assert len(result) == 1
    assert result[0].name == "bar.jpg"


def test_collect_images_finds_multiple_extensions(tmp_path: Path) -> None:
    """collect_images returns PNG and JPG files together."""
    _make_png(tmp_path / "a.png")
    _make_jpg(tmp_path / "b.jpg")
    result = collect_images(tmp_path)
    names = {p.name for p in result}
    assert names == {"a.png", "b.jpg"}


def test_collect_images_ignores_non_image(tmp_path: Path) -> None:
    """collect_images does not return .stl, .txt, or other non-image files."""
    (tmp_path / "model.stl").write_bytes(b"solid test\nendsolid test\n")
    (tmp_path / "notes.txt").write_text("hello")
    (tmp_path / "data.json").write_text("{}")
    result = collect_images(tmp_path)
    assert result == []


def test_collect_images_empty_dir(tmp_path: Path) -> None:
    """collect_images returns empty list for an empty directory."""
    assert collect_images(tmp_path) == []


def test_collect_images_recursive(tmp_path: Path) -> None:
    """collect_images with recursive=True descends into subdirectories."""
    sub = tmp_path / "sub"
    sub.mkdir()
    _make_png(sub / "nested.png")
    # Non-recursive should miss it
    assert collect_images(tmp_path, recursive=False) == []
    # Recursive should find it
    result = collect_images(tmp_path, recursive=True)
    assert len(result) == 1
    assert result[0].name == "nested.png"


# ---------------------------------------------------------------------------
# create_image_wall
# ---------------------------------------------------------------------------


def test_create_image_wall_creates_file(tmp_path: Path) -> None:
    """create_image_wall produces a PNG file at the specified output path."""
    images = [_make_png(tmp_path / f"img{i}.png", color="red") for i in range(3)]
    out = tmp_path / "wall.png"
    result = create_image_wall(images, out, thumb_size=32, cols=2)
    assert result == out
    assert out.exists()
    assert out.stat().st_size > 0


def test_create_image_wall_is_valid_png(tmp_path: Path) -> None:
    """create_image_wall output is a valid PNG that Pillow can open."""
    images = [_make_png(tmp_path / f"img{i}.png", color="blue") for i in range(4)]
    out = tmp_path / "wall.png"
    create_image_wall(images, out, thumb_size=32, cols=2)
    img = Image.open(out)
    assert img.format == "PNG"
    img.close()


def test_create_image_wall_no_images_raises(tmp_path: Path) -> None:
    """create_image_wall raises ValueError when given an empty list."""
    with pytest.raises(ValueError, match="No images provided"):
        create_image_wall([], tmp_path / "wall.png")


def test_create_image_wall_creates_parent_dirs(tmp_path: Path) -> None:
    """create_image_wall creates parent directories if they don't exist."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "deep" / "nested" / "wall.png"
    create_image_wall(images, out, thumb_size=32)
    assert out.exists()


def test_create_image_wall_single_image(tmp_path: Path) -> None:
    """create_image_wall works with a single image."""
    images = [_make_png(tmp_path / "only.png")]
    out = tmp_path / "wall.png"
    create_image_wall(images, out, thumb_size=32, cols=4)
    assert out.exists()


# ---------------------------------------------------------------------------
# create_html_gallery
# ---------------------------------------------------------------------------


def test_create_html_gallery_creates_file(tmp_path: Path) -> None:
    """create_html_gallery produces an HTML file at the specified path."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "gallery.html"
    result = create_html_gallery(images, out)
    assert result == out
    assert out.exists()


def test_create_html_gallery_contains_img_tags(tmp_path: Path) -> None:
    """create_html_gallery output contains <img tags for each image."""
    images = [_make_png(tmp_path / f"img{i}.png") for i in range(3)]
    out = tmp_path / "gallery.html"
    create_html_gallery(images, out)
    content = out.read_text()
    assert content.count("<img ") == 3


def test_create_html_gallery_embeds_base64(tmp_path: Path) -> None:
    """create_html_gallery embeds images as base64 data URIs."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "gallery.html"
    create_html_gallery(images, out)
    content = out.read_text()
    assert "data:image/png;base64," in content


def test_create_html_gallery_valid_html_structure(tmp_path: Path) -> None:
    """create_html_gallery output has DOCTYPE, html, head, body tags."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "gallery.html"
    create_html_gallery(images, out)
    content = out.read_text()
    assert "<!DOCTYPE html>" in content
    assert "<html>" in content
    assert "<head>" in content
    assert "<body>" in content


def test_create_html_gallery_custom_title(tmp_path: Path) -> None:
    """create_html_gallery uses the provided title."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "gallery.html"
    create_html_gallery(images, out, title="My Cool Prints")
    content = out.read_text()
    assert "My Cool Prints" in content


def test_create_html_gallery_empty_images(tmp_path: Path) -> None:
    """create_html_gallery still produces valid HTML with no images."""
    out = tmp_path / "gallery.html"
    create_html_gallery([], out)
    content = out.read_text()
    assert "<!DOCTYPE html>" in content
    assert "<img " not in content


def test_create_html_gallery_creates_parent_dirs(tmp_path: Path) -> None:
    """create_html_gallery creates parent directories if they don't exist."""
    images = [_make_png(tmp_path / "img.png")]
    out = tmp_path / "deep" / "nested" / "gallery.html"
    create_html_gallery(images, out)
    assert out.exists()


# ---------------------------------------------------------------------------
# create_labeled_collage
# ---------------------------------------------------------------------------


def test_create_labeled_collage_creates_numbered_bordered_png(tmp_path: Path) -> None:
    """create_labeled_collage produces tight YOLO-style boxes + outside labels."""
    images = [_make_png(tmp_path / f"img{i}.png", size=(80, 50), color="blue") for i in range(3)]
    out = tmp_path / "collage.png"
    result = create_labeled_collage(
        [
            (images[0], "grabcad:one — Part One"),
            (images[1], "printables:2 — Part Two"),
            (None, "fab:3 — Missing"),
        ],
        out,
        thumb_size=64,
        cols=2,
        padding=16,
        border_width=5,
    )
    assert result == out
    assert out.exists()
    img = Image.open(out)
    assert img.format == "PNG"
    # width = 2*(64 + 2*5) + 3*16 = 196; compact rows size to actual boxes.
    assert img.width == 196
    assert img.height < 210
    # global background is white; no black letterbox/backfill pixels remain.
    assert img.getpixel((4, 4)) == (255, 255, 255)
    pixels = (
        list(img.get_flattened_data())
        if hasattr(img, "get_flattened_data")
        else list(img.getdata())
    )
    assert (255, 0, 0) in pixels  # red YOLO boxes/labels
    assert (0, 0, 255) in pixels  # blue thumbnail image
    assert not any(p == (0, 0, 0) for p in pixels)
    # red label tag sits outside, above the red bounding box (not inside image)
    red_rows = [
        y
        for y in range(img.height)
        if any(img.getpixel((x, y)) == (255, 0, 0) for x in range(img.width))
    ]
    assert red_rows
    # label tag is fused to the bounding box (red run down left edge, no gap)
    run = longest = 0
    for y in range(img.height):
        if img.getpixel((16, y)) == (255, 0, 0):
            run += 1
            longest = max(longest, run)
        else:
            run = 0
    assert longest >= 60
    img.close()


def test_create_labeled_collage_empty_raises(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No items provided"):
        create_labeled_collage([], tmp_path / "collage.png")


# ---------------------------------------------------------------------------
# gallery CLI command
# ---------------------------------------------------------------------------


def test_gallery_command_empty_dir_exits_1(tmp_path: Path) -> None:
    """gallery command exits with code 1 when no images are found."""
    result = runner.invoke(app, ["gallery", str(tmp_path)])
    assert result.exit_code == 1
    assert "No images found" in result.output or "No images found" in (result.stderr or "")


def test_gallery_command_nonexistent_dir_exits_1(tmp_path: Path) -> None:
    """gallery command exits with code 1 when directory does not exist."""
    result = runner.invoke(app, ["gallery", str(tmp_path / "nonexistent")])
    assert result.exit_code == 1


def test_gallery_command_produces_html(tmp_path: Path) -> None:
    """gallery command creates gallery.html in the target directory."""
    _make_png(tmp_path / "img1.png")
    _make_png(tmp_path / "img2.png", color="green")
    result = runner.invoke(app, ["gallery", str(tmp_path)])
    assert result.exit_code == 0
    assert (tmp_path / "gallery.html").exists()


def test_gallery_command_produces_wall_png(tmp_path: Path) -> None:
    """gallery command creates gallery_wall.png alongside the HTML by default."""
    _make_png(tmp_path / "img1.png")
    _make_jpg(tmp_path / "img2.jpg", color="green")
    result = runner.invoke(app, ["gallery", str(tmp_path)])
    assert result.exit_code == 0
    assert (tmp_path / "gallery_wall.png").exists()


def test_gallery_command_no_wall(tmp_path: Path) -> None:
    """gallery --no-wall skips wall PNG generation."""
    _make_png(tmp_path / "img.png")
    result = runner.invoke(app, ["gallery", str(tmp_path), "--no-wall"])
    assert result.exit_code == 0
    assert (tmp_path / "gallery.html").exists()
    assert not (tmp_path / "gallery_wall.png").exists()


def test_gallery_command_custom_output(tmp_path: Path) -> None:
    """gallery --output writes HTML to the specified path."""
    _make_png(tmp_path / "img.png")
    custom_out = tmp_path / "my_gallery.html"
    result = runner.invoke(app, ["gallery", str(tmp_path), "--output", str(custom_out)])
    assert result.exit_code == 0
    assert custom_out.exists()


def test_gallery_command_json_output(tmp_path: Path) -> None:
    """gallery --format json emits valid JSON with outputs and image_count."""
    _make_png(tmp_path / "img.png")
    result = runner.invoke(app, ["gallery", str(tmp_path), "--format", "json"])
    assert result.exit_code == 0
    data = json.loads(result.output)
    assert "outputs" in data
    assert "image_count" in data
    assert data["image_count"] == 1


def test_gallery_command_reports_image_count(tmp_path: Path) -> None:
    """gallery table output reports the correct number of images."""
    for i in range(3):
        _make_png(tmp_path / f"img{i}.png")
    result = runner.invoke(app, ["gallery", str(tmp_path), "--no-wall"])
    assert result.exit_code == 0
    assert "3 images" in result.output


def test_gallery_help_works() -> None:
    """stlhunt gallery --help exits successfully and shows usage."""
    result = runner.invoke(app, ["gallery", "--help"])
    assert result.exit_code == 0
    assert "gallery" in result.output.lower()
