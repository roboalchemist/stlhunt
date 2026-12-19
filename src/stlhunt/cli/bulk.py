"""Bulk open-license CAD / 3D model source commands.

Lists the curated catalog of open-license CAD / 3D model sources and
bulk-downloads their files. The catalog itself lives in :mod:`stlhunt.bulk`
and is imported lazily so this command module stays importable even when the
catalog is not yet populated.
"""

from __future__ import annotations

import asyncio
import importlib
from pathlib import Path
from typing import Annotated, Any

import typer

from stlhunt.output import (
    DebugOption,
    FieldsOption,
    JQOption,
    JsonOption,
    NoColorOption,
    OutputOption,
    OutputOptions,
    PlaintextOption,
    QuietOption,
    SilentOption,
    VerboseOption,
    configure_runtime,
    debug_log,
    fail,
    make_console,
    redirect_stdout_to_file,
    render_json,
    render_plaintext,
    resolve_output_options,
    warn,
)

app = typer.Typer(
    help=(
        "List and bulk-fetch open-license CAD / 3D model sources.\n\n"
        "Examples:\n"
        "  stlhunt bulk list --json\n"
        "  stlhunt bulk info freecad-library\n"
        "  stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/ --dry-run"
    ),
    rich_markup_mode=None,
)

DEFAULT_DEST = "~/Downloads/stlhunt/bulk"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _bulk() -> Any:
    """Import ``stlhunt.bulk`` lazily."""
    return importlib.import_module("stlhunt.bulk")


def _begin_bulk_output(
    fmt: str,
    *,
    json_output: bool = False,
    plaintext: bool = False,
    fields: str | None = None,
    jq_expr: str | None = None,
    no_color: bool = False,
    verbose: bool = False,
    quiet: bool = False,
    silent: bool = False,
    debug: bool = False,
    output_path: Path | None = None,
) -> OutputOptions:
    configure_runtime(
        json_output=json_output,
        plaintext=plaintext,
        fields=fields,
        jq_expr=jq_expr,
        no_color=no_color,
        verbose=verbose,
        quiet=quiet,
        silent=silent,
        debug=debug,
    )
    opts = resolve_output_options(fmt)
    debug_log(
        f"output mode={opts.mode} fields={opts.fields or '-'} jq={'yes' if opts.jq else 'no'}"
    )
    if output_path is not None:
        redirect_stdout_to_file(output_path)
    return opts


def _source_to_dict(src: Any) -> dict[str, Any]:
    """Serialize a BulkSource-like object to a plain dict."""
    repos = getattr(src, "repos", ()) or ()
    raw_formats = getattr(src, "formats", ()) or ()
    if isinstance(raw_formats, str):
        formats = [raw_formats]
    else:
        formats = list(raw_formats)
    return {
        "name": src.name,
        "title": src.title,
        "category": src.category,
        "kind": src.kind,
        "url": src.url,
        "license": src.license,
        "formats": formats,
        "notes": getattr(src, "notes", ""),
        "repos": [list(r) for r in repos],
    }


def _resolve_sources(bulk: Any, name: str) -> list[Any]:
    """Resolve a source name (or ``"all"``) to a list of sources."""
    if name == "all":
        sources = list(bulk.list_sources())
        if not sources:
            fail("No bulk sources available.", code="NO_BULK_SOURCES")
        return sources
    try:
        return [bulk.get_source(name)]
    except ValueError:
        fail(f"Unknown source: {name}", code="UNKNOWN_BULK_SOURCE")


# ---------------------------------------------------------------------------
# list
# ---------------------------------------------------------------------------


