---
name: stlhunt
description: Search, download, and visualize 3D printing files from 29 sources — marketplace/gallery platforms (Thingiverse, Printables, MyMiniFactory, Cults3D, Thangs, Pinshape, Fab, MakerWorld, MakerOnline, CGTrader, GrabCAD, NASA 3D, NIH 3D, Smithsonian, TraceParts, Creality Cloud, YouMagine, Threeding, TurboSquid, 3D Warehouse, Tinkercad, CNCKing) and 7 open CAD repositories (FreeCAD-library, SparkFun, Prusa, MuJoCo, Voron, KiCad, Gazebo) — and bulk-fetch 84 open-license CAD, robotics/simulation, and research datasets. Use when finding 3D models to print, searching/downloading TraceParts or GrabCAD models, bulk-fetching open CAD libraries, downloading STL/CAD files, rendering isometric views, building image galleries, or assessing model fit with AI vision.
allowed-tools: Bash(stlhunt:*)
scope: both
---

# stlhunt

CLI for 3D printing file discovery, download, rendering, and AI-assisted
assessment across 29 search sources plus an 84-source bulk CAD/robotics catalog.

## Installation

Requires Python 3.11+. Not yet published on PyPI; install from source:

```bash
git clone https://github.com/roboalchemist/stlhunt.git
cd stlhunt
pip install .                 # or: make build (editable dev install)
pip install -e ".[browser]"   # optional: headless login helpers (Camoufox)
```

A Homebrew formula template lives in `docs/brew-formula.rb`.

**Configuration reference:** [reference/config.md](reference/config.md) (full JSONC schema, env overrides, file modes, defaults) or `stlhunt docs` for the README.

## Quick Start

```bash
# Search across all configured marketplace/gallery sources
stlhunt search "wall mount phone holder" --limit 5

# Search a specific source (or open repositories with --source open)
stlhunt search "raspberry pi case" --source mmf --format json
stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json

# Only results known to be free (price 0); paid/unknown excluded
stlhunt search "benchy" --source cults3d --free --format json

# JSON/plaintext/field filtering (global flags also work before subcommand)
stlhunt search "wall mount" --limit 5 --json --fields id,title,url
stlhunt search "bearing" --source freecad --json --jq '.[].title'

# Every non-empty search auto-generates a temp search-page folder with
# parallel-downloaded thumbnails + collage.png + collage_manifest.json
# (paths printed; in JSON/plaintext modes paths go to stderr)
stlhunt search "NEMA17" --limit 5
stlhunt search "NEMA17" --limit 5 --collage /tmp/nema17.png
stlhunt search "NEMA17" --limit 5 --no-collage

# Omit --limit to use each source's natural website page size
# (Printables 36, MakerWorld 20, GrabCAD 100, Thangs 50, ... see table below).

# Get full details for a model (source:id or supported platform URL)
stlhunt get mmf:12345
stlhunt get "https://www.thingiverse.com/thing:12345"

# Download model files + preview images into {source}_{id}/
stlhunt download mmf:12345 --dest ~/Downloads/prints/

# Render STL to isometric PNG
stlhunt render ~/Downloads/prints/model.stl --angles 3

# Build a self-contained HTML gallery + mosaic wall from a download folder
stlhunt gallery ~/Downloads/prints/ --cols 4

# AI fit assessment (requires ANTHROPIC_API_KEY)
stlhunt assess ~/Downloads/prints/ --prompt "I need a wall mount for a 65-inch TV, studs 16 inches apart"

# Bulk fetch open-license CAD libraries / research datasets
stlhunt bulk list
stlhunt bulk info freecad-library
stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/ --dry-run
stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/

# Search open CAD repositories
stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json

# TraceParts (strictly headless session refresh; validates + imports into cookie store)
python tools/traceparts_login.py
stlhunt search "thrust washer" --source traceparts --limit 5 --format json
stlhunt get traceparts:<id>
stlhunt download traceparts:<id> --dest ~/prints/
stlhunt config set traceparts_format step   # stl (default), step, iges, 3mf, ...
# Manual import of an existing storage_state:
stlhunt auth import-state traceparts <state.json>

# Headless website login helpers (auto-import validated session/token)
python tools/thingiverse_login.py --op-item Thingiverse --vault <vault>
python tools/myminifactory_login.py --op-item myminifactory --vault <vault>
python tools/traceparts_login.py --op-item TraceParts --vault <vault>

# Check configured sources and auth slots
stlhunt sources list
stlhunt auth status
```

