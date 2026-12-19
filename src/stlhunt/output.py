"""Shared agent-forward output helpers and global CLI runtime options.

Every data-returning command routes stdout through this module so output is
consistent across table, JSON, and plaintext modes, and so global flags such
as ``--json``, ``--plaintext``, ``--fields``, ``--jq``, ``--no-color``,
``--verbose``, ``--quiet``, ``--silent``, and ``--debug`` behave uniformly.

stdout is reserved for data. Progress, warnings, debug logging, and errors
always go to stderr; in JSON mode errors are emitted as structured JSON.
"""

from __future__ import annotations

import atexit
import dataclasses
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

import typer

OutputMode = Literal["table", "json", "plaintext"]
_VALID_MODES = {"table", "json", "plaintext"}


# ---------------------------------------------------------------------------
# Reusable Typer option annotations for subcommands
# ---------------------------------------------------------------------------

JsonOption = Annotated[bool, typer.Option("--json", "-j", help="Output JSON to stdout")]
PlaintextOption = Annotated[
    bool, typer.Option("--plaintext", "-p", help="Tab-separated stdout output for piping")
]
FieldsOption = Annotated[
    str | None,
    typer.Option("--fields", help="Comma-separated fields to include in JSON output"),
]
JQOption = Annotated[str | None, typer.Option("--jq", help="jq expression to filter JSON output")]
NoColorOption = Annotated[bool, typer.Option("--no-color", help="Disable colored output")]
VerboseOption = Annotated[
    bool,
    typer.Option("--verbose", "-v", help="Print progress information to stderr"),
]
QuietOption = Annotated[
    bool, typer.Option("--quiet", "-q", help="Suppress non-error stderr output")
]
SilentOption = Annotated[
    bool, typer.Option("--silent", help="Suppress non-error stderr output (synonym for --quiet)")
]
DebugOption = Annotated[bool, typer.Option("--debug", help="Print debug logging to stderr")]
OutputOption = Annotated[
    Path | None,
    typer.Option("--output", "-o", help="Write command output to FILE instead of stdout"),
]


# ---------------------------------------------------------------------------
# Runtime options
# ---------------------------------------------------------------------------


@dataclass
class RuntimeOptions:
    """Process-local options set by the root callback and command flags."""

    fmt: str | None = None
    json_output: bool = False
    plaintext: bool = False
    no_color: bool = False
    verbose: bool = False
    quiet: bool = False
    silent: bool = False
    debug: bool = False
    fields: str | None = None
    jq: str | None = None
    output_path: Path | None = None
    active_mode: str | None = None


@dataclass
class OutputOptions:
    """Resolved output settings for one command invocation."""

    mode: OutputMode
    fields: str | None = None
    jq: str | None = None
    no_color: bool = False

    @property
    def is_json(self) -> bool:
        return self.mode == "json"

    @property
    def is_plaintext(self) -> bool:
        return self.mode == "plaintext"


_RUNTIME = RuntimeOptions()


def reset_runtime_options() -> None:
    """Reset module runtime options (called by root callback and tests)."""
    global _RUNTIME
    _RUNTIME = RuntimeOptions()


def get_runtime_options() -> RuntimeOptions:
    """Return the active runtime options object."""
    return _RUNTIME


def configure_runtime(
    *,
    fmt: str | None = None,
    json_output: bool = False,
    plaintext: bool = False,
    no_color: bool = False,
    verbose: bool = False,
    quiet: bool = False,
    silent: bool = False,
    debug: bool = False,
    fields: str | None = None,
    jq_expr: str | None = None,
    output_path: Path | None = None,
) -> RuntimeOptions:
    """Merge per-command flags into the runtime options (truthy flags win)."""
    rt = _RUNTIME
    if fmt is not None:
        rt.fmt = fmt
    if json_output:
        rt.json_output = True
    if plaintext:
        rt.plaintext = True
    if no_color:
        rt.no_color = True
    if verbose:
        rt.verbose = True
    if quiet:
        rt.quiet = True
    if silent:
        rt.silent = True
    if debug:
        rt.debug = True
    if fields is not None:
        rt.fields = fields
    if jq_expr is not None:
        rt.jq = jq_expr
    if output_path is not None:
        rt.output_path = output_path
    return rt