@app.command("list")
def list_cmd(
    category: Annotated[
        str | None,
        typer.Option("--category", "-c", help="Filter sources by category"),
    ] = None,
    fmt: Annotated[
        str, typer.Option("--format", "-f", help="Output format: json|table|plaintext")
    ] = "table",
    json_output: JsonOption = False,
    plaintext: PlaintextOption = False,
    fields: FieldsOption = None,
    jq_expr: JQOption = None,
    no_color: NoColorOption = False,
    verbose: VerboseOption = False,
    quiet: QuietOption = False,
    silent: SilentOption = False,
    debug: DebugOption = False,
    output: OutputOption = None,
) -> None:
    """List known bulk sources.

    Examples:
        stlhunt bulk list --json
        stlhunt bulk list --category research --fields name,license
    """
    opts = _begin_bulk_output(
        fmt,
        json_output=json_output,
        plaintext=plaintext,
        fields=fields,
        jq_expr=jq_expr,
        no_color=no_color,
        verbose=verbose,
        quiet=quiet,
        silent=silent,
        debug=debug,
        output_path=output,
    )
    bulk = _bulk()
    sources = bulk.list_sources(category)
    payload = [_source_to_dict(s) for s in sources]
    if opts.mode == "json":
        render_json(payload, opts)
        return
    if opts.mode == "plaintext":
        render_plaintext(
            payload,
            opts,
            columns=["name", "category", "kind", "license", "title", "url"],
        )
        return
    if not sources:
        typer.echo("No sources found.")
        return
    from rich.table import Table

    console = make_console(opts, width=200)
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("Name", style="dim", width=20)
    table.add_column("Category", width=16)
    table.add_column("Kind", width=14)
    table.add_column("License", width=16)
    table.add_column("Title", width=40)
    table.add_column("URL")
    for s in sources:
        table.add_row(
            s.name,
            s.category,
            s.kind,
            s.license,
            s.title[:40] + "..." if len(s.title) > 40 else s.title,
            s.url,
        )
    console.print(table)


# ---------------------------------------------------------------------------
# fetch
# ---------------------------------------------------------------------------


@app.command("fetch")
def fetch_cmd(
    name: str = typer.Argument(..., help='Bulk source name, or "all"'),
    dest: str = typer.Option(
        DEFAULT_DEST,
        "--dest",
        "-d",
        help="Destination directory (default: ~/Downloads/stlhunt/bulk)",
    ),
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Show what would be fetched without downloading",
    ),
    force: bool = typer.Option(False, "--force", "-f", help="Refetch already-downloaded files"),
    include: Annotated[
        list[str] | None,
        typer.Option("--include", help="Only fetch files matching this glob pattern (repeatable)"),
    ] = None,
    fmt: Annotated[
        str, typer.Option("--format", help="Output format: json|table|plaintext")
    ] = "table",
    json_output: JsonOption = False,
    plaintext: PlaintextOption = False,
    fields: FieldsOption = None,
    jq_expr: JQOption = None,
    no_color: NoColorOption = False,
    verbose: VerboseOption = False,
    quiet: QuietOption = False,
    silent: SilentOption = False,
    debug: DebugOption = False,
    output: OutputOption = None,
) -> None:
    """Fetch files from one bulk source, or all sources.

    Examples:
        stlhunt bulk fetch freecad-library --dry-run --json
        stlhunt bulk fetch bolts --dest ~/Downloads/cad/
    """
    opts = _begin_bulk_output(
        fmt,
        json_output=json_output,
        plaintext=plaintext,
        fields=fields,
        jq_expr=jq_expr,
        no_color=no_color,
        verbose=verbose,
        quiet=quiet,
        silent=silent,
        debug=debug,
        output_path=output,
    )
    bulk = _bulk()
    sources = _resolve_sources(bulk, name)
    dest_path = Path(dest).expanduser()
    include_tuple = tuple(include) if include else None

    # ------------------------------------------------------------------
    # Dry run: show the planned files per source
    # ------------------------------------------------------------------
    if dry_run:
        plans: dict[str, list[str]] = {}
        errors: list[dict[str, str]] = []
        for src in sources:
            try:
                plans[src.name] = list(bulk.plan_fetch(src))
            except Exception as exc:
                warn(f"Warning: {src.name} failed: {exc}")
                errors.append({"source": src.name, "error": str(exc)})

        payload: dict[str, Any] = {"dry_run": True, "sources": plans}
        if errors:
            payload["errors"] = errors
        if opts.mode == "json":
            render_json(payload, opts)
        elif opts.mode == "plaintext":
            rows = [
                {"source": src.name, "plan": line}
                for src in sources
                for line in plans.get(src.name, [])
            ]
            render_plaintext(rows, opts, columns=["source", "plan"])
        else:
            for src in sources:
                if src.name not in plans:
                    continue
                lines = plans[src.name]
                typer.echo(f"[{src.name}] {len(lines)} file(s) planned")
                for line in lines:
                    typer.echo(f"  {line}")
                if not lines:
                    typer.echo("  (nothing matched)")
            if errors:
                warn(f"{len(errors)} source(s) failed to plan.")

        if errors:
            fail(
                f"{len(errors)} source(s) failed to plan.",
                code="BULK_FETCH_FAILED",
            )
        return

    # ------------------------------------------------------------------
    # Actual fetch: per-source error isolation
    # ------------------------------------------------------------------
    fetched: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for src in sources:
        try:
            paths = asyncio.run(
                bulk.fetch_source(
                    src.name,
                    dest_path,
                    force=force,
                    include=include_tuple,
                )
            )
            path_list = [str(p) for p in (paths or [])]
            fetched.append({"source": src.name, "paths": path_list})
        except Exception as exc:
            warn(f"Warning: {src.name} failed: {exc}")
            errors.append({"source": src.name, "error": str(exc)})
            fetched.append(
                {
                    "source": src.name,
                    "paths": [],
                    "error": str(exc),
                }
            )

    payload = {"fetched": fetched}
    if opts.mode == "json":
        render_json(payload, opts)
    elif opts.mode == "plaintext":
        rows = [
            {"source": entry["source"], "path": p, "error": entry.get("error", "")}
            for entry in fetched
            for p in (entry["paths"] or [""])
        ]
        render_plaintext(rows, opts, columns=["source", "path", "error"])
    else:
        for entry in fetched:
            if "error" in entry:
                typer.echo(f"{entry['source']}: FAILED ({entry['error']})")
                continue
            paths = entry["paths"]
            typer.echo(f"{entry['source']}: {len(paths)} file(s)")
            for p in paths:
                typer.echo(f"  {p}")
        if errors:
            warn(f"{len(errors)} source(s) failed.")

    if errors:
        fail(
            f"{len(errors)} source(s) failed.",
            code="BULK_FETCH_FAILED",
        )