## Configuration

```bash
# Set API keys (stored in ~/.config/stlhunt/config.json, mode 0600)
stlhunt config set mmf_api_key YOUR_MMF_KEY
stlhunt config set cults3d_api_key YOUR_CULTS_KEY
stlhunt config set cults3d_username YOUR_CULTS_USERNAME
stlhunt config set thingiverse_token YOUR_TV_TOKEN
stlhunt config set cgtrader_api_token YOUR_CGTRADER_TOKEN
stlhunt config set smithsonian_api_key YOUR_SMITHSONIAN_KEY  # optional

# Or use environment variables (highest precedence), e.g.
# export STLHUNT_MMF_API_KEY=...
# Optional gopass backend: gopass insert env/STLHUNT_MMF_API_KEY
# Session cookies are shared in ~/.config/stlhunt/cookies.json.

# Optional auth for Printables / MakerWorld / GrabCAD / TraceParts / Thingiverse / MyMiniFactory
stlhunt auth set printables <access-token>
stlhunt auth import-state printables session.json
stlhunt auth import-state makerworld session.json
stlhunt auth import-state grabcad ~/.config/stlhunt/grabcad_state.json
stlhunt auth import-state traceparts ~/.config/stlhunt/traceparts_state.json
stlhunt auth import-state thingiverse ~/.config/stlhunt/thingiverse_state.json
stlhunt auth import-state mmf ~/.config/stlhunt/myminifactory_state.json
stlhunt config set traceparts_format step   # stl (default), step, iges, 3mf, ...

# Proxy routing
stlhunt config set webshare_api_key YOUR_KEY
stlhunt config set use_proxy_for printables,makerworld
stlhunt config set default_format json --dry-run   # preview without writing
stlhunt sources proxy-test --source printables
```

Thingiverse, MyMiniFactory, TraceParts, and GrabCAD login helpers
(`tools/thingiverse_login.py`, `tools/myminifactory_login.py`,
`tools/traceparts_login.py`, `tools/grabcad_login.py`) need the optional
`browser` extra and credentials via `--email`/`--password`,
`STLHUNT_<SOURCE>_EMAIL` / `STLHUNT_<SOURCE>_PASSWORD`, or `--op-item` /
`--vault`. The Thingiverse, MyMiniFactory, and TraceParts helpers are strictly
headless and auto-import validated cookies/tokens; the GrabCAD helper accepts
`--headless` for automation.

## Source Availability

All sources support `stlhunt search --source <name>`; open repository sources
are excluded from `--source all` (use `--source open` or a name).

