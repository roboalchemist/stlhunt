# stlhunt Configuration Reference

stlhunt stores configuration in `~/.config/stlhunt/config.json` (directory mode `0700`, file mode `0600`) and session cookies in the sibling unified cookie jar `~/.config/stlhunt/cookies.json` (mode `0600`).

## Precedence

Values resolve in this order (highest first):

1. **Environment variable** (`STLHUNT_*`; see table below)
2. **gopass** secret under `env/<ENV_VAR>` (optional)
3. **`~/.config/stlhunt/config.json`** (managed with `stlhunt config set` / `stlhunt auth set`)
4. Dataclass default (`null` / documented default)

Never commit `config.json`, `cookies.json`, `*_state.json`, `*-session.json`, or API keys/cookies to git.

## `config.json` schema (JSONC)

```jsonc
{
  // ── MyMiniFactory ──────────────────────────────────────────────
  "mmf_api_key": null,              // official API key (optional fallback)
  "mmf_session_cookie": null,       // website Cookie header from tools/myminifactory_login.py

  // ── Cults3D ────────────────────────────────────────────────────
  "cults3d_api_key": null,          // API key
  "cults3d_username": null,         // account username

  // ── Thingiverse ────────────────────────────────────────────────
  "thingiverse_token": null,        // website v2 JWT from tools/thingiverse_login.py, or legacy OAuth token

  // ── CGTrader ───────────────────────────────────────────────────
  "cgtrader_api_token": null,       // official REST API token

  // ── GrabCAD ────────────────────────────────────────────────────
  "grabcad_session_cookie": null,   // _grabcad_session cookie value (optional helper)

  // ── Smithsonian ────────────────────────────────────────────────
  "smithsonian_api_key": null,      // optional; falls back to shared DEMO_KEY

  // ── Printables ─────────────────────────────────────────────────
  "printables_token": null,         // optional bearer token
  "printables_session_cookie": null,// optional auth.* Cookie header

  // ── MakerWorld ─────────────────────────────────────────────────
  "makerworld_session_cookie": null,// optional Cookie header

  // ── TraceParts ─────────────────────────────────────────────────
  "traceparts_session_cookie": null,// validated Cookie header
  "traceparts_email": null,         // optional helper credential metadata
  "traceparts_password": null,      // optional helper credential metadata
  "traceparts_format": "stl",       // stl (default), step, iges, 3mf, ...

  // ── Proxy routing ──────────────────────────────────────────────
  "proxy_url": null,                // e.g. "http://user:pass@host:port"
  "webshare_api_key": null,         // auto-resolve proxy from Webshare
  "webshare_proxy_address": null,   // optional pinned IP:port (e.g. "203.0.113.10")
  "use_proxy_for": [],              // [] or ["all"], or source names e.g. ["printables", "makerworld"]

  // ── Preference fields (stored; pass command flags for now) ─────
  "default_format": "table",        // table | json | plaintext
  "default_limit": 10,
  "download_dir": "~/Downloads/stlhunt",
  "render_size": 512,
  "render_angles": 3
}
```

Fields marked sensitive (`*_api_key`, `*_token`, `*_password`, `*_session_cookie`, `proxy_url`, etc.) are masked by `stlhunt config get`, `stlhunt config list`, and `stlhunt config set`.

## Environment variable overrides

| Config field | Environment variable | Alias / notes |
|---|---|---|
| `mmf_api_key` | `STLHUNT_MMF_API_KEY` | MyMiniFactory official API key |
| `mmf_session_cookie` | `STLHUNT_MMF_SESSION_COOKIE` | Website session cookie header |
| `cults3d_api_key` | `STLHUNT_CULTS3D_API_KEY` | Cults3D API key |
| `cults3d_username` | `STLHUNT_CULTS3D_USERNAME` | Cults3D username |
| `thingiverse_token` | `STLHUNT_THINGIVERSE_TOKEN` | Website JWT or legacy OAuth token |
| `cgtrader_api_token` | `STLHUNT_CGTRADER_API_TOKEN` | CGTrader REST token |
| `grabcad_session_cookie` | `STLHUNT_GRABCAD_SESSION_COOKIE` | `_grabcad_session` cookie value |
| `smithsonian_api_key` | `STLHUNT_SMITHSONIAN_API_KEY` | Optional; `DEMO_KEY` fallback |
| `printables_token` | `STLHUNT_PRINTABLES_TOKEN` | Optional bearer token |
| `printables_session_cookie` | `STLHUNT_PRINTABLES_SESSION_COOKIE` | Optional auth.* Cookie header |
| `makerworld_session_cookie` | `STLHUNT_MAKERWORLD_SESSION_COOKIE` | Optional Cookie header |
| `traceparts_session_cookie` | `STLHUNT_TRACEPARTS_SESSION_COOKIE` | Validated TraceParts Cookie header |
| `traceparts_email` | `STLHUNT_TRACEPARTS_EMAIL` | Login helper metadata |
| `traceparts_password` | `STLHUNT_TRACEPARTS_PASSWORD` | Login helper metadata |
| `traceparts_format` | `STLHUNT_TRACEPARTS_FORMAT` | Preferred CAD format |
| `proxy_url` | `STLHUNT_PROXY_URL` | Static proxy URL |
| `webshare_api_key` | `STLHUNT_WEBSHARE_API_KEY` | Alias: `WEBSHARE_API_KEY` |

