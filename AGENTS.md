# AGENTS.md — stlhunt
## What it is
A Python CLI (Typer) for searching, downloading, and visualizing 3D-printing
model files from 29 search sources: 22 public marketplace/gallery/dataset
platforms (Thingiverse, Printables, MyMiniFactory, Cults3D, Thangs, Pinshape,
Fab, MakerWorld, MakerOnline, CGTrader, GrabCAD, NASA 3D, NIH 3D, Smithsonian,
TraceParts, Creality Cloud, YouMagine, Threeding, TurboSquid, 3D Warehouse,
Tinkercad, CNCKing) and 7 open CAD repositories (FreeCAD-library, SparkFun,
Prusa, MuJoCo Menagerie, VoronDesign, KiCad, Gazebo Fuel), plus bulk-fetching
84 open-license CAD, ECAD, robotics/simulation, and research datasets. See
[docs/architecture.md](docs/architecture.md) for the system diagram and module
map.

## What it is for
Finding printable models across several sources with one query, downloading STL
files and preview images into organized directories, rendering models to PNG,
building image galleries, and using Claude Vision to score how well a model fits
a stated need.
## What it does
- `search <query>` queries sources in parallel, with `--source` (`all`, `open`,
  or any source name), `--limit`, and JSON/table output. Open library sources
  are excluded from `all` because they fetch large trees; use `open` or a name.
  By default every non-empty search auto-generates a temp search-page folder
  (`<tmp>/stlhunt-collages/<slug>_.../`) with parallel-downloaded thumbnails,
  `collage.png` (tight red YOLO boxes + fused outside `#N source:id — title`
  labels), and `collage_manifest.json` mapping numbers to
  `source:id`/title/creator/URL/thumbnail/local file; the CLI prints both paths.
  Missing thumbnails get placeholders. `--no-collage` opts out; `--collage PATH`
  overrides the collage location. Useful for LLM visual triage.
- `bulk list|info|fetch <name|all>` lists and bulk-fetches the curated
  open-license CAD catalog (`src/stlhunt/bulk.py`: mechanical, ecad, robotics,
  research; 84 sources: 19 mechanical, 8 ecad, 21 robotics, 36 research) into
  `--dest` with `--dry-run`, `--force`, `--include`.
- `get <source:id|url>` fetches full model details, including files, image URLs,
  and tags.
- `download <ref>` saves STLs and preview images under `{source}_{id}/`, with
  `--no-images` / `--no-stl` filters. TraceParts uses its logged-in web CAD
  request flow (request-cad-file → download-cad-file → signed ZIP extract) and
  `traceparts_format` (default `stl`).
- `render <stl>` produces isometric PNGs via PyVista; supports multiple angles,
  size, background color, and `--dry-run`.
- `gallery <dir>` generates a self-contained HTML index and mosaic wall.
- `assess <dir|source:id|url>` asks Claude Vision (Haiku) to score model fit
  against a text description (model refs are downloaded to a temp dir first).
- `config get|set|list`, `auth status|set|import-state|import-cookies`,
  `sources list|info|proxy-test`, `skill print|add`, `version`, `docs`.
  `completion bash|zsh|fish` prints a real Click completion script; Typer's
  built-in `--show-completion` / `--install-completion` remain available.
- `--dry-run` is supported on all mutating commands: `download`, `render`,
  `gallery`, `bulk fetch`, `config set`, `auth set`, `auth import-state`,
  `auth import-cookies`, and `skill add`. It validates inputs and previews
  without writing config, cookies, skill files, renders, or downloads.
## Layout
```
src/stlhunt/
  main.py            Root Typer app; commands, search/collage orchestration, URL parsing
  models.py          Pydantic models for results/details + SourceName/FileFormat enums
  config.py          Config file, env and gopass credential resolution
  http_client.py     Shared curl_cffi browser-impersonating HTTP client + retries
  session_store.py   Unified persistent cookie jar (~/.config/stlhunt/cookies.json)
  assessor.py        Claude Vision fit assessment
  renderer.py        PyVista STL rendering
  gallery_gen.py     HTML gallery, mosaic wall, labeled collage generation
  bulk.py            84-source bulk CAD/ECAD/robotics/research catalog + zip/git fetchers
  cli/bulk.py        `stlhunt bulk list|info|fetch` CLI commands
  cli/{search,download,render,gallery,assess}.py  Legacy stub modules (unused by main.py)
  sources/           One adapter per platform (base.py, openrepo.py + 29 adapters)
tests/               Unit and integration pytest suites
skill/               Claude Code skill content (SKILL.md + reference/commands.md)
docs/                architecture.md, sources.md, brew-formula.rb
tools/               Optional browser-login helpers (traceparts_login.py, grabcad_login.py)
Makefile             Install, test, lint, clean, release targets
llms.txt             Concise agent-oriented command reference
```
## Build / test / run
```bash
pip install .                       # install from source (not yet on PyPI)
make build                          # editable dev install: pip install -e ".[dev]"
make test                           # smoke tests (no key/network; alias test-smoke)
make test-unit                      # unit tests with coverage (>=90%)
make test-integration               # subprocess integration tests (live public checks)
make check                          # lint + smoke + coverage unit tests
make lint                           # ruff check + format check

stlhunt search "wall mount" --limit 5 --format json
stlhunt get mmf:12345
stlhunt download mmf:12345 --dest ~/prints/
stlhunt render ~/prints/mmf_12345/part.stl --angles 3 --size 1024
stlhunt gallery ~/prints/ --cols 4 --output ~/prints/gallery.html
stlhunt assess ~/prints/mmf_12345/ --prompt "mount for a 65-inch TV"

stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json
stlhunt bulk list --category mechanical
stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/ --dry-run
```

