"""stlhunt — CLI for searching, downloading, and visualizing 3D printing files."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import sys
import tempfile
import time
import urllib.parse
import uuid
from pathlib import Path
from typing import Annotated

import click
import typer

from stlhunt import __version__
from stlhunt.cli.bulk import app as bulk_app
from stlhunt.file_validation import is_preview_image_url, validate_model_file
from stlhunt.models import ModelDetail, SearchResult, SourceName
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
    find_skill_dir,
    handle_unexpected_error,
    make_console,
    progress,
    read_readme,
    redirect_stdout_to_file,
    render_json,
    render_plaintext,
    reset_runtime_options,
    resolve_output_options,
    warn,
)

# ---------------------------------------------------------------------------
# Root app
# ---------------------------------------------------------------------------


class StlhuntGroup(typer.core.TyperGroup):
    """Typer group that renders Click usage errors as structured JSON in --json mode."""

    def main(  # type: ignore[override]
        self,
        args: list[str] | None = None,
        prog_name: str | None = None,
        complete_var: str | None = None,
        standalone_mode: bool = True,
        **extra: object,
    ) -> object:
        if not standalone_mode:
            return super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=False,
                **extra,
            )
        argv = list(sys.argv[1:] if args is None else args)
        json_requested = any(arg in ("--json", "-j") for arg in argv)
        if not json_requested:
            return super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=True,
                **extra,
            )
        try:
            result = super().main(
                args=args,
                prog_name=prog_name,
                complete_var=complete_var,
                standalone_mode=False,
                **extra,
            )
            if isinstance(result, int) and result != 0:
                raise SystemExit(result)
            return result
        except click.exceptions.Exit as exc:
            raise SystemExit(exc.exit_code) from None
        except click.exceptions.Abort:
            raise SystemExit(1) from None
        except click.ClickException as exc:
            error_code = "USAGE_ERROR" if isinstance(exc, click.UsageError) else "CLI_ERROR"
            payload = {
                "code": error_code,
                "message": exc.format_message(),
                "recoverable": False,
            }
            typer.echo(json.dumps(payload, indent=2), err=True)
            raise SystemExit(exc.exit_code) from None


app = typer.Typer(
    cls=StlhuntGroup,
    name="stlhunt",
    help=(
        "stlhunt — Search, download, and visualize 3D printing files.\n\n"
        "Searches 29 sources: 22 marketplace/gallery/dataset platforms and 7 open "
        "CAD repositories, plus bulk-fetching 84 open-license CAD, ECAD, "
        "robotics/simulation, and research datasets with `stlhunt bulk`. "
        "Downloads STL/CAD files and images, renders isometric PNG views, "
        "generates image galleries, and assesses model fit with Claude Vision AI.\n\n"
        "Environment Variables:\n"
        "  STLHUNT_* key       Source credentials/config (see docs/config.md)\n"
        "  ANTHROPIC_API_KEY   Required for `stlhunt assess`\n"
        "  NO_COLOR            Disable colored output when set\n"
        "\nFiles:\n"
        "  ~/.config/stlhunt/config.json   Configuration (mode 0600)\n"
        "  ~/.config/stlhunt/cookies.json  Unified cookie jar (mode 0600)\n"
        "\nExit Status:\n"
        "  0  Success\n"
        "  1  User error (bad ref, missing credentials, not found)\n"
        "  2  Usage error (invalid flag/value/arguments)\n"
        "  3  System error (network, filesystem, missing runtime dependency)\n\n"
        "Examples:\n"
        '  stlhunt search "wall mount" --limit 5 --json\n'
        "  stlhunt get printables:750641 --fields id,title,files\n"
        "  stlhunt bulk fetch freecad-library --dry-run"
    ),
    no_args_is_help=True,
    rich_markup_mode=None,
    epilog=(
        "Run stlhunt COMMAND --help for command-specific help.\n\n"
        "Report bugs to: https://github.com/roboalchemist/stlhunt/issues\n\n"
        "Home page: https://github.com/roboalchemist/stlhunt"
    ),
)

# ---------------------------------------------------------------------------
# Sub-apps: grouped commands
# ---------------------------------------------------------------------------

sources_app = typer.Typer(
    help=(
        "Manage and inspect 3D printing source platforms.\n\n"
        "Examples:\n"
        "  stlhunt sources list --json\n"
        "  stlhunt sources info printables\n"
        "  stlhunt sources proxy-test --source printables"
    ),
    rich_markup_mode=None,
)
app.add_typer(sources_app, name="sources")

config_app = typer.Typer(
    help=(
        "Manage stlhunt configuration.\n\n"
        "Examples:\n"
        "  stlhunt config list --json\n"
        "  stlhunt config get default_format\n"
        "  stlhunt config set default_format json --dry-run"
    ),
    rich_markup_mode=None,
)
app.add_typer(config_app, name="config")

skill_app = typer.Typer(
    help=(
        "Manage the stlhunt Claude Code skill.\n\n"
        "Examples:\n"
        "  stlhunt skill print\n"
        "  stlhunt skill add --dest /tmp/skills/stlhunt --dry-run"
    ),
    rich_markup_mode=None,
)
app.add_typer(skill_app, name="skill")

auth_app = typer.Typer(
    help=(
        "Manage authentication for 3D printing platforms.\n\n"
        "Examples:\n"
        "  stlhunt auth status --json\n"
        "  stlhunt auth set printables <access-token> --dry-run\n"
        "  stlhunt auth import-state traceparts state.json --dry-run"
    ),
    rich_markup_mode=None,
)
app.add_typer(auth_app, name="auth")

app.add_typer(bulk_app, name="bulk")


def _begin_output(
    fmt: str = "table",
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
    """Apply per-command global output/logging flags and resolve the mode."""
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
        output_path=output_path,
    )
    opts = resolve_output_options(fmt)
    debug_log(
        f"output mode={opts.mode} fields={opts.fields or '-'} jq={'yes' if opts.jq else 'no'}"
    )
    if output_path is not None:
        redirect_stdout_to_file(output_path)
    return opts


def _emit_result(opts: OutputOptions, payload: object, message: str) -> None:
    """Emit a success result according to the resolved output mode."""
    if opts.mode == "json":
        render_json(payload, opts)
    elif opts.mode == "plaintext":
        render_plaintext(payload, opts)
    else:
        typer.echo(message)


# ---------------------------------------------------------------------------
# search helpers
# ---------------------------------------------------------------------------

# Config keys that gate each credential-requiring source, in the order users
# should set them.  Used to print accurate, source-specific credential hints.
_SOURCE_CREDENTIAL_KEYS: dict[SourceName, tuple[str, ...]] = {
    SourceName.THINGIVERSE: ("thingiverse_token",),
    SourceName.MYMINIFACTORY: ("mmf_api_key",),
    SourceName.CULTS3D: ("cults3d_username", "cults3d_api_key"),
    SourceName.CGTRADER: ("cgtrader_api_token",),
    SourceName.TRACEPARTS: ("traceparts_session_cookie",),
}

_CREDENTIAL_KEY_PLACEHOLDERS: dict[str, str] = {
    "thingiverse_token": "KEY",
    "mmf_api_key": "KEY",
    "cults3d_username": "USERNAME",
    "cults3d_api_key": "KEY",
    "cgtrader_api_token": "KEY",
    "traceparts_session_cookie": "COOKIE",
}

_SEARCH_KEY_PLACEHOLDERS: dict[str, str] = {
    "mmf_api_key": "YOUR_KEY",
}


def _credential_commands(source_name: SourceName, *, search: bool = False) -> list[str] | None:
    """Return `stlhunt config set ...` commands for a source's credentials."""
    keys = _SOURCE_CREDENTIAL_KEYS.get(source_name)
    if not keys:
        return None
    commands: list[str] = []
    for key in keys:
        if search and key in _SEARCH_KEY_PLACEHOLDERS:
            placeholder = _SEARCH_KEY_PLACEHOLDERS[key]
        else:
            placeholder = _CREDENTIAL_KEY_PLACEHOLDERS.get(key, "KEY")
        commands.append(f"stlhunt config set {key} {placeholder}")
    return commands


def _credential_hint(source_name: str) -> str:
    """Return a source-specific setup hint for missing credentials."""
    config_key = AUTH_KEY_MAP.get(source_name)
    if config_key is None and source_name == "smithsonian":
        config_key = "smithsonian_api_key"
    if config_key is None:
        return f"Run: stlhunt sources info {source_name} (or stlhunt config list)"
    if config_key.endswith("_session_cookie"):
        return (
            f"Run: stlhunt auth set {source_name} <cookie> "
            f"(or stlhunt config set {config_key} '<cookie>')"
        )
    return f"Run: stlhunt config set {config_key} YOUR_KEY"


def _echo_missing_credentials(source_name: str) -> None:
    """Raise a consistent source-specific credentials error."""
    try:
        sn = SourceName(source_name)
    except ValueError:
        sn = None
    commands = _credential_commands(sn) if sn is not None else None
    if commands:
        fail(
            f"Source {source_name} requires credentials. Run: {' and '.join(commands)}",
            code="MISSING_CREDENTIALS",
        )
    fail(
        f"Source {source_name} requires credentials. {_credential_hint(source_name)}",
        code="MISSING_CREDENTIALS",
    )


