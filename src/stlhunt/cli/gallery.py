"""stlhunt gallery command — generate image gallery walls from a directory."""

from __future__ import annotations

import typer

app = typer.Typer(help="Generate image gallery walls from a directory of images.")


@app.command()
def gallery(
    directory: str = typer.Argument(..., help="Directory containing images or STL files"),
    output: str = typer.Option("gallery.html", "--output", "-o", help="Output HTML gallery file"),
    cols: int = typer.Option(4, "--cols", "-c", help="Number of columns in the gallery grid"),
    render_stl: bool = typer.Option(False, "--render-stl", help="Auto-render any .stl files found"),
) -> None:
    """Generate an image gallery wall from a directory of images and renders."""
    typer.echo(f"[stub] Building gallery from '{directory}' ({cols} cols) -> {output}...")
    typer.echo("[stub] gallery not yet implemented")
