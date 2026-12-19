# stlhunt

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](pyproject.toml)
[![Version 0.1.3](https://img.shields.io/badge/version-0.1.3-informational.svg)](CHANGELOG.md)

A Python CLI for searching, downloading, and visualizing 3D printing / CAD
files. stlhunt searches **29 sources** — 22 marketplace, gallery, and dataset
adapters plus 7 open CAD repositories — and includes an **84-source** curated
bulk catalog of open-license CAD libraries and public research datasets.

**Documentation:** [Architecture](docs/architecture.md) ·
[Configuration](docs/config.md) · [Source APIs](docs/sources.md) ·
[Command reference](skill/reference/commands.md) · [llms.txt](llms.txt) ·
[Changelog](CHANGELOG.md)

## Features

- **Search** 22 marketplace/gallery sources in parallel with one query, or
  query the 7 open CAD repositories with `--source open` / `--source <name>`.
  Omit `--limit` to use each source's natural website page size.
- **Visual search pages** — every non-empty search auto-generates a temp
  search-page folder with parallel-downloaded thumbnails, `collage.png`, and
  `collage_manifest.json` for visual / LLM triage (`--no-collage` opts out).
- **Bulk fetch** 84 curated open-license sources — CAD/research datasets, ECAD and mechanical libraries, and robotics/simulation assets (`stlhunt bulk`, `--dry-run` supported).
- **Download** model files (STL/CAD) and preview images into `{source}_{id}/`
  directories.
- **Render** STL models to isometric PNG views using PyVista.
- **Gallery** — build a self-contained base64 HTML gallery and Pillow mosaic
  wall from a folder.
- **Assess** — use Claude Vision (Haiku by default) to score model fit against
  a description of your need.
- **Browser-like HTTP** — `curl_cffi` Chrome impersonation, retries, unified
  persistent cookie jar, and optional proxy routing.
- **Agent-forward CLI** — `--json/-j`, `--plaintext/-p`, `--fields`, `--jq`,
  `--no-color`, `--verbose/-v`, `--quiet/-q`, `--silent`, `--debug`,
  `--output`, structured JSON errors, and GNU-style exit codes (0/1/2/3).

## Installation

Requires Python 3.11+.

stlhunt is **not yet published on PyPI**. Install from source:

```bash
git clone https://github.com/roboalchemist/stlhunt.git
cd stlhunt
python -m venv .venv && source .venv/bin/activate
pip install .
```

For development (editable install with test/lint tools), use `make build`
(`pip install -e ".[dev]"`). Optional browser-login helpers for TraceParts and
GrabCAD need the `browser` extra: `pip install -e ".[browser]"`.

Once published on PyPI, `pip install stlhunt` will be the installation
command. A Homebrew formula template is available at
[docs/brew-formula.rb](docs/brew-formula.rb).

## Quick Start

```bash
# See commands and source availability
stlhunt --help
stlhunt sources list

# Search all marketplace/gallery sources (network required)
stlhunt search "wall mount TV bracket" --limit 5

# Search specific sources
stlhunt search "raspberry pi case" --source printables --limit 20 --format json
stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json

# Visual search page (auto-generated) and opt-out / override
stlhunt search "NEMA17" --limit 5
stlhunt search "NEMA17" --limit 5 --collage ~/Downloads/stlhunt/nema17.png
stlhunt search "NEMA17" --limit 5 --no-collage

# Bulk catalog (local listing; fetch requires network)
stlhunt bulk list --category mechanical
stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/ --dry-run

# Full details and download (MMF requires an API key; see Configuration)
stlhunt get mmf:12345
stlhunt get "https://www.thingiverse.com/thing:12345"
stlhunt download mmf:12345 --dest ~/Downloads/prints/

# Render an STL and build a gallery
stlhunt render ~/Downloads/prints/mmf_12345/part.stl --angles 3 --size 1024
stlhunt gallery ~/Downloads/prints/ --cols 4 --output ~/prints/gallery.html

# AI fit assessment (requires ANTHROPIC_API_KEY)
stlhunt assess ~/Downloads/prints/mmf_12345/ \
  --prompt "I need a wall mount for a 65-inch TV, studs 16 inches apart"
```

## Configuration

Credentials resolve in this order (highest priority first):

1. Environment variables (`STLHUNT_*`)
2. Optional `gopass` entries under `env/STLHUNT_*`
3. `~/.config/stlhunt/config.json` (mode `0600`, directory `0700`)

```bash
# Persist credentials / settings
stlhunt config set mmf_api_key YOUR_MMF_KEY
stlhunt config set thingiverse_token YOUR_THINGIVERSE_TOKEN
stlhunt config set cults3d_api_key YOUR_CULTS_KEY
stlhunt config set cults3d_username YOUR_CULTS_USERNAME
stlhunt config set cgtrader_api_token YOUR_CGTRADER_TOKEN
stlhunt config set smithsonian_api_key YOUR_SMITHSONIAN_KEY   # optional; DEMO_KEY fallback

# Or export environment variables
export STLHUNT_MMF_API_KEY=...
export STLHUNT_THINGIVERSE_TOKEN=...
export STLHUNT_CULTS3D_API_KEY=...
export STLHUNT_CULTS3D_USERNAME=...
export STLHUNT_CGTRADER_API_TOKEN=...

# Optional gopass backend
gopass insert env/STLHUNT_MMF_API_KEY

# Inspect configuration (sensitive fields masked)
stlhunt config list
stlhunt config get mmf_api_key
```

`stlhunt config set` accepts any key defined in
[docs/config.md](docs/config.md) and
[skill/reference/commands.md](skill/reference/commands.md#config), including
`traceparts_format`, session cookies, proxy settings, and preference fields.
Note that preference fields such as `default_format`, `default_limit`,
`download_dir`, `render_size`, and `render_angles` are stored in the config
file but are not currently used by the CLI; pass the command flags directly.
See [docs/config.md](docs/config.md) for the full JSONC schema, environment
variable overrides, file modes, and defaults.

## Authentication & Sessions

```bash
# Optional platform auth
stlhunt auth status                                  # show all auth slots (masked)
stlhunt auth set printables <access-token>           # bearer token for Printables GraphQL
stlhunt auth import-state printables session.json    # import Playwright/camoufox storage_state
stlhunt auth import-state makerworld session.json    # MakerWorld cookies from storage_state
stlhunt auth import-cookies grabcad cookies.txt

# Thingiverse (strictly headless website login; saves v2 session JWT + cookies)
# Requires optional browser extra: pip install -e ".[browser]"
export STLHUNT_THINGIVERSE_EMAIL=you@example.com
export STLHUNT_THINGIVERSE_PASSWORD=...
python tools/thingiverse_login.py
# Or read credentials from 1Password:
python tools/thingiverse_login.py --op-item Thingiverse --vault <vault>
# Validates against the v2 API, writes ~/.config/stlhunt/thingiverse_state.json
# atomically (0600), imports Thingiverse cookies into the unified store, and
# saves the JWT as thingiverse_token. Manual import of an existing state:
stlhunt auth import-state thingiverse ~/.config/stlhunt/thingiverse_state.json
# Legacy Thingiverse OAuth/API tokens still work via:
stlhunt config set thingiverse_token <LEGACY_OAUTH_TOKEN>

# MyMiniFactory (strictly headless website login; enables website API fallback)
export STLHUNT_MMF_EMAIL=you@example.com
export STLHUNT_MMF_PASSWORD=...
python tools/myminifactory_login.py
# Or read credentials from 1Password:
python tools/myminifactory_login.py --op-item myminifactory --vault <vault>
# Validates the session, writes ~/.config/stlhunt/myminifactory_state.json
# atomically (0600), imports website session cookies into the unified store, and
# saves mmf_session_cookie. Manual import:
stlhunt auth import-state mmf ~/.config/stlhunt/myminifactory_state.json
# Legacy official API key mode still works: stlhunt config set mmf_api_key YOUR_KEY

# TraceParts (strictly headless login + MTCaptcha/AWS-WAF gate; proprietary on-demand CAD)
# Requires optional browser extra: pip install -e ".[browser]"
export STLHUNT_TRACEPARTS_EMAIL=you@example.com
export STLHUNT_TRACEPARTS_PASSWORD=...
python tools/traceparts_login.py
# Waits for MTCaptcha/WAF checkpoints + network idle, validates apollo_auth +
# aws-waf-token, writes state atomically (0600), and auto-imports into the
# unified cookie store (~/.config/stlhunt/cookies.json) + traceparts_session_cookie.
# Credentials can come from env vars, --email/--password, or --op-item <uuid> --vault <vault>.
# Use --no-import to only save the state file, or --out PATH to change its location.
stlhunt config set traceparts_format stl            # or step, iges, 3mf, ...
# Manual import of an already-captured storage_state:
stlhunt auth import-state traceparts /tmp/traceparts_state.json
# `stlhunt auth set traceparts "<cookie header>"` also replaces traceparts cookies
# in the unified store; rotated cookies are persisted automatically.
# If a checkpoint cannot clear headlessly, the helper exits non-zero without
# overwriting the existing state file; wait and retry from a clean session/IP.

# GrabCAD (search is anonymous; full details/comments + downloads need a session)
export STLHUNT_GRABCAD_EMAIL=you@example.com
export STLHUNT_GRABCAD_PASSWORD=...
python tools/grabcad_login.py --headless --out ~/.config/stlhunt/grabcad_state.json
stlhunt auth import-state grabcad ~/.config/stlhunt/grabcad_state.json

# Webshare proxy routing
stlhunt config set webshare_api_key <key>            # auto-resolves a proxy (ISP plan preferred)
stlhunt config set webshare_proxy_address 203.0.113.10   # optional: pin one IP
stlhunt config set use_proxy_for printables,makerworld   # per-source routing (or all)
stlhunt config set default_format json --dry-run     # preview without writing config.json
stlhunt sources proxy-test --source printables       # verify egress IP for a source
```

The login helpers accept `--email` / `--password`, the environment variables
shown above, or `--op-item <uuid> --vault <vault>` to read credentials from the
1Password CLI. `tools/thingiverse_login.py`, `tools/myminifactory_login.py`, and
`tools/traceparts_login.py` are strictly headless, validate their sessions, and
auto-import into the cookie store. `tools/grabcad_login.py` accepts `--headless`
for automation. All CLI HTTP
clients share the persistent cookie jar at `~/.config/stlhunt/cookies.json`
(mode `0600`), which is updated from server `Set-Cookie` responses and seeded
from imported session state. Never commit cookies or session files.

## Supported Sources

`--source all` queries the 22 marketplace/gallery/dataset adapters below.
The 7 open repository adapters are excluded from `all` because they fetch
repository trees; query them by name or with `--source open`.

| Source | Auth | Downloads | Natural page size | Notes |
|---|---|---|---|---|
| Printables (`printables`) | Optional token/cookie | Yes | 36 | Unofficial GraphQL; optional auth raises limits |
| Thingiverse (`thingiverse`) | Website login helper JWT (or legacy OAuth/API token) | Yes | 20 | `tools/thingiverse_login.py` headless refresh; v2 website API or legacy REST |
| MyMiniFactory (`mmf`) | Website login helper session or API key | Yes | 100 | Headless helper `tools/myminifactory_login.py`; website API fallback or official REST v2 |
| Cults3D (`cults3d`) | Username + API key | No | 48 | GraphQL metadata; exposes `price`/`currency`/`is_free`/`open_priced` (`--free`); downloads DRM-restricted |
| Thangs (`thangs`) | None | No (account/JWT) | 50 | Public search API |
| Pinshape (`pinshape`) | None | Yes (when public) | 12 | Items search API + item HTML |
| Fab (`fab`) | None | No (entitlement) | 24 | Public listing JSON API (Epic Games; replaces Sketchfab) |
| MakerWorld (`makerworld`) | None (optional cookie) | No (Bambu account) | 20 | Optional session unlocks keyword search; no file URLs via API |
| MakerOnline (`makeronline`) | None | No (account) | 20 | Public search/detail JSON API |
| CGTrader (`cgtrader`) | API token | Yes | 120 | Official REST API v1 |
| GrabCAD (`grabcad`) | Optional cookie | Yes (with session) | 100 | Search anonymous; session needed for details/archive ZIP/files; helper `tools/grabcad_login.py --headless` |
| NASA 3D (`nasa3d`) | None | Yes | 100 | GitHub-hosted NASA 3D Resources |
| NIH 3D (`nih3d`) | None | Yes | 50 | Public API; no native search endpoint (scans IDs) |
| Smithsonian (`smithsonian`) | Optional API key | When listed | 24 | Open Access 3D API; uses `DEMO_KEY` when unset |
| TraceParts (`traceparts`) | Browser session cookies | Yes (per-model ZIP) | 40 | MTCaptcha/WAF gate; strictly headless helper `tools/traceparts_login.py` validates + auto-imports into cookie store; proprietary on-demand terms |
| Creality Cloud (`crealitycloud`) | None | No (account; encrypted) | 20 | Public `cxy` search/detail API |
| YouMagine (`youmagine`) | None | No (external links) | 20 | Public HTML search/detail |
| Threeding (`threeding`) | None | No (sign-in) | 24 | Public HTML search/detail |
| TurboSquid (`turbosquid`) | None | No (account token) | 50 | Public HTML; DataDome 403 degrades to empty results |
| 3D Warehouse (`3dwarehouse`) | None | No (SketchUp account) | 64 | SketchUp 3D Warehouse search/detail |
| Tinkercad (`tinkercad`) | None | No (STL export account) | 60 | Public gallery search/detail |
| CNCKing (`cncking`) | None | No (purchase) | 9 | WooCommerce Store API |
| FreeCAD-library (`freecad`) | None | Yes | 100 | GitHub tree — ~8,700 `.FCStd/.STEP/.STL` parts |
| SparkFun 3D_Models (`sparkfun`) | None | Yes | 100 | GitHub tree — board/product models |
| Prusa i3 (`prusa`) | None | Yes | 100 | GitHub tree — Original Prusa i3 MK3S |
| MuJoCo Menagerie (`mujoco`) | None | Yes | 100 | GitHub tree — robot MJCF + STL/OBJ meshes |
| VoronDesign (`voron`) | None | Yes | 100 | GitHub tree across 5 Voron repos |
| KiCad (`kicad`) | None | Yes | 100 | GitLab tree — official kicad-packages3D STEP/WRL |
| Gazebo Fuel (`gazebo`) | None | Metadata (files when exposed) | 20 | Fuel REST API; per-model licenses |

Explicit `--limit N` overrides the natural page size, capped by each server's
maximum where applicable. See [docs/sources.md](docs/sources.md) for source
API details and [docs/architecture.md](docs/architecture.md) for the adapter
registry and HTTP stack.

### Bulk catalog

`stlhunt bulk` covers 84 curated open-license sources: 19 mechanical, 8 ECAD,
21 robotics, and 36 research datasets. Highlights include CAD/research datasets
(`cadgenbench`, `cad-recode`, `cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`,
`mfcad-plus-plus`, `deepcad`, `text2cad`, `omni-cad`, `abc-dataset`,
`fusion360-gallery`, `benchcad`, `cadengbench`, `cadquarry`), Physical AI /
SimReady assets (`simready-assets`, `usdcraft-10k`, `robocasa`, `ycb`), and
mechanical/ECAD libraries (`bolts`, `adafruit-cad-parts`). Check each
entry's license and notes before fetching: several
are non-commercial or gated; `external`/manual entries plan no fetch; and
git-clone datasets (`cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`,
`cad-recode`, `omni-cad`) can be very large. Always use `--dry-run` first.

## Agent-Forward Output

Global output/logging flags work both before the subcommand (root callback) and on every data-returning subcommand:

| Flag | Short | Description |
|---|---|---|
| `--json` | `-j` | JSON output to stdout |
| `--plaintext` | `-p` | Tab-separated stdout output for piping |
| `--format` | `-f` (where not `--force`) | Output format: `json`, `table`, or `plaintext` |
| `--fields` | — | Comma-separated JSON field selection (dot notation supported) |
| `--jq` | — | `jq` expression filtering JSON output |
| `--no-color` | — | Disable colored output (also honors `NO_COLOR`) |
| `--verbose` | `-v` | Progress information on stderr |
| `--quiet` | `-q` | Suppress non-error stderr output |
| `--silent` | — | Synonym for `--quiet` |
| `--debug` | — | Debug logging on stderr |
| `--output` | `-o` | Write command output to a file instead of stdout (`render`/`gallery` use `-o` for their own output file when placed after the command) |

Preview mutating commands without touching disk using `--dry-run`: `download`,
`render`, `gallery`, `bulk fetch`, `config set`, `auth set`,
`auth import-state`, `auth import-cookies`, and `skill add`.

`stdout` carries data only; progress, warnings, debug logs, and errors go to `stderr`. In JSON mode errors are structured JSON:

```json
{"code": "INVALID_REF", "message": "Cannot parse ref: ...", "recoverable": false}
```

Exit codes: `0` success, `1` user error (bad ref/missing credentials/not found), `2` usage error (bad flag/value/arguments), `3` system/runtime error (network/filesystem/missing dependency).

## Commands

Run `stlhunt <command> --help` for inline help. Full details are in
[skill/reference/commands.md](skill/reference/commands.md) and
[docs/cli-reference.md](docs/cli-reference.md).

### search

```bash
stlhunt search <query> \
  [--source all|open|thingiverse|printables|mmf|cults3d|thangs|pinshape|fab|makerworld|makeronline|cgtrader|nih3d|grabcad|nasa3d|smithsonian|freecad|sparkfun|prusa|mujoco|voron|kicad|gazebo|traceparts|crealitycloud|youmagine|threeding|turbosquid|3dwarehouse|tinkercad|cncking] \
  [--limit N] [--format json|table|plaintext] [--json] [--plaintext] [--fields LIST] [--jq EXPR] [--free] \
  [--collage PATH | --no-collage] [--collage-cols N] [--collage-size N]

# Examples
stlhunt search "desk cable organizer"
stlhunt search "filament spool holder" --source mmf --limit 5 --format json
stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json
stlhunt search "thrust washer" --source traceparts --limit 5 --format json
stlhunt search "benchy" --source cults3d --free --format json
stlhunt search "NEMA17" --limit 5 --collage ~/Downloads/stlhunt/nema17.png
stlhunt search "NEMA17" --limit 5 --no-collage
```

- With no `--limit`, each source uses its natural page size from the table
  above (see `AGENTS.md` for the full list).
- Table output includes a numbered `#` column; JSON output is the same
  numbered result order. With `--format json`, collage paths are written to
  stderr so stdout remains valid JSON.
- Every non-empty search auto-generates a temp search page under
  `<tmp>/stlhunt-collages/<slug>_<timestamp>_<id>/` containing `collage.png`,
  `collage_manifest.json`, and thumbnails. The manifest maps each number to
  `source:id`, title, creator, URL, thumbnail URL, local thumbnail file, and
  fetch status/error. Missing thumbnails get placeholders. The collage uses
  tight red YOLO-style boxes with fused outside labels (`#N source:id — title`).
- `--collage PATH` writes the collage there (manifest:
  `<stem>_manifest.json`, thumbnails beside it); `--no-collage` skips collage
  and thumbnail downloads entirely. Defaults: 4 columns, 256 px thumbnails.
- Search results include optional pricing fields: `price` (numeric amount in
  `currency`, or `null` when unknown), `currency` (ISO code such as `EUR`),
  `is_free` (`true` for known zero price, `false` for paid, `null` when
  unknown), and `open_priced` (source flag for flexible/open pricing). Cults3D
  populates these from GraphQL `price`/`openPriced`; other sources currently
  leave them unknown.
- `--free` keeps only results known to be free (`is_free: true`), excluding
  paid and unknown-priced results; sources without price metadata yield no
  matches under `--free`. Without `--free`, search output is unchanged.
- All source/collage HTTP requests use the shared `curl_cffi`
  browser-impersonating client and persistent cookie jar at
  `~/.config/stlhunt/cookies.json`.
### bulk

```bash
stlhunt bulk list [--category mechanical|ecad|robotics|research] [--format json|table|plaintext] [--json]
stlhunt bulk info <name> [--format json|table|plaintext] [--json]
stlhunt bulk fetch <name|all> [--dest DIR] [--dry-run] [-f|--force] [--include GLOB ...] [--format json|table|plaintext] [--json]
```

Default `--dest` is `~/Downloads/stlhunt/bulk`. `--include` is repeatable.
Kinds are `github_zip`, `gitlab_zip`, `page_zip`, `git_clone`, and `external`
(manual download/registration; reports an actionable error). Per-source
failures during `fetch all` are isolated and reported.

### get

```bash
stlhunt get <source:id|url> [--format json|table|plaintext] [--json] [--fields LIST] [--jq EXPR]
```

Fetch full model details: file list, image URLs, tags, and metadata. Supports
`source:id` for all 29 sources and URL parsing for supported platform URLs.

### download

```bash
stlhunt download <source:id|url> [--dest DIR] [--no-images] [--no-stl] [--dry-run] [--format json|table|plaintext] [--json]
```

Creates `{dest}/{source}_{id}/` (default dest `.`), downloads model files
(unless `--no-stl`) and up to 5 preview images (unless `--no-images`).
TraceParts and GrabCAD use their dedicated authenticated download flows.

### render

```bash
stlhunt render <stl-file> [--output FILE] [--angles N] [--size 512] [--bg COLOR] [--dry-run] [--format json|table|plaintext] [--json]
```

`--angles 1` (default) writes `<name>.png` (isometric); `--angles 3` writes
`_00`..`_02` for isometric + XY + XZ; other `N` renders N evenly spaced orbital
views. Default background is `#2b2b2b`.

**Rendering requirements:** PyVista is a base dependency. On headless Linux
without a display, replace `vtk` with `vtk-osmesa`:

```bash
pip uninstall vtk && pip install vtk-osmesa
```

### gallery

```bash
stlhunt gallery [dir] [--output HTML] [--cols 4] [--wall/--no-wall] [--render-stl] [--thumb-size 256] [--dry-run] [--format json|table|plaintext] [--json]
```

Recursively collects `.jpg/.jpeg/.png/.webp/.gif` images, embeds them as base64
data URIs in a self-contained HTML file (default `gallery.html`), and writes a
mosaic wall PNG (`<stem>_wall.png`) unless `--no-wall`. `--render-stl` renders
STLs that lack a PNG sibling first.

### assess

```bash
stlhunt assess <dir|source:id|url> [--prompt TEXT] [--model MODEL] [--max-images 10] [--format json|table|plaintext] [--json]
```

Requires `ANTHROPIC_API_KEY` in the environment. Default model is
`claude-haiku-4-5-20251001`. For a model reference/URL, stlhunt downloads the
model to a temp directory and assesses its preview images. Output includes a
description, best match, fit score (1–10), and recommendation.

### config

```bash
stlhunt config set <key> <value> [--dry-run]  # persist a setting to config.json (or preview)
stlhunt config get <key>                      # read a setting (secrets masked)
stlhunt config list [--format json|table|plaintext] [--json]
```

### sources

```bash
stlhunt sources list [--format json|table|plaintext] [--json]     # status/auth/proxy per source
stlhunt sources info <name> [--format json|table|plaintext] [--json]  # availability for one source
stlhunt sources proxy-test [--source NAME] [--format json|table|plaintext] [--json]  # verify proxy egress IP
```

### auth

```bash
stlhunt auth status [--format json|table|plaintext] [--json]
stlhunt auth set <source> <value> [--dry-run]              # thingiverse|grabcad|cgtrader|mmf|cults3d|printables|makerworld|traceparts|webshare
stlhunt auth import-state <source> <state.json> [--dry-run] # printables|makerworld|traceparts|grabcad|thingiverse|mmf
stlhunt auth import-cookies <source> [cookie.txt] [--from-browser chrome|firefox|safari] [--dry-run]  # thingiverse|grabcad|cgtrader
```

### skill and other commands

```bash
stlhunt skill print                 # print SKILL.md to stdout
stlhunt skill add [--dest DIR] [--dry-run]  # install to ~/.claude/skills/stlhunt/ by default
stlhunt version                     # print version + copyright/license
stlhunt --version / -V              # same GNU-style version output, exits 0
stlhunt docs                        # print the embedded README to stdout
stlhunt completion bash|zsh|fish    # print a real shell completion script
stlhunt --show-completion           # Typer built-in completion for current shell
stlhunt --install-completion        # Typer built-in completion installer
```

## Agent / Scripting Patterns

```bash
# Full pipeline: search -> download -> assess
stlhunt search "cable manager" --limit 1 --format json | \
  jq -r '.[0] | .source + ":" + .id' | \
  xargs -I{} sh -c 'stlhunt download {} --dest /tmp/cm/ && stlhunt assess /tmp/cm/ --prompt "cable manager for 5 USB cables"'

# Batch render all STLs in a folder, then build a gallery
find ~/prints -name "*.stl" -exec stlhunt render {} --angles 1 \;
stlhunt gallery ~/prints/ --output ~/prints/index.html

# Extract download URLs for all STL files
stlhunt get mmf:12345 --format json | jq -r '.files[] | select(.format == "stl") | .url'

# Search + download previews for all results
stlhunt search "raspberry pi case" --source printables --limit 5 --format json | \
  jq -r '.[].source + ":" + .id' | \
  while read ref; do
    stlhunt download "$ref" --dest /tmp/results/ --no-stl
  done
stlhunt assess /tmp/results/ --prompt "Pi 4 case with fan slot and GPIO access" --format json
```

In scripts, add `--no-collage` if you do not need the temp thumbnail contact
sheet.

## Architecture

See [docs/architecture.md](docs/architecture.md) for the Mermaid system
diagram and module map (CLI → search/collage/download/render/gallery/assess →
source adapters → `HTTPClient`/`curl_cffi` + `CookieStore`; bulk catalog).

## Troubleshooting

- **A source is missing or `sources list` shows unavailable**: configure the
  required credential (`stlhunt config set ...` or `STLHUNT_*` env var) and
  check `stlhunt config list` / `stlhunt auth status`.
- **Search returns empty results for one source**: some sites use bot
  protection (MakerWorld, CGTrader, Printables, TurboSquid). Try optional
  session auth, a configured proxy (`sources proxy-test`), or expect graceful
  empty results (TurboSquid DataDome 403).
- **Open repositories don't appear in `search --source all`**: intentional;
  use `--source open` or `--source freecad` (etc.) — they fetch large trees.
- **TraceParts or GrabCAD fails with an auth/verification error**: re-run the
  login helper with the `browser` extra installed, then `stlhunt auth
  import-state <source> <state.json>`; cookies expire.
- **`assess` fails**: ensure `ANTHROPIC_API_KEY` is exported and the target
  has at least one `.jpg/.jpeg/.png/.webp` image.
- **`render` fails to import/initialize PyVista**: on headless Linux install
  `vtk-osmesa` instead of `vtk`.
- **A search created unwanted temp files**: pass `--no-collage`; otherwise
  paths are printed on stdout (or stderr in JSON/plaintext modes).

## Development

```bash
make build          # pip install -e ".[dev]"
make test           # no-key/no-network smoke tests (alias: make test-smoke)
make test-unit      # unit tests with >=90% coverage
make test-integration  # subprocess integration tests (live public checks)
make test-all       # unit + integration
make lint           # ruff check + format check
make check          # lint + smoke + coverage unit tests
make docs-gen       # regenerate docs/cli-reference.md
make clean          # remove build artifacts and caches
```

Tests use `pytest-httpx` mocks and require no live API keys. Coverage target
is 90% (`pytest-cov` configured in `pyproject.toml`).

## Claude Code Skill

stlhunt ships a Claude Code skill under [skill/](skill/SKILL.md):

```bash
stlhunt skill add       # install to ~/.claude/skills/stlhunt/
stlhunt skill print     # view the skill content
```

The skill covers the command interface, source notes, agent patterns, and
configuration requirements.

## Contributing

Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## Security

Please report vulnerabilities privately as described in
[SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
