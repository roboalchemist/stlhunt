"""Unit tests for the assessor module and assess CLI command."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PIL import Image
from typer.testing import CliRunner

from stlhunt.assessor import assess_models, encode_image
from stlhunt.main import app
from tests.helpers import combined_output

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


def _make_mock_response(text: str) -> MagicMock:
    """Build a mock anthropic Messages response with the given text."""
    mock_content = MagicMock()
    mock_content.text = text
    mock_response = MagicMock()
    mock_response.content = [mock_content]
    return mock_response


# ---------------------------------------------------------------------------
# encode_image
# ---------------------------------------------------------------------------


def test_encode_image_returns_base64_string(tmp_path: Path) -> None:
    """encode_image returns a non-empty base64 string."""
    img_path = _make_png(tmp_path / "test.png")
    data, _ = encode_image(img_path)
    assert isinstance(data, str)
    assert len(data) > 0


def test_encode_image_png_media_type(tmp_path: Path) -> None:
    """encode_image returns image/png for .png files."""
    img_path = _make_png(tmp_path / "test.png")
    _, media_type = encode_image(img_path)
    assert media_type == "image/png"


def test_encode_image_jpg_media_type(tmp_path: Path) -> None:
    """encode_image returns image/jpeg for .jpg files."""
    img_path = _make_jpg(tmp_path / "test.jpg")
    _, media_type = encode_image(img_path)
    assert media_type == "image/jpeg"


def test_encode_image_jpeg_extension(tmp_path: Path) -> None:
    """encode_image returns image/jpeg for .jpeg extension."""
    img_path = _make_jpg(tmp_path / "test.jpeg")
    _, media_type = encode_image(img_path)
    assert media_type == "image/jpeg"


def test_encode_image_webp_media_type(tmp_path: Path) -> None:
    """encode_image returns image/webp for .webp files."""
    # Create a webp-named PNG (Pillow will write it as webp)
    path = tmp_path / "test.webp"
    img = Image.new("RGB", (32, 32), "green")
    img.save(str(path), format="WEBP")
    _, media_type = encode_image(path)
    assert media_type == "image/webp"


def test_encode_image_unknown_extension_defaults_to_png(tmp_path: Path) -> None:
    """encode_image defaults to image/png for unknown extensions."""
    # Write raw bytes with an unrecognized extension
    path = tmp_path / "test.bmp"
    img = Image.new("RGB", (32, 32), "blue")
    img.save(str(path), format="BMP")
    _, media_type = encode_image(path)
    assert media_type == "image/png"


def test_encode_image_base64_is_decodable(tmp_path: Path) -> None:
    """encode_image base64 string can be decoded back to bytes."""
    import base64

    img_path = _make_png(tmp_path / "test.png")
    data, _ = encode_image(img_path)
    decoded = base64.standard_b64decode(data)
    assert len(decoded) > 0


# ---------------------------------------------------------------------------
# assess_models — empty input
# ---------------------------------------------------------------------------


def test_assess_models_empty_image_paths_returns_early() -> None:
    """assess_models with empty list returns without calling the API."""
    result = assess_models([], "any prompt")
    assert result["images_analyzed"] == 0
    assert result["assessment"] == "No images to analyze."
    assert result["score"] is None
    assert result["prompt"] == "any prompt"


def test_assess_models_empty_returns_correct_model() -> None:
    """assess_models with empty list echoes back the model name."""
    result = assess_models([], "test", model="claude-opus-4-5")
    assert result["model"] == "claude-opus-4-5"


# ---------------------------------------------------------------------------
# assess_models — API call
# ---------------------------------------------------------------------------


def test_assess_models_calls_anthropic_with_correct_model(tmp_path: Path) -> None:
    """assess_models calls client.messages.create with the specified model."""
    img_path = _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response("**Fit score:** 7/10\nLooks good.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        assess_models([img_path], "test prompt", model="claude-haiku-4-5-20251001")

    mock_client.messages.create.assert_called_once()
    call_kwargs = mock_client.messages.create.call_args
    assert call_kwargs.kwargs["model"] == "claude-haiku-4-5-20251001"


def test_assess_models_extracts_score_from_response(tmp_path: Path) -> None:
    """assess_models parses 'Fit score: 8/10' from the response text."""
    img_path = _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response(
        "**Models seen:** A bracket\n"
        "**Best match:** Image 1\n"
        "**Fit score:** 8/10\n"
        "**Reasoning:** Good design.\n"
        "**Recommendation:** Print it."
    )

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = assess_models([img_path], "need a bracket")

    assert result["score"] == 8


def test_assess_models_score_none_when_not_in_response(tmp_path: Path) -> None:
    """assess_models returns score=None when response has no fit score."""
    img_path = _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response("This looks like a cube. No score given.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = assess_models([img_path], "is this good?")

    assert result["score"] is None


def test_assess_models_images_analyzed_count(tmp_path: Path) -> None:
    """assess_models reports correct images_analyzed count."""
    images = [_make_png(tmp_path / f"img{i}.png") for i in range(3)]
    mock_response = _make_mock_response("**Fit score:** 5/10\nDecent.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = assess_models(images, "test", max_images=10)

    assert result["images_analyzed"] == 3


def test_assess_models_respects_max_images(tmp_path: Path) -> None:
    """assess_models sends at most max_images images to the API."""
    images = [_make_png(tmp_path / f"img{i}.png") for i in range(8)]
    mock_response = _make_mock_response("**Fit score:** 6/10\nOK.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = assess_models(images, "test", max_images=3)

    # Only 3 images should have been analyzed
    assert result["images_analyzed"] == 3


def test_assess_models_includes_prompt_in_result(tmp_path: Path) -> None:
    """assess_models echoes the prompt back in the result dict."""
    img_path = _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response("**Fit score:** 9/10\nPerfect match.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = assess_models([img_path], "need a hinge bracket")

    assert result["prompt"] == "need a hinge bracket"


def test_assess_models_handles_api_error(tmp_path: Path) -> None:
    """assess_models propagates exceptions from the Anthropic client."""
    img_path = _make_png(tmp_path / "img.png")

    mock_client = MagicMock()
    mock_client.messages.create.side_effect = RuntimeError("API error")

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        with pytest.raises(RuntimeError, match="API error"):
            assess_models([img_path], "test")


# ---------------------------------------------------------------------------
# assess CLI command
# ---------------------------------------------------------------------------


def test_assess_command_help_works() -> None:
    """stlhunt assess --help exits 0 and shows usage."""
    result = runner.invoke(app, ["assess", "--help"])
    assert result.exit_code == 0
    assert "assess" in result.output.lower()


def test_assess_command_empty_dir_exits_1(tmp_path: Path) -> None:
    """assess exits 1 when target directory has no images."""
    result = runner.invoke(app, ["assess", str(tmp_path)])
    assert result.exit_code == 1
    combined = combined_output(result)
    assert "No images found" in combined


def test_assess_command_nonexistent_dir_exits_1(tmp_path: Path) -> None:
    """assess exits 1 when target is not a directory and not a source ref."""
    # A path that doesn't exist and has no ':' or 'http' is rejected
    result = runner.invoke(app, ["assess", str(tmp_path / "nonexistent_no_colon")])
    assert result.exit_code == 1


def test_assess_command_bad_ref_format_exits_1(tmp_path: Path) -> None:
    """assess exits 1 with a helpful message for unrecognized target formats."""
    result = runner.invoke(app, ["assess", "not_a_dir_or_ref"])
    assert result.exit_code == 1
    combined = combined_output(result)
    assert "directory" in combined.lower() or "target" in combined.lower()


def test_assess_command_json_output(tmp_path: Path) -> None:
    """assess --format json emits valid JSON with expected keys."""
    _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response(
        "**Models seen:** A widget\n"
        "**Best match:** Image 1\n"
        "**Fit score:** 7/10\n"
        "**Reasoning:** Good.\n"
        "**Recommendation:** Print it."
    )

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = runner.invoke(
            app,
            ["assess", str(tmp_path), "--format", "json"],
        )

    assert result.exit_code == 0
    # CliRunner mixes stderr into output; find the JSON object in output
    output = result.output.strip()
    lines = output.splitlines()
    json_start = next((i for i, line in enumerate(lines) if line.strip().startswith("{")), None)
    assert json_start is not None, f"No JSON found in output: {output!r}"
    data = json.loads("\n".join(lines[json_start:]))
    assert "assessment" in data
    assert "score" in data
    assert "images_analyzed" in data
    assert "prompt" in data


def test_assess_command_table_output(tmp_path: Path) -> None:
    """assess table output shows assessment text and analyzed count."""
    _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response(
        "**Models seen:** A bracket\n"
        "**Best match:** Image 1\n"
        "**Fit score:** 8/10\n"
        "**Reasoning:** Solid.\n"
        "**Recommendation:** Print now."
    )

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = runner.invoke(app, ["assess", str(tmp_path)])

    assert result.exit_code == 0
    combined = combined_output(result)
    assert "Analyzed" in combined or "analyzed" in combined.lower()


def test_assess_command_api_key_error_exits_1(tmp_path: Path) -> None:
    """assess exits 1 with a clear message when ANTHROPIC_API_KEY is missing."""
    _make_png(tmp_path / "img.png")

    mock_client = MagicMock()

    class FakeAuthError(Exception):
        pass

    FakeAuthError.__name__ = "AuthenticationError"
    mock_client.messages.create.side_effect = FakeAuthError("ANTHROPIC_API_KEY not set")

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = runner.invoke(app, ["assess", str(tmp_path)])

    assert result.exit_code == 1
    combined = combined_output(result)
    assert "ANTHROPIC_API_KEY" in combined


def test_assess_command_shows_fit_score(tmp_path: Path) -> None:
    """assess table output shows the fit score when Claude provides one."""
    _make_png(tmp_path / "img.png")
    mock_response = _make_mock_response("**Fit score:** 9/10\nExcellent design for the purpose.")

    mock_client = MagicMock()
    mock_client.messages.create.return_value = mock_response

    with patch("stlhunt.assessor.anthropic.Anthropic", return_value=mock_client):
        result = runner.invoke(app, ["assess", str(tmp_path)])

    assert result.exit_code == 0
    assert "9/10" in result.output


def test_assess_command_custom_prompt(tmp_path: Path) -> None:
    """assess passes the custom prompt to assess_models."""
    _make_png(tmp_path / "img.png")
    captured_prompt: list[str] = []

    def capturing_assess(image_paths, prompt, **kwargs):
        captured_prompt.append(prompt)
        return {
            "prompt": prompt,
            "model": kwargs.get("model", ""),
            "assessment": "Looks fine.",
            "score": None,
            "images_analyzed": len(image_paths),
        }

    # assess_models is imported inside the function body, so patch at the source module
    with patch("stlhunt.assessor.assess_models", side_effect=capturing_assess):
        result = runner.invoke(
            app, ["assess", str(tmp_path), "--prompt", "I need a hinge for a cabinet"]
        )

    assert result.exit_code == 0
    assert len(captured_prompt) == 1
    assert captured_prompt[0] == "I need a hinge for a cabinet"
