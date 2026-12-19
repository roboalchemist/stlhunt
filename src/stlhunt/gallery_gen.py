"""Gallery generation: image wall (Pillow) + HTML index."""

from __future__ import annotations

import base64
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


def _load_font(size: int, *, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """Load a readable TrueType font with cross-platform fallbacks."""
    candidates = (
        [
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if bold
        else [
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]
    )
    for font_path in candidates:
        if Path(font_path).exists():
            try:
                return ImageFont.truetype(font_path, size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:  # older Pillow
        return ImageFont.load_default()


def _fit_text(text: str, font: ImageFont.ImageFont, max_width: int) -> str:
    """Truncate text with an ellipsis so it fits in max_width pixels."""
    if not text:
        return text
    if font.getlength(text) <= max_width:
        return text
    suffix = "…"
    while len(text) > 1 and font.getlength(text + suffix) > max_width:
        text = text[:-1]
    return text + suffix


def _load_fitted_image(img_path: Path | None, max_size: int) -> Image.Image | None:
    """Load an image scaled to fit within max_size, preserving aspect ratio."""
    if img_path is None:
        return None
    try:
        with Image.open(img_path) as raw:
            img = raw.convert("RGBA")
            w, h = img.size
            if w <= 0 or h <= 0:
                return None
            scale = max_size / max(w, h)
            new_size = (max(1, round(w * scale)), max(1, round(h * scale)))
            resized = img.resize(new_size, Image.LANCZOS)
            bg = Image.new("RGB", new_size, (255, 255, 255))
            bg.paste(resized, mask=resized.split()[3])
            return bg
    except Exception:
        return None


def create_labeled_collage(
    items: list[tuple[Path | None, str]],
    output_path: Path,
    thumb_size: int = 256,
    cols: int = 4,
    padding: int = 8,
    border_width: int = 5,
    bg_color: tuple = (255, 255, 255),
    border_color: tuple = (255, 0, 0),
    label_color: tuple = (255, 255, 255),
    label_bg: tuple = (255, 0, 0),
    placeholder_bg: tuple = (240, 240, 240),
    placeholder_text: tuple = (110, 110, 110),
) -> Path:
    """Create a tightly packed YOLO-style labeled contact-sheet collage.

    Each item is ``(image_path_or_None, label)``.  Every thumbnail gets a tight
    red detection-style bounding box hugging the actual image (no letterbox
    padding) and a same-color label tag fused directly above the top-left corner
    (``#N source:id — title``), like a YOLO annotation.  Rows are sized to their
    actual boxes so the grid stays compact.  Missing images get a light
    placeholder inside their bounding box.  The output is a single RGB PNG
    suitable for an LLM to inspect visually.
    """
    if not items:
        raise ValueError("No items provided for collage")
    cols = max(1, cols)
    thumb_size = max(32, thumb_size)
    output_path = Path(output_path)

    label_font = _load_font(max(12, min(16, thumb_size // 16)), bold=True)
    ph_font = _load_font(max(14, thumb_size // 12), bold=True)

    sample_bbox = label_font.getbbox("Ag")
    tag_height = (sample_bbox[3] - sample_bbox[1]) + 10

    prepared: list[tuple[Image.Image, str]] = []
    for img_path, label in items:
        fitted = _load_fitted_image(img_path, thumb_size)
        if fitted is None:
            # Light placeholder with a typical thumbnail aspect ratio.
            pw = thumb_size
            ph = max(32, int(thumb_size * 0.67))
            fitted = Image.new("RGB", (pw, ph), placeholder_bg)
            td = ImageDraw.Draw(fitted)
            text = "NO IMAGE"
            bbox = td.textbbox((0, 0), text, font=ph_font)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            td.text(
                ((pw - tw) / 2, (ph - th) / 2 - 4),
                text,
                fill=placeholder_text,
                font=ph_font,
            )
        prepared.append((fitted, label))

    rows = (len(prepared) + cols - 1) // cols
    cell_w = thumb_size + 2 * border_width
    row_heights = []
    for row in range(rows):
        row_items = prepared[row * cols : (row + 1) * cols]
        max_outer_h = max(img.height + 2 * border_width for img, _ in row_items)
        row_heights.append(tag_height + 1 + max_outer_h)

    canvas_w = cols * cell_w + (cols + 1) * padding
    canvas_h = sum(row_heights) + (rows + 1) * padding
    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)
    draw = ImageDraw.Draw(canvas)

    row_y = padding
    for row in range(rows):
        for col in range(cols):
            idx = row * cols + col + 1
            if idx > len(prepared):
                break
            fitted, label = prepared[idx - 1]
            x = padding + col * (cell_w + padding)
            y = row_y
            iw, ih = fitted.size
            outer_w = iw + 2 * border_width
            outer_h = ih + 2 * border_width
            outer_x = x + (cell_w - outer_w) // 2
            outer_y = y + tag_height + 1
            img_x = outer_x + border_width
            img_y = outer_y + border_width

            # Tight bounding box: red frame directly around the actual thumbnail.
            draw.rectangle(
                [outer_x, outer_y, outer_x + outer_w - 1, outer_y + outer_h - 1],
                fill=border_color,
            )
            canvas.paste(fitted, (img_x, img_y))

            # YOLO-style label tag fused directly above the box top-left.
            max_tag_w = max(20, x + cell_w - outer_x)
            caption = _fit_text(f"#{idx}  {label}", label_font, max(10, max_tag_w - 16))
            tb = draw.textbbox((0, 0), caption, font=label_font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
            tag_x = outer_x
            tag_y = outer_y - tag_height - 1
            tag_w = min(max_tag_w, tw + 16)
            draw.rectangle(
                [tag_x, tag_y, tag_x + tag_w, tag_y + tag_height],
                fill=label_bg,
            )
            draw.text(
                (tag_x + 8 - tb[0], tag_y + 5 - tb[1]),
                caption,
                fill=label_color,
                font=label_font,
            )
        row_y += row_heights[row] + padding

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(output_path))
    return output_path


def collect_images(directory: Path, recursive: bool = False) -> list[Path]:
    """Collect all image files from directory."""
    pattern = "**/*" if recursive else "*"
    images: list[Path] = []
    for ext in IMAGE_EXTENSIONS:
        images.extend(directory.glob(f"{pattern}{ext}"))
        images.extend(directory.glob(f"{pattern}{ext.upper()}"))
    return sorted(set(images))


def create_image_wall(
    images: list[Path],
    output_path: Path,
    thumb_size: int = 256,
    cols: int = 4,
    padding: int = 10,
    bg_color: tuple = (43, 43, 43),
    border_color: tuple = (80, 80, 80),
) -> Path:
    """
    Create a mosaic image wall from a list of image files.
    Returns the path to the output PNG.
    """
    if not images:
        raise ValueError("No images provided")

    thumbs = []
    for img_path in images:
        try:
            img = Image.open(img_path).convert("RGBA")
            img.thumbnail((thumb_size, thumb_size), Image.LANCZOS)
            # Pad to square
            sq = Image.new("RGBA", (thumb_size, thumb_size), (*bg_color, 255))
            offset = (
                (thumb_size - img.size[0]) // 2,
                (thumb_size - img.size[1]) // 2,
            )
            sq.paste(img, offset, img if img.mode == "RGBA" else None)
            thumbs.append(sq)
        except Exception:
            continue

    if not thumbs:
        raise ValueError("No valid images could be loaded")

    rows = (len(thumbs) + cols - 1) // cols
    cell = thumb_size + padding
    canvas_w = cols * cell + padding
    canvas_h = rows * cell + padding

    canvas = Image.new("RGB", (canvas_w, canvas_h), bg_color)

    for i, thumb in enumerate(thumbs):
        row, col = divmod(i, cols)
        x = col * cell + padding
        y = row * cell + padding
        canvas.paste(thumb.convert("RGB"), (x, y))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(str(output_path))
    return output_path


def create_html_gallery(
    images: list[Path],
    output_path: Path,
    title: str = "3D Print Gallery",
    cols: int = 4,
) -> Path:
    """
    Generate a self-contained HTML gallery page.
    Images are embedded as base64 data URIs for portability.
    """
    items_html = []
    for img_path in images:
        try:
            with open(img_path, "rb") as f:
                data = base64.b64encode(f.read()).decode()
            ext = img_path.suffix.lstrip(".").lower()
            mime = {"jpg": "jpeg", "jpeg": "jpeg", "png": "png", "webp": "webp"}.get(ext, "jpeg")
            uri = f"data:image/{mime};base64,{data}"
            name = img_path.name
            items_html.append(
                f'<div class="item"><img src="{uri}" alt="{name}" title="{name}"/>'
                f"<p>{name}</p></div>"
            )
        except Exception:
            continue

    html = f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
body {{ background: #1a1a1a; color: #ccc; font-family: sans-serif; margin: 0; padding: 20px; }}
h1 {{ color: #fff; }}
.grid {{ display: grid; grid-template-columns: repeat({cols}, 1fr); gap: 10px; }}
.item {{ background: #2b2b2b; border-radius: 8px; padding: 8px; }}
.item img {{ width: 100%; height: 200px; object-fit: cover; border-radius: 4px; }}
.item p {{ margin: 4px 0 0; font-size: 11px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }}
</style>
</head>
<body>
<h1>{title}</h1>
<div class="grid">
{"".join(items_html)}
</div>
</body>
</html>"""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html, encoding="utf-8")
    return output_path