Additional runtime/helper environment variables:

| Variable | Purpose | Default |
|---|---|---|
| `ANTHROPIC_API_KEY` | Required for `stlhunt assess` | unset |
| `NO_COLOR` | Disable colored output when present | unset |
| `STLHUNT_HTTP_BACKEND` | `httpx` for unit-test mocks only; production uses `curl_cffi` | `curl_cffi` |
| `STLHUNT_IMPERSONATE` | Override curl_cffi browser profile | `chrome124` |
| `STLHUNT_MAX_RETRY_AFTER` | Max seconds to honor HTTP 429 `Retry-After` | `10` |
| `STLHUNT_OP_VAULT` | Default vault name for `--op-item` helpers | `Private` |
| `STLHUNT_MMF_EMAIL` / `STLHUNT_MMF_PASSWORD` | `tools/myminifactory_login.py` credentials | unset |
| `STLHUNT_THINGIVERSE_EMAIL` / `STLHUNT_THINGIVERSE_PASSWORD` | `tools/thingiverse_login.py` credentials | unset |
| `STLHUNT_TRACEPARTS_EMAIL` / `STLHUNT_TRACEPARTS_PASSWORD` | `tools/traceparts_login.py` credentials | unset |
| `STLHUNT_GRABCAD_EMAIL` / `STLHUNT_GRABCAD_PASSWORD` | `tools/grabcad_login.py` credentials | unset |

## Files

| Path | Mode | Purpose |
|---|---:|---|
| `~/.config/stlhunt/config.json` | `0600` | Persistent configuration (API keys, cookies, preferences) |
| `~/.config/stlhunt/cookies.json` | `0600` | Unified cookie jar shared by all source adapters |
| `~/.config/stlhunt/cookies.json.lock` | `0600` | Advisory cross-process lock for cookie writes |
| `~/.config/stlhunt/printables_state.json` | `0600` | Optional saved Playwright/camoufox state (`auth import-state printables`) |
| `~/.config/stlhunt/makerworld_state.json` | `0600` | Optional saved session state (`auth import-state makerworld`) |
| `~/.config/stlhunt/traceparts_state.json` | `0600` | Validated TraceParts state from headless helper |
| `~/.config/stlhunt/thingiverse_state.json` | `0600` | Validated Thingiverse state/JWT from headless helper |
| `~/.config/stlhunt/myminifactory_state.json` | `0600` | Validated MyMiniFactory state from headless helper |
| `~/.config/stlhunt/grabcad_state.json` | `0600` | Optional GrabCAD state from login helper |
| `<tmp>/stlhunt-collages/<slug>_<ts>_<id>/` | tmp | Auto-generated search page (`collage.png`, manifest, thumbnails) |
| `~/Downloads/stlhunt/bulk/` | user | Default destination for `stlhunt bulk fetch` |

## Global CLI output options

Global options are accepted both before the subcommand (root callback) and after data-returning subcommands (`render`/`gallery` use `-o/--output` for their own output path when placed after the command):

| Flag | Short | Meaning |
|---|---|---|
| `--json` | `-j` | JSON output to stdout |
| `--plaintext` | `-p` | Tab-separated stdout output for piping |
| `--format` | `-f` (where not `--force`) | Output format: `table`, `json`, `plaintext` |
| `--fields` | — | Comma-separated JSON field selection (dot notation supported) |
| `--jq` | — | jq expression applied to JSON output (requires/implies JSON mode) |
| `--no-color` | — | Disable colored output (also honors `NO_COLOR`) |
| `--verbose` | `-v` | Progress information on stderr |
| `--quiet` | `-q` | Suppress non-error stderr output |
| `--silent` | — | Synonym for `--quiet` |
| `--debug` | — | Debug logging on stderr |
| `--output` | `-o` | Write command output to FILE instead of stdout |

Exit codes: `0` success, `1` user error (bad ref/credentials/not found), `2` usage error (invalid flag/value/arguments), `3` system/runtime error (network/filesystem/missing runtime dependency). In JSON mode errors are structured JSON on stderr.

## Management commands

```bash
stlhunt config get <key>
stlhunt config set <key> <value> [--dry-run]
stlhunt config list --json
stlhunt auth status --json
stlhunt auth set <source> <token-or-cookie> [--dry-run]
stlhunt auth import-state <source> <state.json> [--dry-run]
stlhunt auth import-cookies <source> <cookies.txt> [--from-browser chrome|firefox|safari] [--dry-run]
stlhunt skill add [--dest DIR] [--dry-run]
```

`--dry-run` on the mutating commands validates inputs and prints the preview
without writing `config.json`, `cookies.json`, or skill files.
