"""stlhunt render command — render STL files to isometric PNG images."""

from __future__ import annotations

import typer

app = typer.Typer(help="Render STL files to isometric PNG images.")


@app.command()
def render(
    stl_file: str = typer.Argument(..., help="Path to STL file"),
    output: str = typer.Option(
        "", "--output", "-o", help="Output PNG path (default: <stl_file>.png)"
    ),
    angles: int = typer.Option(3, "--angles", "-a", help="Number of isometric angles to render"),
    size: int = typer.Option(512, "--size", help="Output image size in pixels (square)"),
) -> None:
    """Render an STL file to isometric PNG images using trimesh + PyVista."""
    typer.echo(f"[stub] Rendering '{stl_file}' ({angles} angles, {size}px)...")
    typer.echo("[stub] render not yet implemented")
