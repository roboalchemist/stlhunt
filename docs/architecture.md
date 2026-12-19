# stlhunt Architecture

stlhunt is a single-process Python CLI. Commands in `src/stlhunt/main.py`
orchestrate source adapters and local processing modules; all source, collage,
and bulk-fetch HTTP traffic goes through one shared `HTTPClient` backed by
`curl_cffi` browser impersonation and a persistent cookie store. (Proxy listing
for Webshare is resolved separately in `config.py`.)

## System diagram

```mermaid
flowchart TD
    User["User, scripts, or Claude Code skill"] --> CLI["CLI layer<br/>main.py (Typer app)<br/>cli/bulk.py"]

    CLI --> Search["search<br/>parallel queries + table/JSON"]
    CLI --> GetDownload["get / download<br/>details, files, images"]
    CLI --> Render["render<br/>PyVista STL to PNG"]
    CLI --> Gallery["gallery<br/>base64 HTML + mosaic wall"]
    CLI --> Assess["assess<br/>Anthropic Claude Vision"]
    CLI --> BulkCmd["bulk<br/>list / info / fetch"]
    CLI --> Admin["config / auth / sources / skill<br/>version / docs / completion"]

    Search --> Registry["Source registry<br/>sources/__init__.py<br/>29 adapters"]
    Search --> Collage["Collage builder<br/>main.py + gallery_gen.py<br/>temp page folder + manifest"]
    GetDownload --> Registry

    Registry --> Market["Marketplace, gallery and dataset adapters (22)"]
    Registry --> Open["Open CAD repository adapters (7)<br/>OpenRepoSource subclasses, Voron, KiCad, Gazebo"]

    Collage --> HTTP["HTTPClient<br/>http_client.py<br/>curl_cffi Chrome impersonation + retries"]
    Market --> HTTP
    Open --> HTTP
    GetDownload --> HTTP
    HTTP --> Cookies["CookieStore<br/>session_store.py<br/>~/.config/stlhunt/cookies.json"]

    BulkCmd --> BulkEngine["bulk.py<br/>84-source catalog<br/>zip / git / external fetch planning"]
    BulkEngine --> HTTP

    Admin --> Config["Config<br/>config.py<br/>env -> gopass -> config.json"]
    HTTP --> Config
    Assess --> Anthropic["Anthropic API"]
    Render --> PyVista["PyVista / VTK"]
    Gallery --> Pillow["Pillow"]
    Collage --> Pillow
```

## Request and data flow

1. **CLI entry** — Typer parses a subcommand in `main.py` (or `cli/bulk.py`
   for `bulk list|info|fetch`). Help/version paths never touch the network.
2. **Search** — `search` fans out concurrently across the adapter registry.
   `--source all` selects the 22 marketplace/gallery/dataset adapters;
   `--source open` selects the 7 open repository adapters; `--source <name>`
   selects one. Open repositories are excluded from `all` because they fetch
   repository trees. Each adapter receives `limit=None` when `--limit` is
   omitted and resolves its declared natural page size.
3. **Collage** — For a non-empty search, thumbnails are downloaded in
   parallel through `HTTPClient`, then `gallery_gen.create_labeled_collage`
   writes `collage.png` and `collage_manifest.json` into a unique temp folder
   (or the `--collage PATH` location). `--no-collage` skips this step.
4. **Detail and download** — `get`/`download` parse `source:id` or supported
   platform URLs, fetch a `ModelDetail` from the adapter, and save files under
   `{dest}/{source}_{id}/`. Per-file failures are reported without aborting
   the rest of the download.
5. **Local processing** — `renderer.py` renders STL files with PyVista;
   `gallery_gen.py` builds a self-contained base64 HTML gallery and Pillow
   mosaic wall; `assessor.py` sends images to Claude Vision and parses a fit
   score.
6. **Bulk catalog** — `bulk.py` holds 84 curated entries (19 mechanical,
   8 ECAD, 21 robotics, 36 research) and plans/fetches ZIP archives, shallow
   git clones, or reports actionable errors for external/manual datasets.