def _effective_no_color(no_color: bool) -> bool:
    return bool(no_color or _RUNTIME.no_color or "NO_COLOR" in os.environ)


def resolve_output_options(fmt: str = "table") -> OutputOptions:
    """Resolve output mode/fields/jq from command format + global flags."""
    rt = _RUNTIME
    if fmt not in _VALID_MODES:
        fail(
            f"Invalid format: {fmt}. Valid: json, table, plaintext",
            code="USAGE_ERROR",
            exit_code=2,
        )
    if rt.json_output and rt.plaintext:
        fail(
            "--json and --plaintext are mutually exclusive",
            code="USAGE_ERROR",
            exit_code=2,
        )

    if rt.json_output:
        mode = "json"
    elif rt.plaintext:
        mode = "plaintext"
    elif fmt != "table":
        mode = fmt
    elif rt.fmt is not None:
        if rt.fmt not in _VALID_MODES:
            fail(
                f"Invalid format: {rt.fmt}. Valid: json, table, plaintext",
                code="USAGE_ERROR",
                exit_code=2,
            )
        mode = rt.fmt
    else:
        mode = "table"

    if rt.fields or rt.jq:
        if mode == "plaintext":
            fail(
                "--fields/--jq cannot be combined with --plaintext",
                code="USAGE_ERROR",
                exit_code=2,
            )
        if mode == "table":
            mode = "json"

    rt.active_mode = mode
    return OutputOptions(
        mode=mode,  # type: ignore[arg-type]
        fields=rt.fields,
        jq=rt.jq,
        no_color=_effective_no_color(False),
    )


# ---------------------------------------------------------------------------
# Errors and logging (stderr)
# ---------------------------------------------------------------------------


def _error_is_json() -> bool:
    rt = _RUNTIME
    return bool(rt.json_output or rt.active_mode == "json" or rt.fmt == "json")


def emit_error(
    message: str,
    *,
    code: str = "USER_ERROR",
    exit_code: int = 1,
    recoverable: bool = False,
    suggestion: str | None = None,
) -> None:
    """Write an error to stderr (structured JSON when JSON mode is active)."""
    if _error_is_json():
        payload: dict[str, Any] = {
            "code": code,
            "message": message,
            "recoverable": recoverable,
        }
        if suggestion:
            payload["suggestion"] = suggestion
        typer.echo(json.dumps(payload, indent=2), err=True)
    else:
        typer.echo(message, err=True)


def fail(
    message: str,
    *,
    code: str = "USER_ERROR",
    exit_code: int = 1,
    recoverable: bool = False,
    suggestion: str | None = None,
) -> None:
    """Emit an error to stderr and terminate with *exit_code*."""
    emit_error(
        message,
        code=code,
        exit_code=exit_code,
        recoverable=recoverable,
        suggestion=suggestion,
    )
    raise typer.Exit(exit_code)


def warn(message: str) -> None:
    """Emit a warning to stderr unless quiet/silent is active."""
    rt = _RUNTIME
    if rt.quiet or rt.silent:
        return
    typer.echo(message, err=True)


def progress(message: str) -> None:
    """Emit progress output to stderr only in verbose/debug mode."""
    rt = _RUNTIME
    if rt.quiet or rt.silent:
        return
    if rt.verbose or rt.debug:
        typer.echo(message, err=True)


def debug_log(message: str) -> None:
    """Emit debug output to stderr only when --debug is active."""
    rt = _RUNTIME
    if rt.debug and not rt.silent and not rt.quiet:
        typer.echo(f"[debug] {message}", err=True)


