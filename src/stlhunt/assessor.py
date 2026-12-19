"""AI-powered fit assessment using Claude Vision API."""

from __future__ import annotations

import base64
import re
from pathlib import Path

import anthropic


def encode_image(image_path: Path) -> tuple[str, str]:
    """Encode image as base64 for Claude API. Returns (base64_data, media_type)."""
    ext = image_path.suffix.lower().lstrip(".")
    media_type_map = {
        "jpg": "image/jpeg",
        "jpeg": "image/jpeg",
        "png": "image/png",
        "webp": "image/webp",
    }
    media_type = media_type_map.get(ext, "image/png")
    with open(image_path, "rb") as f:
        data = base64.standard_b64encode(f.read()).decode("utf-8")
    return data, media_type


def assess_models(
    image_paths: list[Path],
    prompt: str,
    model: str = "claude-haiku-4-5-20251001",
    max_images: int = 10,
) -> dict:
    """
    Use Claude Vision to assess whether 3D printed models are a good fit.

    Returns:
        {
            "prompt": str,
            "model": str,
            "assessment": str,          # Claude's full response
            "score": int | None,        # 1-10 fit score if Claude provides one
            "images_analyzed": int,
        }
    """
    if not image_paths:
        return {
            "prompt": prompt,
            "model": model,
            "assessment": "No images to analyze.",
            "score": None,
            "images_analyzed": 0,
        }

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env

    # Build message content: images + prompt
    content: list[dict] = []
    for img_path in image_paths[:max_images]:
        try:
            data, media_type = encode_image(img_path)
            content.append(
                {
                    "type": "image",
                    "source": {
                        "type": "base64",
                        "media_type": media_type,
                        "data": data,
                    },
                }
            )
        except Exception:
            continue

    if not content:
        return {
            "prompt": prompt,
            "model": model,
            "assessment": "Could not load any images.",
            "score": None,
            "images_analyzed": 0,
        }

    images_analyzed = len(content)

    content.append(
        {
            "type": "text",
            "text": f"""You are evaluating 3D printed models from rendered images.

User's need: {prompt}

Please analyze these 3D model images and:
1. Describe what you see in each model
2. Rate how well each model fits the user's need (1-10 scale)
3. Give an overall fit score (1-10) for the best match
4. Recommend the best model and explain why

Be concise and practical. Format your response as:
**Models seen:** (brief description)
**Best match:** (which model/image)
**Fit score:** X/10
**Reasoning:** (2-3 sentences)
**Recommendation:** (what to do next)""",
        }
    )

    response = client.messages.create(
        model=model,
        max_tokens=1024,
        messages=[{"role": "user", "content": content}],
    )

    assessment_text = response.content[0].text

    # Try to extract score from response (handles plain text and markdown bold like **Fit score:** 8/10)
    score = None
    score_match = re.search(r"Fit score.*?(\d+)/10", assessment_text, re.IGNORECASE)
    if score_match:
        score = int(score_match.group(1))

    return {
        "prompt": prompt,
        "model": model,
        "assessment": assessment_text,
        "score": score,
        "images_analyzed": images_analyzed,
    }