7. **HTTP and sessions** — `http_client.py` uses `curl_cffi` with a Chrome
   impersonation profile, retry policy, and the unified cookie jar managed by
   `session_store.py`. `config.py` resolves credentials from environment
   variables, optional `gopass`, and `~/.config/stlhunt/config.json`.

## Module map

| Path | Responsibility |
|---|---|
| `src/stlhunt/main.py` | Root Typer app; all primary commands (`search`, `get`, `download`, `render`, `gallery`, `assess`, `config`, `sources`, `auth`, `skill`, `version`, `docs`, `completion`) plus search/collage orchestration and URL parsing |
| `src/stlhunt/cli/bulk.py` | `stlhunt bulk list|info|fetch` Typer sub-app |
| `src/stlhunt/models.py` | Pydantic models (`SearchResult`, `ModelDetail`, `SourceFile`), `SourceName` enum, `FileFormat` enum |
| `src/stlhunt/sources/base.py` | `Source` ABC with `default_page_size`, `max_page_size`, limit resolution, download default |
| `src/stlhunt/sources/__init__.py` | Adapter registry (`SOURCES`), `OPEN_LIBRARY_SOURCES`, `get_source()` |
| `src/stlhunt/sources/*.py` | One adapter per platform; `openrepo.py` provides the GitHub tree base class for FreeCAD-library, SparkFun, Prusa, and MuJoCo |
| `src/stlhunt/http_client.py` | Shared async `HTTPClient` using `curl_cffi` (httpx fallback for tests), retries, downloads, proxy support |
| `src/stlhunt/session_store.py` | Unified persistent cookie store at `~/.config/stlhunt/cookies.json` (mode `0600`), imports from storage-state JSON |
| `src/stlhunt/config.py` | Config dataclass, env → gopass → config-file credential resolution, Webshare proxy resolution, typed `set()` |
| `src/stlhunt/gallery_gen.py` | Image collection, base64 HTML gallery, mosaic wall, labeled collage with placeholders |
| `src/stlhunt/renderer.py` | PyVista headless STL rendering (`1`, `3`, or N orbital views) |
| `src/stlhunt/assessor.py` | Anthropic Claude Vision request and score extraction |
| `src/stlhunt/bulk.py` | 84-source bulk catalog, fetch planning, safe ZIP extraction, git clone, fetch engine |
| `src/stlhunt/cli/{search,download,render,gallery,assess}.py` | Legacy stub modules not wired into the root CLI; `main.py` is the active implementation |
| `tools/traceparts_login.py`, `tools/grabcad_login.py` | Optional browser-based login helpers producing Playwright/camoufox `storage_state` files for `stlhunt auth import-state` (requires `[browser]` extra) |
| `skill/` | Claude Code skill (`SKILL.md` and `reference/commands.md`); `stlhunt skill print|add` installs it |
| `docs/` | This architecture note, `docs/sources.md` source API/config reference, and `docs/brew-formula.rb` Homebrew formula template |

## Storage locations

| Path | Purpose |
|---|---|
| `~/.config/stlhunt/config.json` | Persisted preferences and credentials (mode `0600`, directory `0700`) |
| `~/.config/stlhunt/cookies.json` | Unified cookie/session jar (mode `0600`) |
| `~/.config/stlhunt/*-session.json` | Optional session-state files merged into the cookie store |
| `<tmp>/stlhunt-collages/<slug>_<ts>_<id>/` | Auto-generated search page folder: `collage.png`, `collage_manifest.json`, thumbnails |
| `~/Downloads/stlhunt/bulk/` | Default `bulk fetch` destination |

## Extending stlhunt

- **New source**: add an adapter under `src/stlhunt/sources/` following
  `base.py`, declare `default_page_size` from the platform's real website page
  size, use `HTTPClient`, add the value to `SourceName`, register it in
  `sources/__init__.py`, and expose it in CLI help/README source lists.
- **New bulk entry**: add a `BulkSource` to `BULK_SOURCES` in `bulk.py` with
  accurate URL, license, formats, kind, and access notes.
- See [CONTRIBUTING.md](../CONTRIBUTING.md) for setup and tests.