| Source | Auth | Downloads | Page | Notes |
|---|---|---|---:|---|
| Printables (`printables`) | Optional token/cookie | Yes | 36 | Always available; unofficial GraphQL |
| Thingiverse (`thingiverse`) | Website login helper JWT or legacy OAuth/API token | Yes | 20 | Headless helper `tools/thingiverse_login.py`; v2 API or legacy REST |
| MyMiniFactory (`mmf`) | Website login helper session or API key | Yes | 100 | `tools/myminifactory_login.py`; website fallback or REST v2 |
| Cults3D (`cults3d`) | Username + API key | No | 48 | Metadata only; DRM-restricted |
| Thangs (`thangs`) | None | No (account/JWT) | 50 | Public search API |
| Pinshape (`pinshape`) | None | Yes (when public) | 12 | Items search API + item HTML |
| Fab (`fab`) | None | No (entitlement) | 24 | Epic Games marketplace; public listing API |
| MakerWorld (`makerworld`) | None (optional cookie) | No (Bambu account) | 20 | Optional session unlocks keyword search; no file URLs via API |
| MakerOnline (`makeronline`) | None | No (account) | 20 | Public search/detail API |
| CGTrader (`cgtrader`) | API token | Yes | 120 | Official REST API v1 |
| GrabCAD (`grabcad`) | Optional cookie | Yes (with session) | 100 | Anonymous search; session for full details/archive ZIP/files |
| NASA 3D (`nasa3d`) | None | Yes | 100 | GitHub-hosted NASA 3D Resources |
| NIH 3D (`nih3d`) | None | Yes | 50 | Public API; scans IDs (no native search) |
| Smithsonian (`smithsonian`) | Optional API key | When listed | 24 | Open Access API; `DEMO_KEY` fallback |
| TraceParts (`traceparts`) | Browser session cookies | Yes (per-model ZIP) | 40 | MTCaptcha/WAF gate; proprietary on-demand only |
| Creality Cloud (`crealitycloud`) | None | No (account; encrypted) | 20 | Public `cxy` search/detail API |
| YouMagine (`youmagine`) | None | No (external links) | 20 | Public HTML search/detail |
| Threeding (`threeding`) | None | No (sign-in) | 24 | Public HTML search/detail |
| TurboSquid (`turbosquid`) | None | No (account token) | 50 | Public HTML; DataDome 403 degrades to empty |
| 3D Warehouse (`3dwarehouse`) | None | No (SketchUp account) | 64 | Public search/detail |
| Tinkercad (`tinkercad`) | None | No (STL export account) | 60 | Public gallery search/detail |
| CNCKing (`cncking`) | None | No (purchase) | 9 | WooCommerce Store API |
| FreeCAD-library (`freecad`) | None | Yes | 100 | GitHub tree API — `.FCStd/.STEP/.STL` parts |
| SparkFun (`sparkfun`) | None | Yes | 100 | GitHub tree API — board/product models |
| Prusa (`prusa`) | None | Yes | 100 | GitHub tree API — Original Prusa i3 MK3S |
| MuJoCo Menagerie (`mujoco`) | None | Yes | 100 | GitHub tree API — robot MJCF + meshes |
| VoronDesign (`voron`) | None | Yes | 100 | GitHub tree API — 5 Voron repos |
| KiCad (`kicad`) | None | Yes | 100 | GitLab tree API — kicad-packages3D STEP/WRL |
| Gazebo Fuel (`gazebo`) | None | Metadata (files when exposed) | 20 | Fuel REST API |

Bulk catalog: `stlhunt bulk list` covers 84 open-license sources (19 mechanical,
8 ecad, 21 robotics, 36 research), including CAD/robotics/simulation datasets
(`cadgenbench`, `cad-recode`, `cad-1000-hours`, `zero-to-cad`,
`zero-to-cad-100k`, `mfcad-plus-plus`, `deepcad`, `text2cad`, `omni-cad`,
`abc-dataset`, `fusion360-gallery`, `benchcad`, `cadquarry`, `simready-assets`,
`usdcraft-10k`, `robocasa`, `ycb`, `bolts`, `adafruit-cad-parts`). Several are
non-commercial or gated; `external`/manual entries plan no fetch; some git
clones are very large (`cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`,
`cad-recode`, `omni-cad`). Check licenses and use `--dry-run` first.

## Agent Patterns

```bash
# Find + download + assess workflow
stlhunt search "cable organizer desk" --format json | \
  jq -r '.[0] | .source + ":" + .id' | \
  xargs -I{} stlhunt download {} --dest /tmp/cable_find/
stlhunt assess /tmp/cable_find/ --prompt "I need a cable organizer for 5 USB cables on a standing desk"

# Batch render all STLs then gallery
for stl in ~/prints/*.stl; do stlhunt render "$stl" --angles 1; done
stlhunt gallery ~/prints/ --output ~/prints/gallery.html

# Search + get details as JSON for scripting
stlhunt search "planter box" --source printables --limit 3 --format json | \
  jq '.[] | {id, title, url, likes}'
```

Global flags work before or after data-returning subcommands:
`--json/-j`, `--plaintext/-p`, `--fields id,title`, `--jq EXPR`,
`--no-color` (also honors `NO_COLOR`), `--verbose/-v`, `--quiet/-q`,
`--silent`, `--debug`, and `--output/-o FILE`.

`stdout` is data only (JSON/table/plaintext); progress, warnings, debug logs,
and errors go to `stderr`. In JSON mode errors are structured JSON on stderr.
Exit codes: `0` success, `1` user error, `2` usage error, `3` system/runtime
error. `stlhunt docs` prints the README; `stlhunt completion bash|zsh|fish`
prints a real completion script.

Mutating commands support `--dry-run` to validate and preview without writing:
`stlhunt config set KEY VALUE --dry-run`, `stlhunt auth set|import-state|import-cookies ... --dry-run`,
`stlhunt skill add --dry-run` (in addition to `download`, `render`, `gallery`, and `bulk fetch`).

See [reference/commands.md](reference/commands.md) for full command reference and
[reference/config.md](reference/config.md) for configuration schema.