async def _search_async(
    query: str, source_name: str, limit: int | None = None
) -> list[SearchResult]:
    """Run searches across one or all sources concurrently."""
    from stlhunt.sources import OPEN_LIBRARY_SOURCES, get_source

    if source_name == "all":
        # Keep the default fan-out to marketplace platforms; open library repos
        # are searchable explicitly or via --source open.
        targets = [s for s in SourceName if s not in OPEN_LIBRARY_SOURCES]
    elif source_name == "open":
        targets = [s for s in SourceName if s in OPEN_LIBRARY_SOURCES]
    else:
        try:
            targets = [SourceName(source_name)]
        except ValueError:
            valid = ", ".join(s.value for s in SourceName)
            fail(
                f"Unknown source: {source_name}. Valid: all, open, {valid}",
                code="UNKNOWN_SOURCE",
            )

    tasks = []
    for sn in targets:
        src = get_source(sn)
        if src is not None and await src.is_available():
            tasks.append(src.search(query, limit))

    if not tasks:
        if source_name in ("all", "open"):
            fail(
                "No sources configured. Run: stlhunt config set mmf_api_key YOUR_KEY",
                code="MISSING_CREDENTIALS",
            )
        _echo_missing_credentials(source_name)

    progress(f"Searching {len(tasks)} source(s) for {query!r}...")
    gathered = await asyncio.gather(*tasks, return_exceptions=True)
    results: list[SearchResult] = []
    for item in gathered:
        if isinstance(item, Exception):
            warn(f"Warning: source failed: {item}")
        else:
            results.extend(item)
    return results


def _display_results(results: list[SearchResult], fmt: str | OutputOptions = "table") -> None:
    """Render search results to stdout in the requested format."""
    opts = fmt if isinstance(fmt, OutputOptions) else resolve_output_options(fmt)
    if not results:
        if opts.mode == "json":
            render_json([], opts)
        elif opts.mode == "plaintext":
            return
        else:
            typer.echo("No results found.")
        return

    if opts.mode == "json":
        render_json(results, opts)
        return
    if opts.mode == "plaintext":
        render_plaintext(
            results,
            opts,
            columns=["source", "id", "title", "creator", "likes", "url"],
        )
        return

    from rich.table import Table

    console = make_console(opts, width=200)
    table = Table(show_header=True, header_style="bold cyan")
    table.add_column("#", justify="right", width=4)
    table.add_column("Source", style="dim", width=12)
    table.add_column("ID", width=12)
    table.add_column("Title")
    table.add_column("Creator", width=20)
    table.add_column("Likes", justify="right", width=6)
    table.add_column("URL")
    for idx, r in enumerate(results, start=1):
        table.add_row(
            str(idx),
            r.source.value,
            r.id,
            r.title[:60] + "..." if len(r.title) > 60 else r.title,
            r.creator or "",
            str(r.likes),
            r.url,
        )
    console.print(table)


def _default_search_page_dir(query: str) -> Path:
    """Return a unique temp directory for an auto-generated search page."""
    slug = re.sub(r"[^a-z0-9]+", "-", query.lower()).strip("-")[:40] or "search"
    base = Path(tempfile.gettempdir()) / "stlhunt-collages"
    return base / f"{slug}_{int(time.time())}_{uuid.uuid4().hex[:8]}"