Python 3.11+. API keys resolve from environment variables, then gopass, then
`~/.config/stlhunt/config.json` (mode 0600). Rendering on headless Linux needs
`vtk-osmesa`; the assessment command uses the Anthropic API.
## Search defaults and browser-session policy

We want `stlhunt` to behave like a natural logged-in browser user and to use
each source's natural page size by default:

- **Natural page size**: every source adapter declares `default_page_size` in
  `src/stlhunt/sources/base.py`/its class (the website's maximum per-page
  dropdown option, or the site's natural fixed server page size).  When
  `--limit` is omitted, the CLI passes `None` and each source requests its
  natural page size; explicit `--limit N` still overrides the result cap.
  Do not fall back to an arbitrary global default of 10 when adding a source —
  pick the source's real website page size and add it to the table below.
- **Bot-defeat HTTP**: production requests go through `HTTPClient` using
  `curl_cffi` browser impersonation (`chrome124`) with a consistent Chrome
  header set (`STLHUNT_HTTP_BACKEND=httpx` is for unit-test mocks only).
  Direct `httpx.AsyncClient`/`urllib` calls for source queries, downloads or
  collage images are not allowed; use `HTTPClient`/`make_http_client`.
- **Unified session/cookies**: all HTTP clients share the persistent cookie jar
  at `~/.config/stlhunt/cookies.json` (mode 0600; next to `config.json` and
  `*-session.json` state files).  It is seeded from legacy config cookie
  fields and existing state files, updated from server `Set-Cookie` responses,
  and shared across sources/requests.  `stlhunt auth import-state` and
  `auth import-cookies` also write into this store.  Never commit cookies or
  session state.
- **No headed browsers**: never launch headed Chrome/Firefox/Camoufox/Playwright
  windows (they disrupt the user's desktop). Use HTTP/curl_cffi or strictly
  headless automation only.

| Source | `default_page_size` | Mode |
|---|---:|---|
| printables | 36 | website infinite-scroll batch (API accepts up to 100 for explicit limits) |
| makerworld | 20 | website search batch; API max 100 |
| grabcad | 100 | website per-page dropdown max (24/48/100); adapter sends `per_page` and paginates |
| thingiverse | 20 | website page (`per_page`; API v2 max 50) |
| mmf | 100 | website natural fixed page (`per_page`; v2 default 30) |
| cults3d | 48 | website fixed page (GraphQL `limit`; API default 20) |
| thangs | 50 | fixed website `pageSize` |
| pinshape | 12 | public items-search API / infinite-scroll batch (API accepts up to 1000 for explicit limits) |
| fab | 24 | listings search page (`/i/listings/search`; cursor pagination for larger explicit limits) |
| crealitycloud | 20 | `smart_search` infinite-scroll batch (`pageSize`; API max 1000 for explicit limits) |
| youmagine | 20 | fixed HTML search page (`/designs?query=&page=`; pages for larger explicit limits) |
| makeronline | 20 | search API default (`page_size`; API max 50) |
| threeding | 24 | fixed website search page; 24/model wall |
| turbosquid | 50 | website search page (`per_page`; API/page max 200) |
| 3dwarehouse | 64 | SketchUp 3D Warehouse search batch (max 1000 for explicit limits) |
| tinkercad | 60 | public gallery search API batch (max 60) |
| cncking | 9 | WooCommerce Store API natural page (`per_page`; max 100) |
| cgtrader | 120 | website max per-page dropdown (40/80/120) |
| smithsonian | 24 | website fixed page (`rows`; API max 1000 for explicit limits) |
| nih3d | 50 | website fixed page (offsets `start` / `size=50`; adapter scans IDs) |
| nasa3d | 100 | GitHub tree has no pagination; default result window |
| traceparts | 40 | fixed server-rendered search page (40) |
| gazebo | 20 | `per_page` server default (max 100) |
| kicad | 100 | GitLab tree API `per_page=100` |
| freecad, sparkfun, prusa, mujoco, voron | 100 | GitHub trees have no page-size param; default result window |

## Notes for agents
- Each platform is an adapter under `src/stlhunt/sources/`; add new sources by
  following `base.py` and registering the adapter where search aggregates them.
- Fab (`fab`) is the canonical Epic Games marketplace source
  (`SourceName.FAB` / `FabSource`); the older source was removed.
- New source adapters: `threeding`, `turbosquid`, `3dwarehouse` (module
  `warehouse3d.py`, `SourceName.WAREHOUSE3D`), `tinkercad`, and `cncking`.
  TurboSquid is behind DataDome and may return HTTP 403; the adapter degrades
  gracefully to empty results rather than failing the search.
- Dead or unavailable historical sites with no adapter: 3DVIA (retired),
  3Dizingof (defunct), Shapeking (defunct), and Shapeways Marketplace (closed
  2024; now points to Thangs, already covered). Do not add adapters for these.
- Keep network failures per-source and per-file; a single unavailable platform
  should not abort a multi-source search or download.
- Bulk catalog includes CAD-basis research datasets: `cadgenbench`, `cad-recode`,
  `cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`, `mfcad-plus-plus`,
  `deepcad`, `text2cad`, `omni-cad`, plus updated `abc-dataset` and
  `fusion360-gallery`. Several are non-commercial or manual/gated (`external`:
  `abc-dataset`, `fusion360-gallery`, `deepcad`, `mfcad-plus-plus`, `text2cad`)
  and some git-clone datasets are very large (`cad-1000-hours`, `zero-to-cad`,
  `zero-to-cad-100k`, `cad-recode`, `omni-cad`); respect each license/notes and
  use `--dry-run` first. No headed browsers.
- API keys must never be committed. Preserve the env → gopass → config-file
  precedence.
- TraceParts requires a logged-in browser session (`traceparts_session_cookie`)
  because of its MTCaptcha/AWS-WAF gate. Use `tools/traceparts_login.py`
  (strictly headless Camoufox; waits out checkpoints/network idle, validates
  `apollo_auth` + `aws-waf-token`, writes state atomically mode 0600, and
  auto-imports into `~/.config/stlhunt/cookies.json` + config; `--no-import` to
  only save the state file) or import an existing state with
  `stlhunt auth import-state traceparts <state>`. Rotated cookies are persisted
  in the unified store. Never store credentials/session cookies in git, and
  never dump cookie values. TraceParts is proprietary on-demand only — do not
  bulk-scrape/cache/redistribute downloads.
- MyMiniFactory supports either an official API key (`mmf_api_key`) or a website
  session (`mmf_session_cookie`) from `tools/myminifactory_login.py` (strictly
  headless; email/password flags, `STLHUNT_MMF_EMAIL`/`PASSWORD`, or
  `--op-item <uuid-or-title> --vault <vault>`). The session helper validates via
  `/settings/profile`, writes `myminifactory_state.json` atomically (0600), and
  imports cookies into `~/.config/stlhunt/cookies.json`. Without an API key the
  adapter uses the website `/api/search`, `/object/<id>`, and `/download/<id>`
  endpoints (free downloads; ZIP exposed as one file with included names in
  metadata). Manual import: `stlhunt auth import-state mmf <state>`.
- Thingiverse uses the website v2 API with a short-lived JWT + session cookies
  from `tools/thingiverse_login.py` (strictly headless; credentials via
  `--email`/`--password`, `STLHUNT_THINGIVERSE_EMAIL`/`PASSWORD`, or
  `--op-item <uuid-or-title> --vault <vault>`). It validates via the live v2
  search endpoint, writes `thingiverse_state.json` atomically (0600), imports
  Thingiverse cookies into `~/.config/stlhunt/cookies.json`, and saves the JWT
  as `thingiverse_token`. Manual import: `stlhunt auth import-state thingiverse
  <state>`. Legacy OAuth/API tokens still use the old REST API.
- GrabCAD search works anonymously, but extended details (comments/categories/
  related models), `archive_url`, and file downloads need `_grabcad_session`
  (`grabcad_session_cookie`). Use `tools/grabcad_login.py` with
  `STLHUNT_GRABCAD_EMAIL`/`STLHUNT_GRABCAD_PASSWORD` (or `--email`/`--password`
  /`--op-item`), then `stlhunt auth import-state grabcad <state>`. Downloads
  resolve the archive wrapper JSON and extract the ZIP (or fall back to
  individual `/files` download endpoints, including nested folders).
- Tests use `pytest-httpx` mocks; prefer adding mocked cases over live network
  calls. Coverage is configured to fail under 90% in `pyproject.toml`.
- Rendering is optional and heavy; guard optional imports so non-render commands
  still work without PyVista/VTK installed.
