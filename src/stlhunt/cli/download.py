"""stlhunt download command — download STL files and images."""

from __future__ import annotations

import typer

app = typer.Typer(help="Download STL files and images from 3D printing platforms.")


@app.command()
def download(
    target: str = typer.Argument(..., help="URL or source:id (e.g. thingiverse:12345)"),
    dest: str = typer.Option("./", "--dest", "-d", help="Destination directory"),
    no_images: bool = typer.Option(False, "--no-images", help="Skip image downloads"),
    no_stl: bool = typer.Option(False, "--no-stl", help="Skip STL downloads"),
) -> None:
    """Download STL files and images from a 3D printing platform."""
    typer.echo(f"[stub] Downloading '{target}' to {dest}...")
    typer.echo("[stub] download not yet implemented")