async def _generate_collage_async(
    query: str,
    results: list[SearchResult],
    output_path: Path | None = None,
    *,
    cols: int = 4,
    thumb_size: int = 256,
    image_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Download result thumbnails in parallel and build a numbered collage + manifest.

    With ``output_path=None`` this creates a unified temp folder for the search
    page containing ``collage.png``, ``collage_manifest.json``, and the
    downloaded ``thumb_NNN.*`` images.  An explicit ``output_path`` writes the
    collage there (images go into ``image_dir`` or alongside it).
    """
    from stlhunt.gallery_gen import create_labeled_collage
    from stlhunt.http_client import HTTPClient

    if output_path is None:
        page_dir = _default_search_page_dir(query)
        output_path = page_dir / "collage.png"
        thumb_dir = page_dir
        thumb_prefix = "thumb_"
    else:
        output_path = Path(output_path).expanduser()
        if image_dir is None:
            thumb_dir = output_path.parent
            thumb_prefix = f"{output_path.stem}_thumb_"
        else:
            thumb_dir = Path(image_dir).expanduser()
            thumb_prefix = "thumb_"
    manifest_path = output_path.with_name(output_path.stem + "_manifest.json")
    thumb_dir.mkdir(parents=True, exist_ok=True)
    items: list[tuple[Path | None, str]] = []
    entries: list[dict] = []
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        ),
        "Accept": "image/avif,image/webp,image/apng,image/*,*/*;q=0.8",
    }

    async with HTTPClient(headers=headers, timeout=20.0) as client:

        async def _fetch(index: int, result: SearchResult) -> tuple[Path | None, str | None]:
            url = result.thumbnail_url
            if not url:
                return None, "no thumbnail_url"
            if url.startswith("//"):
                url = "https:" + url
            try:
                resp = await client.get_response(url)
                ext = Path(urllib.parse.urlparse(url).path).suffix.lower()
                if ext not in {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"}:
                    ext = ".img"
                path = thumb_dir / f"{thumb_prefix}{index:03d}{ext}"
                path.write_bytes(resp.content)
                return path, None
            except Exception as exc:
                return None, f"{type(exc).__name__}: {exc}"

        fetched = await asyncio.gather(*[_fetch(i, r) for i, r in enumerate(results, start=1)])

    for number, (result, (path, error)) in enumerate(zip(results, fetched, strict=True), start=1):
        label = f"{result.source.value}:{result.id} — {result.title}"
        items.append((path, label))
        entries.append(
            {
                "number": number,
                "source": result.source.value,
                "id": result.id,
                "title": result.title,
                "creator": result.creator,
                "url": result.url,
                "thumbnail_url": result.thumbnail_url,
                "local_thumbnail": str(path) if path is not None else None,
                "has_thumbnail": path is not None,
                "error": error,
            }
        )
    collage_path = create_labeled_collage(
        items,
        output_path,
        thumb_size=thumb_size,
        cols=cols,
    )
    manifest = {
        "query": query,
        "collage": str(collage_path),
        "thumbnail_dir": str(thumb_dir),
        "result_count": len(results),
        "results": entries,
    }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2, default=str))
    return collage_path, manifest_path


# ---------------------------------------------------------------------------
# search
# ---------------------------------------------------------------------------


@app.command()
def search(
    query: Annotated[str, typer.Argument(help="Search query")],
    source: Annotated[
        str,
        typer.Option(
            "--source",
            "-s",
            help=(
                "Platform: all|open|thingiverse|printables|mmf|cults3d|thangs|pinshape|"
                "fab|makerworld|makeronline|cgtrader|nih3d|grabcad|nasa3d|"
                "smithsonian|freecad|sparkfun|prusa|mujoco|voron|kicad|gazebo|"
                "traceparts|turbosquid|crealitycloud|youmagine|threeding|3dwarehouse|"
                "tinkercad|cncking"
            ),
        ),
    ] = "all",
    limit: Annotated[
        int | None,
        typer.Option(
            "--limit",
            "-n",
            help="Max results per source (default: source website max page size)",
        ),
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
    collage: Annotated[
        Path | None,
        typer.Option(
            "--collage",
            help=(
                "Write the collage PNG to PATH instead of the auto-generated temp "
                "search-page folder (plus PATH_manifest.json)."
            ),
        ),
    ] = None,
    no_collage: Annotated[
        bool,
        typer.Option(
            "--no-collage",
            help="Skip the auto-generated collage and thumbnail downloads.",
        ),
    ] = False,
    collage_cols: Annotated[
        int, typer.Option("--collage-cols", help="Columns in the collage grid")
    ] = 4,
    collage_size: Annotated[int, typer.Option("--collage-size", help="Thumbnail size in px")] = 256,
    free: Annotated[
        bool,
        typer.Option(
            "--free",
            help=(
                "Only return results known to be free (price 0). Paid and "
                "unknown-priced results are excluded; requires price-aware "
                "sources such as cults3d."
            ),
        ),
    ] = False,
    output: OutputOption = None,
) -> None:
    """Search 3D printing platforms for models.

    Examples:
        stlhunt search "wall mount" --limit 5 --json
        stlhunt search "bearing" --source freecad --format json --fields id,title,url
        stlhunt search "benchy" --source cults3d --free --no-collage
    """
    opts = _begin_output(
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
    results = asyncio.run(_search_async(query, source, limit))
    if free:
        results = [r for r in results if r.is_free is True]
    _display_results(results, opts)
    if no_collage:
        return
    if not results:
        if collage is not None:
            warn("No results; collage not generated.")
        return
    try:
        collage_path, manifest_path = asyncio.run(
            _generate_collage_async(
                query,
                results,
                collage,
                cols=collage_cols,
                thumb_size=collage_size,
            )
        )
    except Exception as exc:
        fail(f"Collage generation failed: {exc}", code="COLLAGE_ERROR")
    if opts.mode != "table":
        typer.echo(f"Collage: {collage_path}", err=True)
        typer.echo(f"Manifest: {manifest_path}", err=True)
    else:
        typer.echo(f"\nCollage: {collage_path}")
        typer.echo(f"Manifest: {manifest_path}")


# ---------------------------------------------------------------------------
# get helpers
# ---------------------------------------------------------------------------


def _parse_ref(ref: str) -> tuple[SourceName, str]:
    """Parse 'source:id' or URL into (SourceName, model_id)."""
    # Handle URL patterns
    if ref.startswith("http"):
        if "thingiverse.com" in ref:
            # https://www.thingiverse.com/thing:12345
            mid = ref.split("thing:")[-1].split("/")[0]
            return SourceName.THINGIVERSE, mid
        elif "printables.com" in ref:
            # https://www.printables.com/model/12345-slug
            mid = ref.split("/model/")[-1].split("-")[0]
            return SourceName.PRINTABLES, mid
        elif "myminifactory.com" in ref:
            # https://www.myminifactory.com/object/object-name-12345
            mid = ref.rstrip("/").split("-")[-1]
            return SourceName.MYMINIFACTORY, mid
        elif "cults3d.com" in ref:
            # https://cults3d.com/en/3d-model/various/name
            mid = ref.rstrip("/").split("/")[-1]
            return SourceName.CULTS3D, mid
        elif "cgtrader.com" in ref:
            # https://www.cgtrader.com/free-3d-print-models/name-12345
            # model ID is often the last path segment or query param
            mid = ref.rstrip("/").split("/")[-1].split("?")[0]
            return SourceName.CGTRADER, mid
        elif "3d.nih.gov" in ref or "3dprint.nih.gov" in ref:
            # https://3d.nih.gov/entries/3DPX-021858
            mid = ref.rstrip("/").split("/")[-1]
            return SourceName.NIH3D, mid
        elif "grabcad.com" in ref:
            # https://grabcad.com/library/spur-gear-assembly-1
            mid = ref.rstrip("/").split("/")[-1]
            return SourceName.GRABCAD, mid
        elif "thangs.com" in ref:
            # https://thangs.com/m/842873
            mid = ref.rstrip("/").split("/")[-1]
            return SourceName.THANGS, mid
        elif "fab.com" in ref:
            # https://www.fab.com/listings/<uid>
            tail = ref.split("/listings/", 1)[-1] if "/listings/" in ref else ref
            mid = tail.rstrip("/").split("/")[-1].split("?")[0]
            return SourceName.FAB, mid
        elif "turbosquid.com" in ref:
            # https://www.turbosquid.com/3d-models/<slug>-<id>
            return SourceName.TURBOSQUID, ref
        elif "pinshape.com" in ref:
            # https://pinshape.com/items/662-elephant
            if "/items/" in ref:
                seg = ref.split("/items/", 1)[1].split("?")[0].split("/")[0]
                return SourceName.PINSHAPE, seg.split("-")[0]
        elif "makerworld.com" in ref:
            # https://makerworld.com/en/models/2777068
            mid = ref.rstrip("/").split("/")[-1].split("-")[0]
            return SourceName.MAKERWORLD, mid
        elif "crealitycloud.com" in ref and "/model-detail/" in ref:
            # https://www.crealitycloud.com/model-detail/benchy-alias
            mid = ref.split("/model-detail/", 1)[1].split("?")[0].split("/")[0]
            mid = urllib.parse.unquote(mid)
            if mid:
                return SourceName.CREALITYCLOUD, mid
        elif "makeronline.com" in ref:
            # https://www.makeronline.com/model/<slug>/<id>.html
            match = re.search(r"/model/(?:[^/]+/)?(\d+)", ref)
            if match:
                return SourceName.MAKERONLINE, match.group(1)
        elif "github.com/" in ref:
            # Open GitHub-repository sources: .../blob/<branch>/<path>
            _GH_REPO_MAP = {
                "FreeCAD/FreeCAD-library": SourceName.FREECAD,
                "sparkfun/3D_Models": SourceName.SPARKFUN,
                "prusa3d/Original-Prusa-i3": SourceName.PRUSA,
                "google-deepmind/mujoco_menagerie": SourceName.MUJOCO,
            }
            rest = ref.split("github.com/", 1)[1]
            for repo_path, sn in _GH_REPO_MAP.items():
                if rest.startswith(repo_path + "/"):
                    after = rest[len(repo_path) + 1 :]
                    if after.startswith("blob/"):
                        try:
                            path = after.split("/", 2)[2]
                        except IndexError:
                            break
                        path = urllib.parse.unquote(path.split("?")[0])
                        return sn, urllib.parse.quote(path, safe="")
                    break
            if rest.startswith("VoronDesign/"):
                parts = rest.split("/")
                if len(parts) >= 5 and parts[2] == "blob":
                    repo_slug = parts[1]
                    path = urllib.parse.unquote("/".join(parts[4:]).split("?")[0])
                    encoded = urllib.parse.quote(path, safe="")
                    return SourceName.VORON, f"{repo_slug}:{encoded}"
        elif "gitlab.com/kicad/libraries/kicad-packages3D/" in ref:
            # https://gitlab.com/kicad/libraries/kicad-packages3D/-/blob/master/<path>
            if "/blob/" in ref:
                after = ref.split("/blob/", 1)[1]
                path = urllib.parse.unquote(after.split("/", 1)[1].split("?")[0])
                return SourceName.KICAD, urllib.parse.quote(path, safe="")
        elif "traceparts.com/" in ref and "/product/" in ref:
            # https://www.traceparts.com/en/product/<slug>?CatalogPath=...&Product=...&PartNumber=...
            return SourceName.TRACEPARTS, ref
        elif "youmagine.com/" in ref and "/designs/" in ref:
            # https://youmagine.com/designs/<uuid>[#top]
            mid = ref.split("/designs/", 1)[1].split("#")[0].split("?")[0].strip("/")
            if mid:
                return SourceName.YOUMAGINE, mid
        elif "threeding.com" in ref and "/3d-model/" in ref:
            # https://www.threeding.com/3d-model/<numeric-id>-<slug>
            match = re.search(r"/3d-model/(\d+)", ref)
            if match:
                return SourceName.THREEDING, match.group(1)
        elif "3dwarehouse.sketchup.com" in ref:
            # https://3dwarehouse.sketchup.com/model/<id>[/<title>]
            # or legacy https://3dwarehouse.sketchup.com/details?mid=<id>
            match = re.search(r"/model/([^/?#]+)", ref)
            if match:
                return SourceName.WAREHOUSE3D, urllib.parse.unquote(match.group(1))
            parsed = urllib.parse.urlparse(ref)
            qs = urllib.parse.parse_qs(parsed.query)
            mid = (qs.get("mid") or qs.get("id") or qs.get("entityId") or [None])[0]
            if mid:
                return SourceName.WAREHOUSE3D, urllib.parse.unquote(mid)
        elif "tinkercad.com" in ref and "/things/" in ref:
            # https://www.tinkercad.com/things/<id>-<slug>[/edit]
            seg = ref.split("/things/", 1)[1].split("#")[0].split("?")[0].split("/")[0]
            mid = urllib.parse.unquote(seg).split("-")[0]
            if mid:
                return SourceName.TINKERCAD, mid
        elif "cncking.com" in ref:
            # https://cncking.com/buy-online/<slug>/ or ?p=<product_id>
            query = urllib.parse.parse_qs(urllib.parse.urlparse(ref).query)
            if query.get("p") and query["p"][0].strip():
                return SourceName.CNCKING, query["p"][0].strip()
            match = re.search(r"/(?:buy-online|product)/([^/#?]+)", ref)
            if match:
                mid = urllib.parse.unquote(match.group(1)).strip("/")
                if mid:
                    return SourceName.CNCKING, mid
        elif "gazebosim.org" in ref or "app.gazebosim.org" in ref:
            # https://app.gazebosim.org/<owner>/fuel/models/<name>
            if "/fuel/models/" in ref:
                after = ref.split("/fuel/models/", 1)[1].split("?")[0].strip("/")
                before = ref.split("/fuel/models/", 1)[0].rstrip("/")
                owner = before.rsplit("/", 1)[-1] if before else ""
                name = after.split("/")[0]
                if owner and name:
                    return SourceName.GAZEBO, f"{owner}/{name}"
            elif "fuel.gazebosim.org" in ref and "/models/" in ref:
                mid = ref.rstrip("/").split("/models/", 1)[1].split("?")[0]
                return SourceName.GAZEBO, mid

    # Handle source:id format
    if ":" in ref:
        source_str, model_id = ref.split(":", 1)
        try:
            return SourceName(source_str), model_id
        except ValueError:
            pass

    fail(
        f"Cannot parse ref: {ref}. Use 'source:id' format (e.g. mmf:12345)",
        code="INVALID_REF",
    )


def _display_model_detail(detail: ModelDetail, opts: OutputOptions | None = None) -> None:
    from rich.panel import Panel

    console = make_console(opts)

    console.print(
        Panel(f"[bold]{detail.title}[/bold]", subtitle=f"{detail.source.value}:{detail.id}")
    )
    if detail.description:
        console.print(f"\n[dim]{detail.description[:500]}[/dim]\n")

    if detail.files:
        console.print("[bold]Files:[/bold]")
        for f in detail.files:
            size = f"{f.size_bytes // 1024}KB" if f.size_bytes else "?"
            console.print(f"  [{f.format.value}] {f.name} ({size})")

    model_files = detail.metadata.get("files") if isinstance(detail.metadata, dict) else None
    if model_files:
        console.print("[bold]Model files:[/bold]")
        for f in model_files[:20]:
            if isinstance(f, dict):
                console.print(f"  {f.get('name', '?')} ({f.get('extension', '?')})")

    if detail.categories:
        console.print(f"\n[bold]Categories:[/bold] {', '.join(detail.categories)}")
    if detail.softwares:
        console.print(f"[bold]Software:[/bold] {', '.join(detail.softwares)}")

    if detail.tags:
        console.print(f"\n[bold]Tags:[/bold] {', '.join(detail.tags)}")

    if detail.comments:
        console.print(f"\n[bold]Comments:[/bold] {len(detail.comments)}")
    if detail.related_models:
        console.print(f"[bold]Related models:[/bold] {len(detail.related_models)}")

    console.print(f"\n[bold]URL:[/bold] {detail.url}")


async def _get_async(ref: str) -> ModelDetail:
    from stlhunt.sources import get_source

    source_name, model_id = _parse_ref(ref)
    src = get_source(source_name)
    if not src:
        fail(f"Source not available: {source_name.value}", code="SOURCE_UNAVAILABLE")
    if not await src.is_available():
        _echo_missing_credentials(source_name.value)
    return await src.get(model_id)


# ---------------------------------------------------------------------------
# get
# ---------------------------------------------------------------------------


@app.command("get")
def get_model(
    ref: Annotated[str, typer.Argument(help="Model reference: source:id or URL")],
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
    """Get full details for a specific 3D model.

    Examples:
        stlhunt get mmf:12345 --json
        stlhunt get "https://www.thingiverse.com/thing:12345" --fields id,title,files
    """
    opts = _begin_output(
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
    try:
        detail = asyncio.run(_get_async(ref))
    except typer.Exit:
        raise
    except Exception as exc:
        handle_unexpected_error(exc, context="Error")
    if opts.mode == "json":
        render_json(detail, opts)
    elif opts.mode == "plaintext":
        render_plaintext(detail, opts)
    else:
        _display_model_detail(detail, opts)


# ---------------------------------------------------------------------------
# download helpers
# ---------------------------------------------------------------------------


async def _download_async(
    ref: str,
    dest: Path,
    no_images: bool,
    no_stl: bool,
    verbose: bool = True,
    dry_run: bool = False,
) -> list[Path]:
    """Fetch model detail then download files (or return planned paths)."""
    from stlhunt.http_client import HTTPClient
    from stlhunt.sources import get_source

    source_name, model_id = _parse_ref(ref)
    src = get_source(source_name)
    if src is None:
        fail(f"Source {source_name.value} not available.", code="SOURCE_UNAVAILABLE")
    if not await src.is_available():
        _echo_missing_credentials(source_name.value)

    detail = await src.get(model_id)
    base_dest = Path(dest).expanduser()
    if dry_run:
        planned: list[Path] = []
        if not no_stl:
            for f in detail.files:
                if f.url:
                    planned.append(base_dest / f"{detail.source.value}_{detail.id}" / f.name)
        if not no_images:
            for i, img_url in enumerate(detail.images[:5]):
                ext = img_url.split(".")[-1].split("?")[0] or "jpg"
                planned.append(
                    base_dest / f"{detail.source.value}_{detail.id}" / f"image_{i:02d}.{ext}"
                )
        return planned
    dest = base_dest / f"{detail.source.value}_{detail.id}"
    dest.mkdir(parents=True, exist_ok=True)

    downloaded: list[Path] = []

    # Download CAD / STL files
    if source_name == SourceName.TRACEPARTS:
        if not no_stl:
            try:
                paths = await src.download_files(detail, dest)
                downloaded.extend(paths)
                if verbose:
                    for p in paths:
                        progress(f"  [cad] {p.name}")
            except Exception as e:
                warn(f"  [warn] Failed to download TraceParts CAD: {e}")
    elif source_name == SourceName.GRABCAD:
        if not no_stl or not no_images:
            try:
                paths = await src.download_files(
                    detail,
                    dest,
                    include_files=not no_stl,
                    include_images=not no_images,
                )
                downloaded.extend(paths)
                if verbose:
                    for p in paths:
                        progress(f"  [cad] {p.name}")
            except Exception as e:
                warn(f"  [warn] Failed to download GrabCAD files: {e}")
    elif not no_stl and detail.files:
        model_downloads = 0
        preview_skipped: list[str] = []
        invalid_files: list[str] = []
        async with HTTPClient() as client:
            for f in detail.files:
                if not f.url:
                    if source_name == SourceName.PRINTABLES:
                        reason = (
                            "Printables only exposes a preview image for this file; "
                            "sign in with 'stlhunt auth set printables <cookie>' or "
                            "download it manually"
                        )
                    else:
                        reason = "no download URL available"
                    warn(f"  [warn] Skipping {f.name}: {reason}")
                    preview_skipped.append(f.name)
                    continue
                if is_preview_image_url(f.url, f.name):
                    warn(f"  [warn] Refusing preview image URL for model file {f.name}: {f.url}")
                    preview_skipped.append(f.name)
                    continue
                out_path = dest / f.name
                tmp_path = dest / f".{f.name}.part"
                validation_error: str | None = None
                try:
                    await client.download_file(f.url, tmp_path)
                    try:
                        validate_model_file(tmp_path, f.name)
                    except ValueError as exc:
                        validation_error = str(exc)
                        raise
                    tmp_path.replace(out_path)
                    downloaded.append(out_path)
                    model_downloads += 1
                    if verbose:
                        progress(f"  [stl] {f.name}")
                except Exception as e:
                    tmp_path.unlink(missing_ok=True)
                    warn(f"  [warn] Failed to download {f.name}: {e}")
                    if validation_error is not None:
                        invalid_files.append(f"{f.name} ({validation_error})")
                    elif "preview" in str(e).lower() or "image" in str(e).lower():
                        preview_skipped.append(f.name)

        if (preview_skipped or invalid_files) and model_downloads == 0:
            details = preview_skipped + invalid_files
            if source_name == SourceName.PRINTABLES:
                hint = (
                    "Printables exposes only preview images for these files; sign in with "
                    f"'stlhunt auth set printables <cookie>' or download manually from {detail.url}"
                )
            else:
                hint = f"download manually from {detail.url}"
            raise RuntimeError(f"No model files downloaded ({', '.join(details)}). {hint}")

    # Download images
    if not no_images and detail.images:
        async with HTTPClient() as client:
            for i, img_url in enumerate(detail.images[:5]):  # max 5 images
                ext = img_url.split(".")[-1].split("?")[0] or "jpg"
                out_path = dest / f"image_{i:02d}.{ext}"
                try:
                    await client.download_file(img_url, out_path)
                    downloaded.append(out_path)
                    if verbose:
                        progress(f"  [img] image_{i:02d}.{ext}")
                except Exception as e:
                    warn(f"  [warn] Failed to download image {i}: {e}")

    return downloaded


# ---------------------------------------------------------------------------
# download
# ---------------------------------------------------------------------------


@app.command()
def download(
    ref: Annotated[str, typer.Argument(help="Model reference: source:id or URL")],
    dest: Annotated[Path, typer.Option("--dest", "-d", help="Destination directory")] = Path("."),
    no_images: Annotated[bool, typer.Option("--no-images", help="Skip image download")] = False,
    no_stl: Annotated[bool, typer.Option("--no-stl", help="Skip STL download")] = False,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show planned file paths without downloading")
    ] = False,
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
    """Download STL files and images for a 3D model.

    Examples:
        stlhunt download mmf:12345 --dest ~/Downloads/prints/ --json
        stlhunt download printables:750641 --dry-run
    """
    opts = _begin_output(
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
    try:
        downloaded = asyncio.run(
            _download_async(
                ref,
                dest,
                no_images,
                no_stl,
                verbose=(opts.mode == "table"),
                dry_run=dry_run,
            )
        )
    except typer.Exit:
        raise
    except Exception as exc:
        handle_unexpected_error(exc, context="Error")

    payload = {
        "dry_run": dry_run,
        "downloaded" if not dry_run else "planned": [str(p) for p in downloaded],
    }
    if opts.mode == "json":
        render_json(payload, opts)
    elif opts.mode == "plaintext":
        render_plaintext(payload["downloaded" if not dry_run else "planned"], opts)
    elif dry_run:
        if downloaded:
            typer.echo(f"Would download {len(downloaded)} file(s):")
            for p in downloaded:
                typer.echo(f"  {p}")
        else:
            typer.echo("No files would be downloaded.")
    elif downloaded:
        typer.echo(f"Downloaded {len(downloaded)} file(s) to {dest}:")
        for p in downloaded:
            typer.echo(f"  {p}")
    else:
        typer.echo("No files downloaded.")


# ---------------------------------------------------------------------------
# render
# ---------------------------------------------------------------------------


def _planned_render_paths(output_path: Path, angles: int) -> list[Path]:
    """Return the PNG path(s) render_stl would produce."""
    if angles == 1:
        return [output_path]
    count = 3 if angles == 3 else max(0, angles)
    stem = output_path.stem
    suffix = output_path.suffix or ".png"
    return [output_path.parent / f"{stem}_{i:02d}{suffix}" for i in range(count)]


@app.command()
def render(
    stl_file: Annotated[Path, typer.Argument(help="Path to STL file")],
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output PNG path (default: <stl_name>.png)"),
    ] = None,
    size: Annotated[int, typer.Option("--size", help="Image size in pixels (NxN)")] = 512,
    angles: Annotated[
        int,
        typer.Option(
            "--angles",
            "-a",
            help="Number of render angles (1=isometric, 3=isometric+xy+xz, N=evenly spaced)",
        ),
    ] = 1,
    background: Annotated[str, typer.Option("--bg", help="Background color hex")] = "#2b2b2b",
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show output PNG path(s) without rendering")
    ] = False,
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
) -> None:
    """Render an STL file to isometric PNG image(s).

    Examples:
        stlhunt render part.stl --angles 3 --size 1024 --json
        stlhunt render part.stl --dry-run
    """
    opts = _begin_output(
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
    )
    if not stl_file.exists():
        fail(f"File not found: {stl_file}", code="FILE_NOT_FOUND")

    out = output or stl_file.with_suffix(".png")
    if angles < 1:
        fail("--angles must be >= 1", code="USAGE_ERROR", exit_code=2)

    if dry_run:
        planned = _planned_render_paths(out, angles)
        payload: dict[str, object] = {"dry_run": True, "rendered": [str(p) for p in planned]}
        if opts.mode == "json":
            render_json(payload, opts)
        elif opts.mode == "plaintext":
            render_plaintext(payload["rendered"], opts)
        else:
            for p in planned:
                typer.echo(f"Would render: {p}")
        return

    from stlhunt.renderer import render_stl

    try:
        output_paths = render_stl(stl_file, out, size=size, angles=angles, background=background)
    except ImportError:
        fail(
            "Rendering requires pyvista: pip install pyvista vtk-osmesa",
            code="MISSING_DEPENDENCY",
            exit_code=3,
        )
    except Exception as exc:
        handle_unexpected_error(exc, context="Render failed")

    if opts.mode == "json":
        render_json({"rendered": [str(p) for p in output_paths]}, opts)
    elif opts.mode == "plaintext":
        render_plaintext([str(p) for p in output_paths], opts)
    else:
        for p in output_paths:
            typer.echo(f"Rendered: {p} ({p.stat().st_size // 1024}KB)")


# ---------------------------------------------------------------------------
# gallery
# ---------------------------------------------------------------------------


@app.command()
def gallery(
    directory: Annotated[
        Path,
        typer.Argument(help="Directory containing images (and STL files)"),
    ] = Path("."),
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Output HTML path (default: gallery.html in dir)"),
    ] = None,
    cols: Annotated[
        int, typer.Option("--cols", "-c", help="Number of columns in the gallery grid")
    ] = 4,
    wall: Annotated[
        bool, typer.Option("--wall/--no-wall", help="Also generate a mosaic image wall PNG")
    ] = True,
    render_stl: Annotated[
        bool,
        typer.Option("--render-stl", help="Auto-render any STL files found in directory"),
    ] = False,
    thumb_size: Annotated[int, typer.Option("--thumb-size", help="Thumbnail size in pixels")] = 256,
    dry_run: Annotated[
        bool, typer.Option("--dry-run", help="Show output paths without writing gallery files")
    ] = False,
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
) -> None:
    """Generate an image gallery wall from a directory of images.

    Examples:
        stlhunt gallery ~/prints/ --cols 4 --json
        stlhunt gallery ~/prints/ --render-stl --dry-run
    """
    opts = _begin_output(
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
    )
    from stlhunt.gallery_gen import collect_images, create_html_gallery, create_image_wall

    if not directory.is_dir():
        fail(f"Not a directory: {directory}", code="NOT_A_DIRECTORY")

    # Auto-render STL files if requested
    if render_stl and not dry_run:
        from stlhunt.renderer import render_stl as do_render

        for stl in directory.glob("**/*.stl"):
            out_png = stl.with_suffix(".png")
            if not out_png.exists():
                try:
                    do_render(stl, out_png, size=thumb_size, angles=1)
                    warn(f"  Rendered: {stl.name}")
                except Exception as exc:
                    warn(f"  [warn] Could not render {stl.name}: {exc}")

    images = collect_images(directory, recursive=True)
    if not images:
        fail(f"No images found in {directory}", code="NO_IMAGES")

    out_html = output or directory / "gallery.html"
    outputs: list[Path] = []

    if dry_run:
        outputs.append(out_html)
        if wall:
            outputs.append(out_html.parent / (out_html.stem + "_wall.png"))
        payload: dict[str, object] = {
            "dry_run": True,
            "outputs": [str(p) for p in outputs],
            "image_count": len(images),
        }
        if opts.mode == "json":
            render_json(payload, opts)
        elif opts.mode == "plaintext":
            render_plaintext(payload["outputs"], opts)
        else:
            for p in outputs:
                typer.echo(f"Would write: {p}")
        return

    # Generate HTML gallery
    html_path = create_html_gallery(images, out_html, cols=cols)
    outputs.append(html_path)

    # Generate image wall PNG
    if wall:
        wall_path = out_html.parent / (out_html.stem + "_wall.png")
        try:
            create_image_wall(images, wall_path, thumb_size=thumb_size, cols=cols)
            outputs.append(wall_path)
        except Exception as exc:
            warn(f"[warn] Image wall failed: {exc}")

    payload = {"outputs": [str(p) for p in outputs], "image_count": len(images)}
    if opts.mode == "json":
        render_json(payload, opts)
    elif opts.mode == "plaintext":
        render_plaintext(payload["outputs"], opts)
    else:
        typer.echo(f"Gallery: {len(images)} images")
        for p in outputs:
            typer.echo(f"  {p}")


# ---------------------------------------------------------------------------
# assess
# ---------------------------------------------------------------------------


@app.command()
def assess(
    target: Annotated[str, typer.Argument(help="Directory of images/STLs or model URL/ref")],
    prompt: Annotated[
        str,
        typer.Option(
            "--prompt",
            help="Describe what you need the model for",
        ),
    ] = "Is this a good 3D print for general use?",
    model: Annotated[
        str,
        typer.Option("--model", "-m", help="Claude model to use"),
    ] = "claude-haiku-4-5-20251001",
    max_images: Annotated[int, typer.Option("--max-images", help="Max images to analyze")] = 10,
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
    """Use Claude Vision to assess whether 3D models fit your needs.

    Examples:
        stlhunt assess ~/prints/ --prompt "wall mount for a 65-inch TV" --json
        stlhunt assess mmf:12345 --prompt "planter for a windowsill"
    """
    opts = _begin_output(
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
    import tempfile

    from stlhunt.assessor import assess_models
    from stlhunt.gallery_gen import collect_images

    target_path = Path(target)

    if target_path.is_dir():
        # Assess images in directory
        image_paths = collect_images(target_path, recursive=True)
        if not image_paths:
            fail(f"No images found in {target_path}", code="NO_IMAGES")
    elif ":" in target or target.startswith("http"):
        # Download and render the model first
        progress("Fetching model for assessment...")
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            try:
                downloaded = asyncio.run(_download_async(target, tmp, False, False))
            except typer.Exit:
                raise
            except Exception as exc:
                handle_unexpected_error(exc, context="Assessment fetch failed")
            image_paths = [
                p for p in downloaded if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
            ]
    else:
        fail(
            "target must be a directory or model reference (source:id or URL)",
            code="INVALID_TARGET",
        )

    if not image_paths:
        fail("No images available for assessment.", code="NO_IMAGES")

    progress(f"Analyzing {min(len(image_paths), max_images)} image(s) with Claude Vision...")

    try:
        result = assess_models(image_paths, prompt, model=model, max_images=max_images)
    except Exception as exc:
        if "ANTHROPIC_API_KEY" in str(exc) or "AuthenticationError" in type(exc).__name__:
            fail(
                "ANTHROPIC_API_KEY not set. Export it or set it in your environment.",
                code="MISSING_API_KEY",
                suggestion="export ANTHROPIC_API_KEY=...",
            )
        handle_unexpected_error(exc, context="Assessment failed")

    if opts.mode == "json":
        render_json(result, opts)
    elif opts.mode == "plaintext":
        render_plaintext(result, opts)
    else:
        typer.echo(f"\n{result['assessment']}\n")
        if result["score"]:
            typer.echo(f"Fit Score: {result['score']}/10")
        typer.echo(f"(Analyzed {result['images_analyzed']} images)")


# ---------------------------------------------------------------------------
# sources commands (stubs)
# ---------------------------------------------------------------------------


@sources_app.command("list")
def sources_list(
    fmt: Annotated[
        str, typer.Option("--format", "-f", help="Output format: json|table|plaintext")
    ] = "table",
    all_: Annotated[
        bool, typer.Option("--all", "-a", help="Show all registered sources (default)")
    ] = True,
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
    """List all configured 3D printing sources and their status.

    Examples:
        stlhunt sources list --json
        stlhunt sources list --no-color
    """
    _ = all_
    opts = _begin_output(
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
    import asyncio

    from stlhunt.config import get_config
    from stlhunt.models import SourceName
    from stlhunt.sources import SOURCES

    cfg = get_config()
    proxy_configured = bool(cfg.proxy_url or cfg.webshare_api_key)
    _PROXY_SOURCES = {
        SourceName.MAKERWORLD,
        SourceName.CGTRADER,
        SourceName.PRINTABLES,
        SourceName.TURBOSQUID,
    }
    _OPTIONAL_AUTH = {SourceName.PRINTABLES, SourceName.MAKERWORLD}
    _NO_AUTH = {
        SourceName.PRINTABLES,
        SourceName.PINSHAPE,
        SourceName.FAB,
        SourceName.MAKERONLINE,
        SourceName.FREECAD,
        SourceName.SPARKFUN,
        SourceName.PRUSA,
        SourceName.MUJOCO,
        SourceName.VORON,
        SourceName.KICAD,
        SourceName.GAZEBO,
        SourceName.CREALITYCLOUD,
        SourceName.YOUMAGINE,
        SourceName.THREEDING,
        SourceName.TURBOSQUID,
        SourceName.WAREHOUSE3D,
        SourceName.TINKERCAD,
        SourceName.CNCKING,
    }

    rows = []
    for sn, cls in SOURCES.items():
        src = cls()
        available = asyncio.run(src.is_available())
        uses_proxy = proxy_configured and sn in _PROXY_SOURCES
        if sn in _OPTIONAL_AUTH:
            auth_display = "optional"
        elif sn in _NO_AUTH:
            auth_display = "none"
        else:
            auth_display = "required"
        rows.append(
            {
                "source": sn.value,
                "available": available,
                "auth": auth_display,
                "proxy": uses_proxy,
            }
        )

    if opts.mode == "json":
        render_json(rows, opts)
    elif opts.mode == "plaintext":
        render_plaintext(rows, opts, columns=["source", "available", "auth", "proxy"])
    else:
        from rich.table import Table

        console = make_console(opts)
        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("Source", width=16)
        table.add_column("Available", width=10)
        table.add_column("Auth")
        table.add_column("Proxy", width=8)
        for r in rows:
            status = "[green]yes[/green]" if r["available"] else "[red]no[/red]"
            proxy_flag = "[cyan](proxy)[/cyan]" if r["proxy"] else ""
            table.add_row(r["source"], status, r["auth"], proxy_flag)
        console.print(table)


@sources_app.command("info")
def sources_info(
    source: Annotated[
        str,
        typer.Argument(
            help=(
                "Source name: thingiverse|printables|mmf|cults3d|thangs|pinshape|fab|"
                "makerworld|makeronline|cgtrader|nih3d|grabcad|nasa3d|smithsonian|"
                "freecad|sparkfun|prusa|mujoco|voron|kicad|gazebo|traceparts|turbosquid|"
                "crealitycloud|youmagine|threeding|3dwarehouse|tinkercad|cncking"
            )
        ),
    ],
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
    """Show detailed info about a specific source.

    Examples:
        stlhunt sources info printables --json
    """
    opts = _begin_output(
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
    from stlhunt.models import SourceName

    try:
        sn = SourceName(source)
    except ValueError:
        fail(
            f"Unknown source: {source}. Valid: {', '.join(s.value for s in SourceName)}",
            code="UNKNOWN_SOURCE",
        )
    import asyncio

    from stlhunt.sources import get_source

    src = get_source(sn)
    if src:
        available = asyncio.run(src.is_available())
        payload: dict[str, object] = {
            "source": sn.value,
            "available": available,
            "auth": "configured" if available else "missing",
        }
        if opts.mode == "json":
            render_json(payload, opts)
        elif opts.mode == "plaintext":
            render_plaintext(payload, opts)
        else:
            typer.echo(f"Source: {sn.value}")
            typer.echo(f"Available: {'yes' if available else 'no (credentials not configured)'}")
    else:
        payload = {"source": sn.value, "available": False, "auth": "unregistered"}
        if opts.mode == "json":
            render_json(payload, opts)
        elif opts.mode == "plaintext":
            render_plaintext(payload, opts)
        else:
            typer.echo(f"Source {sn.value} is not registered.")


@sources_app.command("proxy-test")
def sources_proxy_test(
    source: Annotated[
        str | None,
        typer.Option(
            "--source", "-s", help="Test proxy as used for this source (honours use_proxy_for)"
        ),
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
    """Test proxy connectivity by making a request through the configured proxy.

    Examples:
        stlhunt sources proxy-test --source printables --json
    """
    opts = _begin_output(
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
    from stlhunt.config import get_config

    cfg = get_config()
    proxy_url = cfg.get_proxy_url(for_source=source)
    if not proxy_url:
        fail(
            "No proxy configured. Run: stlhunt config set proxy_url http://user:pass@host:port "
            "or stlhunt config set webshare_api_key <key>",
            code="NO_PROXY_CONFIGURED",
        )

    import asyncio

    from stlhunt.http_client import HTTPClient

    async def _test() -> dict[str, object]:
        async with HTTPClient(proxy_url=proxy_url, timeout=10.0) as client:
            data = await client.get("https://api.ipify.org?format=json")
            return {"proxy_working": True, "ip": data.get("ip", "unknown")}

    try:
        result = asyncio.run(_test())
    except Exception as exc:
        handle_unexpected_error(exc, context="Proxy test failed")

    if opts.mode == "json":
        render_json(result, opts)
    elif opts.mode == "plaintext":
        render_plaintext(result, opts)
    else:
        typer.echo(f"Proxy working. Public IP: {result['ip']}")


# ---------------------------------------------------------------------------
# config commands (stubs)
# ---------------------------------------------------------------------------


@config_app.command("get")
def config_get(
    key: Annotated[str, typer.Argument(help="Config key to retrieve")],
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
    """Get a configuration value.

    Examples:
        stlhunt config get mmf_api_key --json
    """
    opts = _begin_output(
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
    from stlhunt.config import _SENSITIVE_FIELDS, _mask_value, get_config

    cfg = get_config()
    if not hasattr(cfg, key):
        fail(f"[error] Unknown config key: {key!r}", code="UNKNOWN_CONFIG_KEY")

    val = cfg.get(key)
    display = (
        _mask_value(val)
        if key in _SENSITIVE_FIELDS
        else (str(val) if val is not None else "(not set)")
    )
    if opts.mode == "json":
        render_json({"key": key, "value": display}, opts)
    elif opts.mode == "plaintext":
        render_plaintext({"key": key, "value": display}, opts)
    else:
        typer.echo(display)


@config_app.command("set")
def config_set(
    key: Annotated[str, typer.Argument(help="Config key")],
    value: Annotated[str, typer.Argument(help="Value to set")],
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Show what would be saved without writing config.json"),
    ] = False,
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
    """Set a configuration value and persist to config.json.

    Examples:
        stlhunt config set mmf_api_key YOUR_KEY --json
        stlhunt config set default_format json --dry-run
    """
    opts = _begin_output(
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
    from stlhunt.config import _SENSITIVE_FIELDS, _mask_value, get_config

    cfg = get_config()
    if not hasattr(cfg, key):
        fail(f"[error] Unknown config key: {key!r}", code="UNKNOWN_CONFIG_KEY")
    display = _mask_value(value) if key in _SENSITIVE_FIELDS else value
    if dry_run:
        if opts.mode == "json":
            render_json(
                {"dry_run": True, "key": key, "value": display, "saved": False},
                opts,
            )
        elif opts.mode == "plaintext":
            render_plaintext({"key": key, "value": display, "saved": False}, opts)
        else:
            typer.echo(f"[dry-run] Would set {key} = {display!r}")
        return

    try:
        cfg.set(key, value)
    except KeyError as exc:
        fail(f"[error] {exc}", code="UNKNOWN_CONFIG_KEY")
    cfg.save()
    if opts.mode == "json":
        render_json({"key": key, "value": display, "saved": True}, opts)
    elif opts.mode == "plaintext":
        render_plaintext({"key": key, "value": display}, opts)
    else:
        typer.echo(f"[ok] {key} = {display!r}")


@config_app.command("list")
def config_list(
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
    """List all configuration values (API keys masked).

    Examples:
        stlhunt config list --json
    """
    opts = _begin_output(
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
    from stlhunt.config import get_config

    cfg = get_config()
    display = cfg.as_display_dict()
    if opts.mode == "json":
        render_json(display, opts)
    elif opts.mode == "plaintext":
        render_plaintext(display, opts)
    else:
        col_width = max(len(k) for k in display)
        for k, v in display.items():
            typer.echo(f"{k:<{col_width}}  {v}")


# ---------------------------------------------------------------------------
# skill commands
# ---------------------------------------------------------------------------


@skill_app.command("print")
def skill_print() -> None:
    """Print the stlhunt Claude Code skill (SKILL.md) to stdout.

    Examples:
        stlhunt skill print > /tmp/stlhunt-skill.md
    """
    skill_dir = find_skill_dir()
    if skill_dir is None:
        fail("[error] SKILL.md not found in package or repo.", code="SKILL_NOT_FOUND")
    assert skill_dir is not None
    typer.echo((skill_dir / "SKILL.md").read_text(encoding="utf-8"))


@skill_app.command("add")
def skill_add(
    dest: Annotated[
        str,
        typer.Option(
            "--dest",
            "-d",
            help="Destination directory (default: ~/.claude/skills/stlhunt/)",
        ),
    ] = "",
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Show the install target without writing skill files"),
    ] = False,
) -> None:
    """Install the stlhunt skill into your Claude Code skills directory.

    Examples:
        stlhunt skill add
        stlhunt skill add --dest /tmp/skills/stlhunt
        stlhunt skill add --dest /tmp/skills/stlhunt --dry-run
    """
    target = Path(dest).expanduser() if dest else Path.home() / ".claude" / "skills" / "stlhunt"
    skill_dir = find_skill_dir()
    if skill_dir is None:
        fail("[error] SKILL.md not found.", code="SKILL_NOT_FOUND")
    assert skill_dir is not None
    skill_file = skill_dir / "SKILL.md"

    if dry_run:
        typer.echo(f"[dry-run] Would install skill to {target}")
        return

    target.mkdir(parents=True, exist_ok=True)
    shutil.copy2(skill_file, target / "SKILL.md")

    # Copy reference dir if present
    ref_src = skill_file.parent / "reference"
    if ref_src.exists():
        shutil.copytree(ref_src, target / "reference", dirs_exist_ok=True)

    typer.echo(f"[ok] Skill installed to {target}")


# ---------------------------------------------------------------------------
# auth commands
# ---------------------------------------------------------------------------

# Mapping from source name -> config key
AUTH_KEY_MAP: dict[str, str] = {
    "thingiverse": "thingiverse_token",
    "grabcad": "grabcad_session_cookie",
    "cgtrader": "cgtrader_api_token",
    "mmf": "mmf_api_key",
    "cults3d": "cults3d_api_key",
    "printables": "printables_token",
    "makerworld": "makerworld_session_cookie",
    "traceparts": "traceparts_session_cookie",
    "webshare": "webshare_api_key",
}

# Friendly label for the auth method each source uses
_AUTH_METHOD_LABEL: dict[str, str] = {
    "thingiverse": "token",
    "grabcad": "cookie",
    "cgtrader": "token",
    "mmf": "api_key",
    "cults3d": "api_key",
    "printables": "token",
    "makerworld": "cookie",
    "traceparts": "cookie",
    "webshare": "api_key",
}

# Domain used for cookie extraction
_DOMAIN_MAP: dict[str, str] = {
    "thingiverse": "thingiverse.com",
    "grabcad": "grabcad.com",
    "cgtrader": "cgtrader.com",
}

# Cookie name to extract per source
_COOKIE_NAME_MAP: dict[str, str] = {
    "thingiverse": "token",
    "grabcad": "_grabcad_session",
    "cgtrader": "_session",
}

# Domains considered "ours" when importing cookies from a storage_state JSON
_STATE_DOMAIN_MAP: dict[str, str] = {
    "printables": "printables.com",
    "makerworld": "makerworld.com",
    "traceparts": "traceparts.com",
    "grabcad": "grabcad.com",
    "thingiverse": "thingiverse.com",
    "mmf": "myminifactory.com",
}


def _parse_netscape_cookie(cookie_file: Path, domain: str, name: str) -> str | None:
    """Parse a Netscape/Mozilla cookies.txt file and return the value for *name* on *domain*.

    Netscape cookie format (tab-separated):
      <domain>  <flag>  <path>  <secure>  <expiry>  <name>  <value>

    Lines starting with '#' or empty lines are comments/headers and skipped.
    Domain matching is case-insensitive and strips a leading dot from the file entry.
    """
    try:
        text = cookie_file.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise typer.BadParameter(f"Cannot read cookie file: {exc}") from exc

    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 7:
            continue
        file_domain = parts[0].lstrip(".")
        file_name = parts[5]
        file_value = parts[6]
        if file_domain.lower() == domain.lower() and file_name == name:
            return file_value
    return None


@auth_app.command("status")
def auth_status(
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
    """Show authentication status for all supported platforms.

    Examples:
        stlhunt auth status --json
    """
    opts = _begin_output(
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
    from stlhunt.config import _mask_value, get_config

    cfg = get_config()
    rows = []
    for source, config_key in AUTH_KEY_MAP.items():
        val = cfg.get(config_key)
        if source == "mmf" and not val:
            val = getattr(cfg, "mmf_session_cookie", None)
        method = _AUTH_METHOD_LABEL.get(source, "token")
        if val:
            status = f"SET ({method}: {_mask_value(val)})"
        else:
            status = "NOT SET"
        rows.append({"source": source, "auth_method": method, "status": status, "set": bool(val)})

    if opts.mode == "json":
        render_json(rows, opts)
    elif opts.mode == "plaintext":
        render_plaintext(rows, opts, columns=["source", "auth_method", "status", "set"])
    else:
        from rich.table import Table

        console = make_console(opts)
        table = Table(show_header=True, header_style="bold cyan")
        table.add_column("Source", width=14)
        table.add_column("Auth Method", width=12)
        table.add_column("Status")
        for r in rows:
            if r["set"]:
                status_display = f"[green]{r['status']}[/green]"
            else:
                status_display = f"[dim]{r['status']}[/dim]"
            table.add_row(r["source"], r["auth_method"], status_display)
        console.print(table)


@auth_app.command("set")
def auth_set(
    source: Annotated[
        str,
        typer.Argument(
            help="Platform: thingiverse|grabcad|cgtrader|mmf|cults3d|printables|makerworld|traceparts|webshare"
        ),
    ],
    value: Annotated[str, typer.Argument(help="Token/cookie/API key value to store")],
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Validate and show what would be saved without writing"),
    ] = False,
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
    """Set a session token or API key directly for a platform.

    Examples:
        stlhunt auth set printables <access-token>
        stlhunt auth set printables <access-token> --dry-run
    """
    opts = _begin_output(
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
    from stlhunt.config import get_config

    config_key = AUTH_KEY_MAP.get(source)
    if config_key is None:
        valid = "|".join(AUTH_KEY_MAP.keys())
        fail(f"Unknown source: {source!r}. Valid: {valid}", code="UNKNOWN_SOURCE")

    if not dry_run:
        cfg = get_config()
        cfg.set(config_key, value)
        cfg.save()
        if source == "traceparts":
            try:
                from stlhunt.session_store import CookieStore

                CookieStore().replace_cookie_header(".traceparts.com", value, persist=True)
            except Exception:
                pass
    _emit_result(
        opts,
        {
            "source": source,
            "config_key": config_key,
            "saved": not dry_run,
            "dry_run": dry_run,
        },
        f"{'[dry-run] Would save' if dry_run else 'Saved'} {source} auth ({config_key}) to config.",
    )


def _cookie_header_from_state(cookies: list[dict], domain: str) -> str:
    """Build a deduplicated Cookie header for *domain* from state cookies.

    When the same cookie name appears on multiple matching domains, the most
    specific domain/path wins while preserving first-seen ordering.
    """
    chosen: dict[str, tuple[int, str]] = {}
    for cookie in cookies:
        if not isinstance(cookie, dict):
            continue
        name = str(cookie.get("name") or "").strip()
        cookie_domain = str(cookie.get("domain") or "").lower()
        if not name or domain not in cookie_domain:
            continue
        value = str(cookie.get("value") or "")
        specificity = len(cookie_domain.lstrip(".")) + len(str(cookie.get("path") or "/"))
        if name not in chosen or specificity >= chosen[name][0]:
            chosen[name] = (specificity, value)
    return "; ".join(f"{name}={value}" for name, (_, value) in chosen.items())


@auth_app.command("import-state")
def auth_import_state(
    source: Annotated[
        str,
        typer.Argument(help="Platform: printables|makerworld|traceparts|grabcad|thingiverse|mmf"),
    ],
    state_file: Annotated[
        Path,
        typer.Argument(
            help="Playwright/camoufox storage_state JSON file (from browser.context.storage_state())"
        ),
    ],
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Validate and show what would be imported without writing"),
    ] = False,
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
    """Import auth from a Playwright/camoufox storage_state JSON file.

    For printables: extracts the ``auth.access_token`` cookie and saves it as
    the printables bearer token (used as ``Authorization: Bearer`` on the
    GraphQL API).

    For makerworld: builds a Cookie header string from all *.makerworld.com
    cookies and saves it as the makerworld session cookie.

    For traceparts: validates the TraceParts cookies, replaces stale
    traceparts.com entries in the unified cookie store
    (``~/.config/stlhunt/cookies.json``), and saves a deduplicated Cookie
    header (apollo_auth, tp_hv, aws-waf-token, etc.) as
    traceparts_session_cookie.

    For grabcad: extracts the ``_grabcad_session`` cookie and saves it as
    grabcad_session_cookie.

    For thingiverse: extracts the website ``tv_access_token`` JWT from
    localStorage in the state origins plus Thingiverse cookies, saves the JWT
    as ``thingiverse_token``, and replaces thingiverse.com cookies in the
    unified cookie store. Use ``python tools/thingiverse_login.py`` to create
    this state headlessly from credentials/1Password.

    For mmf: imports MyMiniFactory website session cookies, saves them as
    ``mmf_session_cookie``, and replaces myminifactory.com cookies in the
    unified store so the website search/detail/download fallback works. Use
    ``python tools/myminifactory_login.py`` to create this state headlessly.

    Examples:
        stlhunt auth import-state printables session.json
        stlhunt auth import-state traceparts ~/.config/stlhunt/traceparts_state.json --json
        stlhunt auth import-state printables session.json --dry-run
    """
    opts = _begin_output(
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
    from stlhunt.config import get_config

    domain = _STATE_DOMAIN_MAP.get(source)
    if domain is None:
        valid = "|".join(_STATE_DOMAIN_MAP.keys())
        fail(
            f"State import not supported for {source!r}. Supported: {valid}",
            code="UNSUPPORTED_SOURCE",
        )

    if not state_file.exists():
        fail(f"State file not found: {state_file}", code="FILE_NOT_FOUND")

    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        fail(f"Cannot parse state file: {exc}", code="INVALID_STATE_FILE")

    cookies = data.get("cookies", []) if isinstance(data, dict) else []
    if not cookies:
        fail("State file contains no cookies.", code="INVALID_STATE_FILE")

    cfg = get_config()
    from stlhunt.session_store import CookieStore

    if source == "printables":
        auth_cookies = [
            c
            for c in cookies
            if isinstance(c, dict)
            and (c.get("name") or "").startswith("auth.")
            and domain in (c.get("domain") or "")
        ]
        token = next(
            (c.get("value") for c in auth_cookies if c.get("name") == "auth.access_token"),
            None,
        )
        if not token:
            fail(
                f"No auth.access_token cookie for {domain} found in state file. "
                "Was the session logged in?",
                code="INVALID_STATE_FILE",
            )
        cookie_header = "; ".join(f"{c['name']}={c['value']}" for c in auth_cookies)
        if not dry_run:
            CookieStore().import_storage_state(state_file, persist=True, replace_domains=True)
            cfg.set("printables_token", token)
            cfg.set("printables_session_cookie", cookie_header)
            cfg.save()
        msg = (
            f"{'[dry-run] Would save' if dry_run else 'Saved'} printables auth: bearer token "
            f"(printables_token) + session cookie header ({len(auth_cookies)} auth.* cookies)."
        )
        _emit_result(
            opts,
            {
                "source": "printables",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_keys": ["printables_token", "printables_session_cookie"],
                "cookie_count": len(auth_cookies),
            },
            msg,
        )
        return

    if source == "makerworld":
        pairs = [
            f"{c['name']}={c['value']}"
            for c in cookies
            if isinstance(c, dict) and domain in (c.get("domain") or "")
        ]
        if not pairs:
            fail(f"No cookies for {domain} found in state file.", code="INVALID_STATE_FILE")
        cookie_header = "; ".join(pairs)
        if not dry_run:
            CookieStore().import_storage_state(state_file, persist=True, replace_domains=True)
            cfg.set("makerworld_session_cookie", cookie_header)
            cfg.save()
        msg = (
            f"{'[dry-run] Would save' if dry_run else 'Saved'} {len(pairs)} makerworld cookies "
            "as session cookie header."
        )
        _emit_result(
            opts,
            {
                "source": "makerworld",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_key": "makerworld_session_cookie",
            },
            msg,
        )
        return

    if source == "traceparts":
        traceparts_cookies = [
            c
            for c in cookies
            if isinstance(c, dict)
            and (c.get("name") or "").strip()
            and domain in (c.get("domain") or "").lower()
        ]
        if not traceparts_cookies:
            fail(f"No cookies for {domain} found in state file.", code="INVALID_STATE_FILE")
        cookie_header = _cookie_header_from_state(cookies, domain)
        if not cookie_header:
            fail(
                f"No usable cookies for {domain} found in state file.",
                code="INVALID_STATE_FILE",
            )
        if not dry_run:
            CookieStore().import_storage_state(
                state_file,
                persist=True,
                replace_domains=True,
                domains=(domain,),
            )
            cfg.set("traceparts_session_cookie", cookie_header)
            cfg.save()
        count = len(cookie_header.split("; "))
        store_note = (
            "(dry-run; no files changed)"
            if dry_run
            else "(unified cookie store updated: ~/.config/stlhunt/cookies.json)"
        )
        msg = (
            f"{'[dry-run] Would save' if dry_run else 'Saved'} {count} TraceParts cookies as "
            f"traceparts_session_cookie {store_note}. "
            "Tip: set traceparts_format (default stl; also step, iges, 3mf, ...)."
        )
        _emit_result(
            opts,
            {
                "source": "traceparts",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_key": "traceparts_session_cookie",
            },
            msg,
        )
        return

    if source == "mmf":
        mmf_cookies = [
            c
            for c in cookies
            if isinstance(c, dict)
            and (c.get("name") or "").strip()
            and domain in (c.get("domain") or "").lower()
        ]
        if not mmf_cookies:
            fail(f"No cookies for {domain} found in state file.", code="INVALID_STATE_FILE")
        cookie_header = _cookie_header_from_state(cookies, domain)
        if not cookie_header:
            fail(
                f"No usable cookies for {domain} found in state file.",
                code="INVALID_STATE_FILE",
            )
        if not dry_run:
            CookieStore().import_storage_state(
                state_file,
                persist=True,
                replace_domains=True,
                domains=(domain,),
            )
            cfg.set("mmf_session_cookie", cookie_header)
            cfg.save()
        store_note = "(dry-run; no files changed)" if dry_run else "(unified cookie store updated)"
        msg = (
            f"{'[dry-run] Would save' if dry_run else 'Saved'} {len(cookie_header.split('; '))} "
            f"MyMiniFactory cookies as mmf_session_cookie {store_note}."
        )
        _emit_result(
            opts,
            {
                "source": "mmf",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_key": "mmf_session_cookie",
            },
            msg,
        )
        return

    if source == "thingiverse":
        from stlhunt.sources.thingiverse import extract_storage_state_token

        token = extract_storage_state_token(data)
        if not token:
            fail(
                "No Thingiverse tv_access_token JWT found in state file origins. "
                "Run `python tools/thingiverse_login.py` to log in headlessly.",
                code="INVALID_STATE_FILE",
            )
        if dry_run:
            cookie_count = sum(
                1
                for c in cookies
                if isinstance(c, dict)
                and (c.get("name") or "").strip()
                and domain in (c.get("domain") or "").lower()
            )
        else:
            store = CookieStore()
            cookie_count = store.import_storage_state(
                state_file,
                persist=True,
                replace_domains=True,
                domains=(domain,),
            )
        if not cookie_count:
            fail(
                "No Thingiverse cookies found in state file. "
                "Run `python tools/thingiverse_login.py` to log in headlessly.",
                code="INVALID_STATE_FILE",
            )
        if not dry_run:
            cfg.set("thingiverse_token", token)
            cfg.save()
        store_note = (
            "(dry-run; no files changed)"
            if dry_run
            else "(unified cookie store updated: ~/.config/stlhunt/cookies.json)"
        )
        msg = (
            f"{'[dry-run] Would save' if dry_run else 'Saved'} Thingiverse session token and "
            f"{cookie_count} cookies {store_note}."
        )
        _emit_result(
            opts,
            {
                "source": "thingiverse",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_key": "thingiverse_token",
            },
            msg,
        )
        return

    if source == "grabcad":
        session = next(
            (
                c.get("value")
                for c in cookies
                if isinstance(c, dict)
                and c.get("name") == "_grabcad_session"
                and domain in (c.get("domain") or "").lower()
            ),
            None,
        )
        if not session:
            fail(
                "No _grabcad_session cookie found in state file. "
                "Run `python tools/grabcad_login.py` to log in first.",
                code="INVALID_STATE_FILE",
            )
        if not dry_run:
            CookieStore().import_storage_state(state_file, persist=True, replace_domains=True)
            cfg.set("grabcad_session_cookie", session)
            cfg.save()
        _emit_result(
            opts,
            {
                "source": "grabcad",
                "saved": not dry_run,
                "dry_run": dry_run,
                "config_key": "grabcad_session_cookie",
            },
            f"{'[dry-run] Would save' if dry_run else 'Saved'} _grabcad_session cookie "
            "as grabcad_session_cookie.",
        )
        return


@auth_app.command("import-cookies")
def auth_import_cookies(
    source: Annotated[str, typer.Argument(help="Platform: thingiverse|grabcad|cgtrader")],
    cookie_file: Annotated[Path | None, typer.Argument(help="Netscape cookie file path")] = None,
    from_browser: Annotated[
        str | None,
        typer.Option(
            "--from-browser",
            help="Browser to extract cookies from: chrome|firefox|safari",
        ),
    ] = None,
    dry_run: Annotated[
        bool,
        typer.Option("--dry-run", help="Validate and show what would be imported without writing"),
    ] = False,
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
    """Import session cookies from a browser or Netscape cookie file.

    Examples:
        stlhunt auth import-cookies thingiverse ~/Downloads/cookies.txt
        stlhunt auth import-cookies grabcad --from-browser firefox
        stlhunt auth import-cookies thingiverse ~/Downloads/cookies.txt --dry-run
    """
    opts = _begin_output(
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
    from stlhunt.config import get_config

    domain = _DOMAIN_MAP.get(source)
    cookie_name = _COOKIE_NAME_MAP.get(source)
    if domain is None or cookie_name is None:
        valid = "|".join(_DOMAIN_MAP.keys())
        fail(
            f"Cookie import not supported for {source!r}. Supported: {valid}",
            code="UNSUPPORTED_SOURCE",
        )

    config_key = AUTH_KEY_MAP.get(source)
    if config_key is None:
        fail(f"No config key mapping for {source!r}.", code="UNSUPPORTED_SOURCE")

    token: str | None = None
    if from_browser is not None:
        try:
            import browser_cookie3  # type: ignore[import-not-found]
        except ImportError:
            fail(
                "browser-cookie3 is not installed. Run: pip install browser-cookie3",
                code="MISSING_DEPENDENCY",
                exit_code=3,
            )
        fn = getattr(browser_cookie3, from_browser, None)
        if fn is None:
            fail(
                f"Unknown browser: {from_browser!r}. Valid: chrome, firefox, safari",
                code="USAGE_ERROR",
                exit_code=2,
            )
        try:
            jar = fn(domain_name=domain)
        except Exception as exc:
            handle_unexpected_error(exc, context="Failed to read browser cookies")
        token = next((c.value for c in jar if c.name == cookie_name), None)
        if token is None:
            fail(
                f"Cookie '{cookie_name}' not found for {domain} in {from_browser}. "
                "Make sure you are logged in and the browser profile is accessible.",
                code="COOKIE_NOT_FOUND",
            )
    elif cookie_file is not None:
        if not cookie_file.exists():
            fail(f"Cookie file not found: {cookie_file}", code="FILE_NOT_FOUND")
        token = _parse_netscape_cookie(cookie_file, domain, cookie_name)
        if token is None:
            fail(
                f"Cookie '{cookie_name}' for domain '{domain}' not found in {cookie_file}.",
                code="COOKIE_NOT_FOUND",
            )
    else:
        fail(
            "Provide either --from-browser <browser> or a cookie file path as argument.",
            code="USAGE_ERROR",
            exit_code=2,
        )

    if not dry_run:
        cfg = get_config()
        cfg.set(config_key, token)
        cfg.save()
        from stlhunt.session_store import CookieStore

        CookieStore().add(cookie_name, token, domain, persist=True)
    _emit_result(
        opts,
        {
            "source": source,
            "saved": not dry_run,
            "dry_run": dry_run,
            "config_key": config_key,
        },
        f"{'[dry-run] Would save' if dry_run else 'Saved'} {source} session cookie "
        "to config + unified cookie store.",
    )


# ---------------------------------------------------------------------------
# Top-level built-in commands
# ---------------------------------------------------------------------------


def _version_text() -> str:
    return (
        f"stlhunt {__version__}\n"
        "Copyright (c) 2024-2026 roboalchemist\n"
        "License MIT: https://opensource.org/licenses/MIT"
    )


@app.command()
def version(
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
    """Print the stlhunt version and exit.

    Examples:
        stlhunt version --json
    """
    opts = _begin_output(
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
    payload = {
        "name": "stlhunt",
        "version": __version__,
        "copyright": "Copyright (c) 2024-2026 roboalchemist",
        "license": "MIT",
    }
    if opts.mode == "json":
        render_json(payload, opts)
    elif opts.mode == "plaintext":
        render_plaintext(payload, opts)
    else:
        typer.echo(_version_text())


@app.command()
def docs() -> None:
    """Print the embedded stlhunt README documentation to stdout.

    Examples:
        stlhunt docs | less
    """
    typer.echo(read_readme().rstrip("\n"))


@app.command()
def completion(
    shell: Annotated[str, typer.Argument(help="Shell: bash|zsh|fish")] = "bash",
) -> None:
    """Print a shell completion script for bash, zsh, or fish.

    Examples:
        stlhunt completion bash > ~/.stlhunt-completion.bash
    """
    shell_name = shell.lower()
    if shell_name not in {"bash", "zsh", "fish"}:
        fail(
            f"Unsupported shell: {shell}. Valid: bash, zsh, fish",
            code="USAGE_ERROR",
            exit_code=2,
        )
    try:
        from click.shell_completion import get_completion_class
        from typer.main import get_command

        comp_cls = get_completion_class(shell_name)
        if comp_cls is None:
            fail(
                f"Unsupported shell: {shell}. Valid: bash, zsh, fish",
                code="USAGE_ERROR",
                exit_code=2,
            )
        command = get_command(app)
        comp = comp_cls(command, {}, "stlhunt", "_STLHUNT_COMPLETE")
        typer.echo(comp.source(), nl=False)
    except typer.Exit:
        raise
    except Exception as exc:
        handle_unexpected_error(exc, context="Completion generation failed")


# ---------------------------------------------------------------------------
# Version callback (--version flag on root)
# ---------------------------------------------------------------------------


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(_version_text())
        raise typer.Exit()


@app.callback()
def main(
    version_flag: Annotated[
        bool | None,
        typer.Option(
            "--version",
            "-V",
            callback=_version_callback,
            is_eager=True,
            help="Show version and exit.",
        ),
    ] = None,
    fmt: Annotated[
        str | None,
        typer.Option("--format", help="Default output format: json|table|plaintext"),
    ] = None,
    output: Annotated[
        Path | None,
        typer.Option("--output", "-o", help="Write command output to FILE instead of stdout"),
    ] = None,
    json_output: JsonOption = False,
    plaintext: PlaintextOption = False,
    no_color: NoColorOption = False,
    verbose: VerboseOption = False,
    quiet: QuietOption = False,
    silent: SilentOption = False,
    debug: DebugOption = False,
    fields: FieldsOption = None,
    jq_expr: JQOption = None,
) -> None:
    """stlhunt — search, download, and visualize 3D printing files."""
    reset_runtime_options()
    configure_runtime(
        fmt=fmt,
        json_output=json_output,
        plaintext=plaintext,
        no_color=no_color,
        verbose=verbose,
        quiet=quiet,
        silent=silent,
        debug=debug,
        fields=fields,
        jq_expr=jq_expr,
        output_path=output,
    )
    if output is not None:
        redirect_stdout_to_file(output)