# ---------------------------------------------------------------------------
# Output rendering (stdout)
# ---------------------------------------------------------------------------


def _to_plain(data: Any) -> Any:
    """Convert Pydantic models, dataclasses, paths, and exotic values."""
    if hasattr(data, "model_dump"):
        return data.model_dump(mode="json")
    if dataclasses.is_dataclass(data) and not isinstance(data, type):
        return {k: _to_plain(v) for k, v in dataclasses.asdict(data).items()}
    if isinstance(data, dict):
        return {str(k): _to_plain(v) for k, v in data.items()}
    if isinstance(data, (list, tuple, set)):
        return [_to_plain(v) for v in data]
    if isinstance(data, Path):
        return str(data)
    return data


def _set_nested(target: dict[str, Any], keys: list[str], value: Any) -> None:
    cur = target
    for key in keys[:-1]:
        nxt = cur.get(key)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[key] = nxt
        cur = nxt
    cur[keys[-1]] = value


def filter_fields(data: Any, fields: str) -> Any:
    """Select comma-separated fields (dot notation supported) from JSON data."""
    names = [f.strip() for f in fields.split(",") if f.strip()]
    if not names:
        return data

    def _filter_one(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        out: dict[str, Any] = {}
        for name in names:
            keys = name.split(".")
            cur: Any = item
            found = True
            for key in keys:
                if isinstance(cur, dict) and key in cur:
                    cur = cur[key]
                else:
                    found = False
                    break
            if found:
                _set_nested(out, keys, cur)
        return out

    if isinstance(data, list):
        return [_filter_one(item) for item in data]
    return _filter_one(data)


def jq_transform(data: Any, expression: str) -> str:
    """Apply a jq expression to JSON *data* and return jq's stdout text."""
    jq_bin = shutil.which("jq")
    if not jq_bin:
        fail(
            "jq executable not found in PATH; install jq to use --jq",
            code="JQ_NOT_FOUND",
            exit_code=3,
            suggestion="Install jq (e.g. brew install jq) or omit --jq",
        )
    proc = subprocess.run(
        [jq_bin, "-S", expression],
        input=json.dumps(data, default=str),
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        message = proc.stderr.strip() or "invalid jq expression"
        fail(f"jq error: {message}", code="JQ_ERROR", exit_code=2)
    return proc.stdout


def render_json(data: Any, opts: OutputOptions) -> None:
    """Write JSON data to stdout, optionally filtered by --fields/--jq."""
    plain = _to_plain(data)
    if opts.fields:
        plain = filter_fields(plain, opts.fields)
    if opts.jq:
        rendered = jq_transform(plain, opts.jq)
        if rendered:
            typer.echo(rendered.rstrip("\n"))
        return
    typer.echo(json.dumps(plain, indent=2, default=str))


def _plain_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(_to_plain(value), separators=(",", ":"), default=str)
    return str(value)


def render_plaintext(
    data: Any,
    opts: OutputOptions | None = None,
    *,
    columns: list[str] | None = None,
) -> None:
    """Write tab-separated data (header + rows) to stdout."""
    _ = opts
    plain = _to_plain(data)
    rows: list[Any]
    if isinstance(plain, list):
        rows = plain
    else:
        rows = [plain]
    if not rows:
        return
    if all(isinstance(row, dict) for row in rows):
        keys = columns or list(rows[0].keys())
        typer.echo("\t".join(str(k) for k in keys))
        for row in rows:
            typer.echo("\t".join(_plain_value(row.get(k)) for k in keys))
        return
    for row in rows:
        if isinstance(row, (list, tuple)):
            typer.echo("\t".join(_plain_value(v) for v in row))
        else:
            typer.echo(_plain_value(row))


def make_console(opts: OutputOptions | None = None, **kwargs: Any) -> Any:
    """Create a Rich Console honoring --no-color, NO_COLOR, and TTY detection."""
    from rich.console import Console

    no_color = opts.no_color if opts is not None else _effective_no_color(False)
    color_system = None if no_color else "auto"
    return Console(no_color=no_color, color_system=color_system, highlight=False, **kwargs)


def exit_code_for_exception(exc: BaseException) -> int:
    """Map an unexpected exception to GNU-style CLI exit codes."""
    import httpx

    if isinstance(exc, (httpx.HTTPError, OSError, TimeoutError, ConnectionError)):
        return 3
    if isinstance(exc, ValueError):
        return 1
    if isinstance(exc, RuntimeError):
        return 1
    return 3


def handle_unexpected_error(exc: BaseException, *, context: str = "Error") -> None:
    """Emit a clean error (never a traceback) and exit with a mapped code."""
    import httpx

    exit_code = exit_code_for_exception(exc)
    code = "SYSTEM_ERROR" if exit_code == 3 else "USER_ERROR"
    if isinstance(exc, httpx.HTTPError):
        message = f"{context}: network/system error: {exc}"
    else:
        message = f"{context}: {exc}"
    fail(message, code=code, exit_code=exit_code)


# ---------------------------------------------------------------------------
# Built-in documentation loaders
# ---------------------------------------------------------------------------


def read_readme() -> str:
    """Return README contents from repo/install tree or package metadata."""
    candidates = [
        Path(__file__).resolve().parent / "README.md",
        Path(__file__).resolve().parents[2] / "README.md",
    ]
    for path in candidates:
        try:
            if path.is_file():
                return path.read_text(encoding="utf-8")
        except OSError:
            continue
    try:
        from importlib.metadata import metadata

        desc = metadata("stlhunt").get("Description")
        if desc:
            return desc
    except Exception:
        pass
    return "stlhunt — CLI for searching, downloading, and visualizing 3D printing files.\n"


def find_skill_dir() -> Path | None:
    """Locate bundled or repository skill directory."""
    candidates = [
        Path(__file__).resolve().parent / "skill",
        Path(__file__).resolve().parents[2] / "skill",
    ]
    for path in candidates:
        if (path / "SKILL.md").is_file():
            return path
    return None


def stdout_is_tty() -> bool:
    """Return True when stdout is attached to an interactive terminal."""
    return bool(getattr(sys.stdout, "isatty", lambda: False)())


_ACTIVE_OUTPUT_HANDLE: Any = None
_ORIGINAL_STDOUT: Any = None


def redirect_stdout_to_file(path: Path | str) -> Path:
    """Redirect stdout to *path* for the rest of this process invocation.

    The previous ``sys.stdout`` object is kept alive in a module global so an
    outer capture wrapper (Click/Typer ``CliRunner``, pytest ``capsys``, or an
    embedding process) is not garbage-collected and closed while redirected.
    """
    global _ACTIVE_OUTPUT_HANDLE, _ORIGINAL_STDOUT
    out_path = Path(path).expanduser()
    if _ACTIVE_OUTPUT_HANDLE is not None:
        _close_output_handle()
    try:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        handle = out_path.open("w", encoding="utf-8")
    except OSError as exc:
        fail(f"Cannot open output file {out_path}: {exc}", code="OUTPUT_ERROR", exit_code=3)
    _ACTIVE_OUTPUT_HANDLE = handle
    _ORIGINAL_STDOUT = sys.stdout
    sys.stdout = handle
    atexit.register(_close_output_handle)
    return out_path


def _close_output_handle() -> None:
    global _ACTIVE_OUTPUT_HANDLE, _ORIGINAL_STDOUT
    handle = _ACTIVE_OUTPUT_HANDLE
    if handle is not None:
        if _ORIGINAL_STDOUT is not None and sys.stdout is handle:
            sys.stdout = _ORIGINAL_STDOUT
        try:
            handle.close()
        except OSError:
            pass
        _ACTIVE_OUTPUT_HANDLE = None
        _ORIGINAL_STDOUT = None
