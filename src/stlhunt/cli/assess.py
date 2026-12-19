"""stlhunt assess command — use Claude Vision to assess 3D model fit."""

from __future__ import annotations

import typer

app = typer.Typer(help="Use Claude Vision to assess whether models fit a given need.")


@app.command()
def assess(
    target: str = typer.Argument(..., help="Directory of images, STL file, or source:id"),
    prompt: str = typer.Option(
        "Assess whether this 3D model is well-designed and print-ready.",
        "--prompt",
        "-p",
        help="Assessment prompt for Claude",
    ),
    model: str = typer.Option(
        "haiku",
        "--model",
        "-m",
        help="Claude model to use: haiku|sonnet",
    ),
) -> None:
    """Assess 3D models using Claude Vision for fit, quality, and print-readiness."""
    typer.echo(f"[stub] Assessing '{target}' with Claude {model}...")
    typer.echo(f"[stub] Prompt: {prompt}")
    typer.echo("[stub] assess not yet implemented")
