"""stlhunt search command — search 3D printing platforms for models."""

from __future__ import annotations

import typer

app = typer.Typer(help="Search 3D printing platforms for models.")


@app.command()
def search(
    query: str = typer.Argument(..., help="Search query"),
    source: str = typer.Option(
        "all",
        "--source",
        "-s",
        help="Source platform: all|thingiverse|printables|mmf|cults3d",
    ),
    limit: int | None = typer.Option(
        None, "--limit", "-n", help="Max results per source (default: source page size)"
    ),
    fmt: str = typer.Option("table", "--format", "-f", help="Output format: json|table"),
) -> None:
    """Search 3D printing platforms for models."""
    typer.echo(f"[stub] Searching '{query}' on {source} (limit={limit}, format={fmt})...")
    typer.echo("[stub] search not yet implemented")