# ---------------------------------------------------------------------------
# info
# ---------------------------------------------------------------------------


@app.command("info")
def info_cmd(
    name: Annotated[str, typer.Argument(help="Bulk source name")],
    fmt: Annotated[
        str, typer.Option("--format", "-f", help="Output format: json|table|plaintext")
    ] = "table",
    json_output: JsonOption = False,
    plaintext: PlaintextOption = False,
    fields: FieldsOption = None,
    jq_expr: JQOption = None,
    no_color: NoColorOption = False,
    verbose: VerboseOption = False,
    quiet: QuietOption = False,
    silent: SilentOption = False,
    debug: DebugOption = False,
    output: OutputOption = None,
) -> None:
    """Show details for one bulk source.

    Examples:
        stlhunt bulk info freecad-library --json
    """
    opts = _begin_bulk_output(
        fmt,
        json_output=json_output,
        plaintext=plaintext,
        fields=fields,
        jq_expr=jq_expr,
        no_color=no_color,
        verbose=verbose,
        quiet=quiet,
        silent=silent,
        debug=debug,
        output_path=output,
    )
    bulk = _bulk()
    try:
        src = bulk.get_source(name)
    except ValueError:
        fail(f"Unknown source: {name}", code="UNKNOWN_BULK_SOURCE")

    data = _source_to_dict(src)
    if opts.mode == "json":
        render_json(data, opts)
        return
    if opts.mode == "plaintext":
        render_plaintext(data, opts)
        return

    formats = ", ".join(data["formats"]) if data["formats"] else "-"
    typer.echo(f"Name:     {data['name']}")
    typer.echo(f"Title:    {data['title']}")
    typer.echo(f"Category: {data['category']}")
    typer.echo(f"Kind:     {data['kind']}")
    typer.echo(f"License:  {data['license']}")
    typer.echo(f"URL:      {data['url']}")
    typer.echo(f"Formats:  {formats}")
    typer.echo(f"Notes:    {data['notes'] or '-'}")
    if data["repos"]:
        typer.echo("Repos:")
        for repo in data["repos"]:
            if len(repo) >= 2 and repo[1]:
                typer.echo(f"  - {repo[0]} ({repo[1]})")
            else:
                typer.echo(f"  - {repo[0]}")
    else:
        typer.echo("Repos:    -")
