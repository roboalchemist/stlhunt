# stlhunt Command Reference

Complete reference for all stlhunt commands. Every command accepts `--help`
for inline help.

---

## Global Flags

These flags are accepted on the root `stlhunt` invocation, before the
subcommand.

| Flag | Short | Type | Description |
|------|-------|------|-------------|
| `--version` | `-V` | flag | Print version + copyright + MIT license to stdout and exit 0 |
| `--format` | — | str | Default output format: `json`, `table`, or `plaintext` |
| `--json` | `-j` | flag | JSON output to stdout (also on every data-returning subcommand) |
| `--plaintext` | `-p` | flag | Tab-separated stdout output for piping |
| `--fields` | — | str | Comma-separated JSON field selection (dot notation supported) |
| `--jq` | — | str | jq expression to filter JSON output (implies JSON mode) |
| `--no-color` | — | flag | Disable colored output (also honors `NO_COLOR`) |
| `--verbose` | `-v` | flag | Progress information on stderr |
| `--quiet` | `-q` | flag | Suppress non-error stderr output |
| `--silent` | — | flag | Synonym for `--quiet` |
| `--debug` | — | flag | Debug logging on stderr |
| `--output` | `-o` | path | Write command output to FILE instead of stdout |
| `--format` | `-f` | str | Command-level output format: `json`, `table`, or `plaintext` |
| `--install-completion` / `--show-completion` | — | flag | Typer built-in shell completion helpers (no shell argument; detects current shell) |

Exit codes: `0` success, `1` user error (bad ref/credentials/not found), `2`
usage error (invalid flag/value/arguments), `3` system/runtime error
(network/filesystem/missing runtime dependency). In JSON mode errors are
structured JSON on stderr (`{"code","message","recoverable"}`).

---

## search

Search 3D printing platforms and open CAD repositories for models.

### Synopsis

```
stlhunt search <query> [OPTIONS]
```

### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `query` | Yes | Search query string |

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--source` | `-s` | str | `all` | `all`, `open`, or one of the 29 source names: `thingiverse`, `printables`, `mmf`, `cults3d`, `thangs`, `pinshape`, `fab`, `makerworld`, `makeronline`, `cgtrader`, `nih3d`, `grabcad`, `nasa3d`, `smithsonian`, `freecad`, `sparkfun`, `prusa`, `mujoco`, `voron`, `kicad`, `gazebo`, `traceparts`, `crealitycloud`, `youmagine`, `threeding`, `turbosquid`, `3dwarehouse`, `tinkercad`, `cncking` |
| `--limit` | `-n` | int | per-source natural page size | Max results per source (omitted = each source's declared `default_page_size`) |
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |
| `--collage` | — | path | auto temp folder | Write collage PNG at PATH (manifest `<stem>_manifest.json`; thumbnails beside PATH) |
| `--no-collage` | — | flag | false | Skip auto-generated collage and thumbnail downloads |
| `--collage-cols` | — | int | `4` | Collage grid columns |
| `--collage-size` | — | int | `256` | Collage thumbnail size in px |
| `--free` | — | flag | false | Only results known to be free (`is_free: true`, price 0); excludes paid and unknown-priced results (requires price-aware sources such as Cults3D) |

### Natural page sizes

When `--limit` is omitted, each adapter uses its natural page size:

| Source | Page | Source | Page | Source | Page |
|---|---:|---|---:|---|---:|
| `printables` | 36 | `thingiverse` | 20 | `mmf` | 100 |
| `cults3d` | 48 | `thangs` | 50 | `pinshape` | 12 |
| `fab` | 24 | `makerworld` | 20 | `makeronline` | 20 |
| `cgtrader` | 120 | `grabcad` | 100 | `nasa3d` | 100 |
| `nih3d` | 50 | `smithsonian` | 24 | `traceparts` | 40 |
| `crealitycloud` | 20 | `youmagine` | 20 | `threeding` | 24 |
| `turbosquid` | 50 | `3dwarehouse` | 64 | `tinkercad` | 60 |
| `cncking` | 9 | `gazebo` | 20 | `kicad` | 100 |
| `freecad` | 100 | `sparkfun` | 100 | `prusa` | 100 |
| `mujoco` | 100 | `voron` | 100 | — | — |

Server maximums cap explicit limits where applicable (for example Printables
100, Cults3D 100, GrabCAD 100, Thingiverse 50, Pinshape 1000, Fab 24,
MakerWorld 100, MakerOnline 50, CGTrader 120, Smithsonian 1000, Gazebo 100,
TraceParts 40, Creality Cloud 1000, YouMagine 20, Threeding 24, TurboSquid
200, 3D Warehouse 1000, Tinkercad 60, CNCKing 100, KiCad 100; open GitHub
repositories have no server page-size parameter).

### Collage / search-page output

By default every non-empty search creates a unique temp folder
`<tmp>/stlhunt-collages/<slug>_<timestamp>_<id>/` containing downloaded
thumbnails, `collage.png`, and `collage_manifest.json`. The collage uses tight
red bounding boxes with fused labels (`#N source:id — title`); missing or
failed thumbnails get placeholders. The manifest records `number`, `source`,
`id`, `title`, `creator`, `url`, `thumbnail_url`, `local_thumbnail`,
`has_thumbnail`, and `error`.

- `--collage PATH`: write collage at PATH and manifest at
  `<PATH stem>_manifest.json`; thumbnails use the PATH stem prefix beside it.
- `--no-collage`: skip thumbnail downloads and collage generation.
- With `--format json`, search results go to stdout and `Collage:`/`Manifest:`
  lines go to stderr. With `--format table`, paths print after the table.

### Output

**Table format** (default): rich table with columns `#`, `Source`, `ID`,
`Title`, `Creator`, `Likes`, `URL`.

**JSON format**: array of `SearchResult` objects in the same numbered order.

```json
[
  {
    "id": "12345",
    "source": "mmf",
    "title": "Raspberry Pi 4 Case with Fan",
    "description": "A ventilated case...",
    "url": "https://www.myminifactory.com/object/...",
    "thumbnail_url": "https://cdn.myminifactory.com/...",
    "creator": "maker42",
    "license": "CC-BY",
    "likes": 342,
    "downloads": 1890,
    "created_at": "2023-05-12T10:00:00",
    "tags": ["raspberry-pi", "case", "fan"],
    "price": null,
    "currency": null,
    "is_free": null,
    "open_priced": false
  }
]
```

Pricing fields are populated by price-aware sources (currently Cults3D):
`price` is a numeric amount in `currency` (or `null` if unknown), `is_free`
is `true` for a known zero price, `false` for paid, and `null` when unknown,
and `open_priced` marks Cults3D's flexible pay-what-you-want pricing. With
`--free`, only results with `is_free: true` are returned; paid and
unknown-priced results (including non-price-aware sources) are excluded.

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Unknown source, no sources configured, search error, or collage generation failure |

### Examples

```bash
stlhunt search "wall mount TV bracket" --limit 5
stlhunt search "raspberry pi 4 case" --source printables --limit 20
stlhunt search "bearing" --source freecad --limit 5
stlhunt search "stepper mount" --source open --limit 5 --format json
stlhunt search "thrust washer" --source traceparts --limit 5 --format json
stlhunt search "cable clip" --no-collage --format json | jq -r '.[].id'

# Pipe JSON to jq to extract IDs
stlhunt search "cable clip" --no-collage --format json | jq -r '.[].id'

# Only known-free models from a price-aware source
stlhunt search "benchy" --source cults3d --free --format json

# Find top result across all sources and download it
stlhunt search "cable manager" --limit 1 --format json | \
  jq -r '.[0] | .source + ":" + .id' | \
  xargs stlhunt download

stlhunt search "NEMA17" --limit 5 --collage /tmp/nema17.png
stlhunt search "NEMA17" --limit 5 --no-collage```

---

## get

Fetch full model metadata including file list, image URLs, tags, categories,
comments/related models where available, and metadata.

### Synopsis

```
stlhunt get <ref> [OPTIONS]
```

### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `ref` | Yes | Model reference as `source:id` (e.g. `mmf:12345`) or supported URL |

### URL Parsing

`source:id` works for all 29 `SourceName` values. Supported URL patterns
include:

| URL Pattern | Parsed As |
|-------------|-----------|
| `https://www.thingiverse.com/thing:12345` | `thingiverse:12345` |
| `https://www.printables.com/model/12345-slug` | `printables:12345` |
| `https://www.myminifactory.com/object/name-12345` | `mmf:12345` |
| `https://cults3d.com/en/3d-model/various/name` | `cults3d:name` |
| `https://www.cgtrader.com/free-3d-print-models/name-12345` | `cgtrader:<last segment>` |
| `https://3d.nih.gov/entries/3DPX-021858` (or `3dprint.nih.gov`) | `nih3d:3DPX-021858` |
| `https://grabcad.com/library/spur-gear-assembly-1` | `grabcad:spur-gear-assembly-1` |
| `https://thangs.com/m/842873` | `thangs:842873` |
| `https://www.fab.com/listings/<uid>` | `fab:<uid>` |
| `https://www.turbosquid.com/3d-models/<slug>-<id>` | `turbosquid:<full url>` |
| `https://pinshape.com/items/662-elephant` | `pinshape:662` |
| `https://makerworld.com/en/models/2777068` | `makerworld:2777068` |
| `https://www.crealitycloud.com/model-detail/<alias>` | `crealitycloud:<alias>` |
| `https://www.makeronline.com/model/<slug>/<id>.html` | `makeronline:<id>` |
| `https://github.com/FreeCAD/FreeCAD-library/blob/master/<path>` | `freecad:<encoded path>` |
| `https://github.com/sparkfun/3D_Models/blob/master/<path>` | `sparkfun:<encoded path>` |
| `https://github.com/prusa3d/Original-Prusa-i3/blob/MK3S/<path>` | `prusa:<encoded path>` |
| `https://github.com/google-deepmind/mujoco_menagerie/blob/main/<path>` | `mujoco:<encoded path>` |
| `https://github.com/VoronDesign/<repo>/blob/<ref>/<path>` | `voron:<repo>:<encoded path>` |
| `https://gitlab.com/kicad/libraries/kicad-packages3D/-/blob/master/<path>` | `kicad:<encoded path>` |
| `https://www.traceparts.com/en/product/<slug>?...` | `traceparts:<full url>` |
| `https://youmagine.com/designs/<uuid>` | `youmagine:<uuid>` |
| `https://www.threeding.com/3d-model/<id>-<slug>` | `threeding:<id>` |
| `https://3dwarehouse.sketchup.com/model/<id>[/<title>]` | `3dwarehouse:<id>` |
| `https://www.tinkercad.com/things/<id>-<slug>` | `tinkercad:<id>` |
| `https://cncking.com/buy-online/<slug>/` (or `?p=<id>`) | `cncking:<slug or id>` |
| `https://app.gazebosim.org/<owner>/fuel/models/<name>` | `gazebo:<owner>/<name>` |

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |

### Output

**Table format**: rich panel with title, description (truncated to 500 chars),
file list with sizes/formats, model files metadata (up to 20), categories,
software, tags, comment/related counts, and URL.

**JSON format**: `ModelDetail` object (superset of `SearchResult` with `files`,
`images`, `categories`, `softwares`, `comments`, `related_models`,
`metadata`).

```json
{
  "id": "12345",
  "source": "mmf",
  "title": "Model Name",
  "files": [
    {"name": "part1.stl", "url": "https://...", "size_bytes": 204800, "format": "stl"}
  ],
  "images": ["https://cdn.example.com/thumb.jpg"],
  "tags": ["tag1", "tag2"],
  "url": "https://..."
}
```

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Cannot parse ref, source not available/credentials missing, or fetch error |

### Examples

```bash
stlhunt get mmf:12345
stlhunt get "https://www.printables.com/model/67890-my-model"
stlhunt get thingiverse:99999 --format json | \
  jq -r '.files[] | select(.format == "stl") | .url'
```

---

## download

Download model files and preview images. Creates a subdirectory named
`{source}_{id}` inside the destination.

### Synopsis

```
stlhunt download <ref> [OPTIONS]
```

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--dest` | `-d` | path | `.` | Destination directory (creates `{source}_{id}` subfolder) |
| `--no-images` | — | flag | false | Skip preview images |
| `--no-stl` | — | flag | false | Skip model/CAD file downloads |
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |

### Behavior

- Creates `{dest}/{source}_{id}/` automatically.
- Generic sources download every file in `detail.files` (up to what the
  source API exposes), plus up to 5 preview images (`image_00.*` ...).
- TraceParts uses its logged-in per-model CAD request/download flow (preferred
  format from `traceparts_format`, default `stl`); GrabCAD resolves its archive
  wrapper JSON and extracts the ZIP or falls back to individual `/files`
  endpoints.
- Per-file failures are reported as warnings and do not abort the rest.

### Output

**Table format**: prints each downloaded path prefixed with `[stl]`, `[img]`,
or `[cad]`, then a summary.

**JSON format**:

```json
{"downloaded": ["/path/to/mmf_12345/part1.stl", "/path/to/mmf_12345/image_00.jpg"]}
```

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success (even if some individual files failed) |
| 1 | Source not available or cannot parse ref |

### Examples

```bash
stlhunt download mmf:12345
stlhunt download mmf:12345 --dest ~/Downloads/prints/
stlhunt download printables:67890 --no-stl --dest /tmp/preview/
stlhunt download "https://www.thingiverse.com/thing:12345" --format json
```

---

## render

Render an STL file to isometric PNG image(s) using PyVista.

### Synopsis

```
stlhunt render <stl_file> [OPTIONS]
```

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--output` | `-o` | path | `<stl_name>.png` | Output PNG path (base path when `--angles > 1`) |
| `--size` | — | int | `512` | Image width and height in pixels (NxN square) |
| `--angles` | `-a` | int | `1` | `1` = isometric, `3` = isometric + XY + XZ, `N` = N orbital views |
| `--bg` | — | str | `#2b2b2b` | Background color as hex string |
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |

### Angle Modes

| `--angles` value | Views rendered | Output files |
|------------------|----------------|--------------|
| `1` | Isometric | `model.png` |
| `3` | Isometric, XY, XZ | `model_00.png`, `model_01.png`, `model_02.png` |
| `N` | N evenly spaced orbital positions | `model_00.png` ... `model_NN.png` |

### Requirements

PyVista and a headless OpenGL backend are required. macOS works out of the
box; Linux headless requires `vtk-osmesa` instead of `vtk`:

```bash
pip uninstall vtk && pip install vtk-osmesa
```

### Output

**Table format**: prints each rendered path and size in KB.

**JSON format**:

```json
{"rendered": ["/path/to/model_00.png", "/path/to/model_01.png"]}
```

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | File not found, missing PyVista/VTK, or render failure |

### Examples

```bash
stlhunt render part.stl
stlhunt render part.stl --angles 3 --size 1024
stlhunt render part.stl --angles 6 --bg "#000000" --output /tmp/renders/part.png
stlhunt render part.stl --angles 3 --format json
```

---

## gallery

Generate a self-contained HTML gallery and optional mosaic PNG wall from a
directory of images.

### Synopsis

```
stlhunt gallery [DIRECTORY] [OPTIONS]
```

### Arguments

| Argument | Required | Default | Description |
|----------|----------|---------|-------------|
| `directory` | No | `.` | Directory to scan recursively |

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--output` | `-o` | path | `{dir}/gallery.html` | Output HTML path |
| `--cols` | `-c` | int | `4` | Number of columns in the grid |
| `--wall/--no-wall` | — | flag | `--wall` | Also generate a mosaic wall PNG |
| `--render-stl` | — | flag | false | Auto-render STL files found that lack a `.png` sibling |
| `--thumb-size` | — | int | `256` | Thumbnail size in pixels |
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |

### Behavior

- Recursively scans for `.jpg`, `.jpeg`, `.png`, `.webp`, and `.gif`.
- Embeds images as base64 data URIs in a self-contained HTML file.
- With `--wall`, writes `{output stem}_wall.png` beside the HTML unless
  `--no-wall`.
- With `--render-stl`, renders any `.stl` files that lack a sibling `.png`
  before collecting images.

### Output

**JSON format**:

```json
{"outputs": ["/path/to/gallery.html", "/path/to/gallery_wall.png"], "image_count": 12}
```

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Not a directory or no images found |

### Examples

```bash
stlhunt gallery .
stlhunt gallery ~/Downloads/prints/mmf_12345/ --cols 6
stlhunt gallery ~/models/ --render-stl --thumb-size 512
stlhunt gallery ~/prints/ --no-wall --output ~/prints/index.html
stlhunt gallery . --format json
```

---

## assess

Use Claude Vision (Haiku by default) to analyze model images and rate fit
against a stated need.

### Synopsis

```
stlhunt assess <target> [OPTIONS]
```

### Arguments

| Argument | Required | Description |
|----------|----------|-------------|
| `target` | Yes | Directory of images (or model reference `source:id` / URL) |

### Options

| Flag | Short | Type | Default | Description |
|------|-------|------|---------|-------------|
| `--prompt` | `-p` | str | `"Is this a good 3D print for general use?"` | Describe your need |
| `--model` | `-m` | str | `claude-haiku-4-5-20251001` | Anthropic Claude model ID |
| `--max-images` | — | int | `10` | Maximum images sent to Claude |
| `--format` | `-f` | str | `table` | Output format: `json` or `table` |

### Requirements

`ANTHROPIC_API_KEY` must be set in the environment.

### Behavior

- If `target` is a directory: recursively collects image files; JPEG, PNG,
  and WebP are the reliable formats for Claude Vision (avoid GIFs for
  `assess`).
- If `target` is a model reference or URL: downloads the model into a temp
  directory first, then assesses its preview images.
- Sends up to `--max-images` images to Claude with the prompt.
- Returns prompt, model, assessment text, extracted fit score (1–10, if
  present), and `images_analyzed`.

### JSON Output Example

```json
{
  "prompt": "I need a wall mount for a 65-inch TV",
  "model": "claude-haiku-4-5-20251001",
  "assessment": "**Models seen:** ...\n**Best match:** ...\n**Fit score:** 7/10\n...",
  "score": 7,
  "images_analyzed": 4
}
```

### Exit Codes

| Code | Meaning |
|------|---------|
| 0 | Success |
| 1 | Invalid target, no images found, missing `ANTHROPIC_API_KEY`, or API error |

### Examples

```bash
stlhunt assess ~/Downloads/prints/mmf_12345/ \
  --prompt "I need a wall mount for a 65-inch TV, studs 16 inches apart"

stlhunt assess "mmf:67890" --prompt "I need a planter for a 4-inch wide windowsill"

stlhunt assess ~/prints/ --prompt "Desk cable organizer, 5 USB cables" \
  --model claude-sonnet-4-5-20251022

stlhunt assess ~/prints/ --prompt "Phone stand for desk" --format json | \
  jq '{score: .score, images: .images_analyzed}'
```

---

## bulk

List and bulk-fetch open-license CAD / 3D model sources. Catalog lives in
`src/stlhunt/bulk.py`: **84 sources** — 19 mechanical, 8 ecad, 21 robotics,
36 research. Includes CAD/robotics/simulation datasets `cadgenbench`, `cad-recode`,
`cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`, `mfcad-plus-plus`,
`deepcad`, `text2cad`, `omni-cad`, `abc-dataset`, `fusion360-gallery`,
`benchcad`, `cadengbench`, `cadquarry`, `simready-assets`, `usdcraft-10k`,
`robocasa`, `ycb`, plus mechanical/ECAD libraries `bolts` and `adafruit-cad-parts`.

### Synopsis

```
stlhunt bulk list [--category mechanical|ecad|robotics|research] [--format json|table]
stlhunt bulk info <name> [--format json|table]
stlhunt bulk fetch <name|all> [--dest DIR] [--dry-run] [--force] [--include GLOB ...] [--format json|table]
```

### Options

| Command | Flag | Short | Default | Description |
|---|---|---|---|---|
| `list` | `--category` | `-c` | — | Filter by category |
| `list`/`info`/`fetch` | `--format` | `-f` | `table` | Output format: `json` or `table` |
| `fetch` | `--dest` | `-d` | `~/Downloads/stlhunt/bulk` | Destination directory |
| `fetch` | `--dry-run` | — | false | Print planned URLs/git commands without fetching |
| `fetch` | `--force` | — | false | Re-fetch existing targets |
| `fetch` | `--include` | — | — | Repeatable glob filter (e.g. `--include '*.step'`) |

### Kinds

- `github_zip` / `gitlab_zip`: download repository archive ZIP and extract
  safely.
- `page_zip`: resolve a ZIP link from a project page and extract.
- `git_clone`: shallow clone.
- `external`: manual download / registration required; returns an actionable
  error (for example `abc-dataset`, `deepcad`, `fusion360-gallery`,
  `gazebo-fuel`, `mfcad-plus-plus`, `nih-3d`, `shapenet`, `text2cad`).

Per-source failures during `fetch all` are reported and isolated; exit code 1
if any source fails. Research datasets vary in license/gating size: several
are non-commercial, and git clones such as `cad-1000-hours`, `zero-to-cad`,
`zero-to-cad-100k`, `cad-recode`, and `omni-cad` can be very large — check
`bulk info <name>` and use `--dry-run` first.

### Examples

```bash
stlhunt bulk list
stlhunt bulk list --category ecad --format json
stlhunt bulk info freecad-library
stlhunt bulk fetch freecad-library --dest ~/Downloads/cad/
stlhunt bulk fetch freecad-library --dry-run
stlhunt bulk fetch kicad-official --dest ~/Downloads/cad/ --include '*.step'
stlhunt bulk fetch all --dest ~/Downloads/cad/ --dry-run
```

---

## sources

Inspect source availability and test proxy routing.

### sources list

```bash
stlhunt sources list [--format json|table]
```

Lists all registered sources with availability, auth requirement
(`none`/`optional`/`required`), and proxy status.

### sources info

```bash
stlhunt sources info <source>
```

Arguments: any of `thingiverse`, `printables`, `mmf`, `cults3d`, `thangs`,
`pinshape`, `fab`, `makerworld`, `makeronline`, `cgtrader`, `nih3d`,
`grabcad`, `nasa3d`, `smithsonian`, `freecad`, `sparkfun`, `prusa`, `mujoco`,
`voron`, `kicad`, `gazebo`, `traceparts`, `crealitycloud`, `youmagine`,
`threeding`, `turbosquid`, `3dwarehouse`, `tinkercad`, `cncking`.

### sources proxy-test

```bash
stlhunt sources proxy-test [--source NAME]
```

Makes a request through the configured proxy (honoring `use_proxy_for`) to
report the egress IP. Exits 1 if no proxy is configured or the test fails.

---

## auth

Manage authentication for platforms.

### auth status

```bash
stlhunt auth status [--format json|table|plaintext] [--json]
```

Shows configured auth slots for `thingiverse`, `grabcad`, `cgtrader`, `mmf`,
`cults3d`, `printables`, `makerworld`, `traceparts`, `webshare` (values
masked).

### auth set

```bash
stlhunt auth set <source> <value> [--dry-run]
```

Supported sources: `thingiverse`, `grabcad`, `cgtrader`, `mmf`, `cults3d`,
`printables`, `makerworld`, `traceparts`, `webshare`. Stores the
corresponding config key and saves `config.json`. With `--dry-run`, validates
the source and reports what would be saved without writing config or cookies
(exit 1 for an unknown source).

### auth import-state

```bash
stlhunt auth import-state <source> <state.json> [--dry-run]
```

Imports a Playwright/camoufox `storage_state` JSON file and also merges its
cookies into the unified cookie store. With `--dry-run`, validates the file
and reports the matching cookies/config keys without writing anything.
Supported sources:

- `printables`: extracts `auth.access_token` (and `auth.*` cookies); saves
  `printables_token` + `printables_session_cookie`.
- `makerworld`: saves all `*.makerworld.com` cookies as
  `makerworld_session_cookie`.
- `traceparts`: saves all `*.traceparts.com` cookies as
  `traceparts_session_cookie`.
- `grabcad`: extracts `_grabcad_session` and saves `grabcad_session_cookie`.
- `thingiverse`: extracts the website `tv_access_token` JWT from state origins
  plus Thingiverse cookies, saves `thingiverse_token`, and replaces
  thingiverse.com cookies in the unified store.
- `mmf`: imports MyMiniFactory website session cookies as `mmf_session_cookie`
  and replaces myminifactory.com cookies in the unified store (website
  search/detail/download fallback).

Login helpers (optional `browser` extra) produce validated state files:

```bash
# Thingiverse (strictly headless website login; auto-imports by default)
export STLHUNT_THINGIVERSE_EMAIL=you@example.com
export STLHUNT_THINGIVERSE_PASSWORD=...
python tools/thingiverse_login.py --op-item Thingiverse --vault <vault>

# MyMiniFactory (strictly headless website login; auto-imports by default)
export STLHUNT_MMF_EMAIL=you@example.com
export STLHUNT_MMF_PASSWORD=...
python tools/myminifactory_login.py --op-item myminifactory --vault <vault>

# TraceParts (strictly headless; waits out MTCaptcha/WAF)
export STLHUNT_TRACEPARTS_EMAIL=you@example.com
export STLHUNT_TRACEPARTS_PASSWORD=...
python tools/traceparts_login.py --out ~/.config/stlhunt/traceparts_state.json
stlhunt auth import-state traceparts ~/.config/stlhunt/traceparts_state.json

# GrabCAD (use --headless in automation)
export STLHUNT_GRABCAD_EMAIL=you@example.com
export STLHUNT_GRABCAD_PASSWORD=...
python tools/grabcad_login.py --headless --out ~/.config/stlhunt/grabcad_state.json
stlhunt auth import-state grabcad ~/.config/stlhunt/grabcad_state.json
```

Helpers accept `--email`/`--password` and optional `--op-item <uuid-or-title>
--vault <vault>` for 1Password CLI. `thingiverse_login.py`, `myminifactory_login.py`, and
`traceparts_login.py` are strictly headless and auto-import into the unified
cookie store/config by default (`--no-import` to only save state).
`grabcad_login.py` accepts `--headless`. Default outputs live under
`~/.config/stlhunt/`.

### auth import-cookies

```bash
stlhunt auth import-cookies <source> [cookie_file] [--from-browser chrome|firefox|safari] [--dry-run]
```

Supported sources: `thingiverse` (cookie `token`), `grabcad` (cookie
`_grabcad_session`), `cgtrader` (cookie `_session`). Reads a Netscape
`cookies.txt` file or directly from a browser store (requires
`browser-cookie3` from the `browser` extra). Saves the config key and writes
the cookie to the unified store; `--dry-run` validates and previews without
writing config or cookies.

---

## config

Manage persistent configuration.

### config get

```bash
stlhunt config get <key>
```

Sensitive fields (API keys, cookies, `proxy_url`) are masked as first 4 chars
plus `****`; missing values show `(not set)`.

### config set

```bash
stlhunt config set <key> <value> [--dry-run]
```

Writes `~/.config/stlhunt/config.json` with mode `0600` (directory `0700`).
Integer fields are coerced to int; list fields (`use_proxy_for`) accept a JSON
list or comma-separated string. `--dry-run` validates the key and prints the
masked preview (`dry_run: true, saved: false` in JSON) without writing.

### config list

```bash
stlhunt config list [--format json|table]
```

Prints all config keys with sensitive values masked.

### Configuration Keys

| Key | Type | Default | Description |
|---|---|---|---|
| `mmf_api_key` | str | — | MyMiniFactory official API key (optional if website session is configured) |
| `mmf_session_cookie` | str | — | MyMiniFactory website session cookie header from `tools/myminifactory_login.py` |
| `cults3d_api_key` | str | — | Cults3D API key |
| `cults3d_username` | str | — | Cults3D username |
| `thingiverse_token` | str | — | Thingiverse website session JWT (from `tools/thingiverse_login.py`) or legacy OAuth/API token |
| `cgtrader_api_token` | str | — | CGTrader API token |
| `grabcad_session_cookie` | str | — | `_grabcad_session` cookie (optional; enables full details/downloads) |
| `smithsonian_api_key` | str | — | Smithsonian API key (optional; `DEMO_KEY` used when unset) |
| `printables_token` | str | — | Printables bearer token (optional) |
| `printables_session_cookie` | str | — | Printables `auth.*` cookie header (preferred over bearer token) |
| `makerworld_session_cookie` | str | — | MakerWorld raw Cookie header (optional) |
| `traceparts_session_cookie` | str | — | TraceParts raw Cookie header |
| `traceparts_email` / `traceparts_password` | str | — | Optional metadata for login helper |
| `traceparts_format` | str | `stl` | Preferred TraceParts CAD format (`stl`, `step`, `iges`, `3mf`, ...) |
| `proxy_url` | str | — | Static proxy URL (may include credentials; masked) |
| `webshare_api_key` | str | — | Webshare API key for auto-resolved proxy (alias env `WEBSHARE_API_KEY`) |
| `webshare_proxy_address` | str | — | Pin a specific Webshare proxy address |
| `use_proxy_for` | list | `[]` | Source names to proxy; empty or `["all"]` = all sources |
| `default_format` | str | `table` | Stored preference; not currently applied by CLI |
| `default_limit` | int | `10` | Stored preference; not currently applied by CLI (search uses natural page size unless `--limit`) |
| `download_dir` | str | `~/Downloads/stlhunt` | Stored preference; not currently applied by CLI |
| `render_size` | int | `512` | Stored preference; not currently applied by CLI |
| `render_angles` | int | `3` | Stored preference; not currently applied by CLI |

### Credential Priority

1. Environment variable (e.g. `STLHUNT_MMF_API_KEY`)
2. Optional gopass secret (e.g. `gopass show -o env/STLHUNT_MMF_API_KEY`)
3. Config file (`~/.config/stlhunt/config.json`)

### Examples

```bash
stlhunt config set mmf_api_key abc123def456
stlhunt config set traceparts_format step
stlhunt config set use_proxy_for printables,makerworld
stlhunt config set use_proxy_for all
stlhunt config set default_format json --dry-run
stlhunt config get mmf_api_key
stlhunt config list --format json
```

---

## skill

### skill print

```bash
stlhunt skill print
```

Prints `SKILL.md` from the repo/skill directory to stdout.

### skill add

```bash
stlhunt skill add [--dest DIR] [--dry-run]
```

Copies `SKILL.md` and the `reference/` directory to
`~/.claude/skills/stlhunt/` by default, creating the directory if needed.
`--dry-run` prints the install target without creating or copying files.

```bash
stlhunt skill add
stlhunt skill add --dest ~/my-skills/stlhunt/
stlhunt skill add --dest ~/my-skills/stlhunt/ --dry-run
```

---

## version, docs, completion

```bash
stlhunt version          # prints version + copyright + MIT license
stlhunt --version / -V   # same GNU-style output, exits immediately
stlhunt docs             # print the embedded README to stdout
stlhunt completion bash  # print a real completion script (also zsh|fish)
```

Typer's built-in completion helpers are also available from an interactive
shell:

```bash
stlhunt --show-completion
stlhunt --install-completion
```

---

## Agent-Forward Output & Errors

Every data-returning subcommand accepts (in addition to or instead of the root flags):

```bash
--json/-j      JSON to stdout
--plaintext/-p Tab-separated stdout
--fields LIST  Comma-separated JSON field selection (dot notation supported)
--jq EXPR      Apply jq to JSON output (implies JSON mode)
--no-color     Disable color (also respects NO_COLOR)
--verbose/-v   Progress output to stderr
--quiet/-q     Suppress non-error stderr
--silent       Synonym for --quiet
--debug        Debug output to stderr
```

`stdout` carries data only; logs/warnings/errors go to `stderr`. Mutating
commands support `--dry-run` (`download`, `render`, `gallery`, `bulk fetch`,
`config set`, `auth set`, `auth import-state`, `auth import-cookies`, `skill
add`). `--output/-o` redirects stdout (root flag or after data-returning
subcommands; `render`/`gallery` use `-o` for their own output file when placed
after the command). `--fields`/`--jq` cannot be combined with `--plaintext`
(usage exit 2).

## Environment Variables

| Variable | Description |
|----------|-------------|
| `STLHUNT_MMF_API_KEY` | MyMiniFactory official API key |
| `STLHUNT_MMF_SESSION_COOKIE` | MyMiniFactory website session cookie header |
| `STLHUNT_MMF_EMAIL` / `STLHUNT_MMF_PASSWORD` | MyMiniFactory headless login helper credentials |
| `STLHUNT_CULTS3D_API_KEY` | Cults3D API key |
| `STLHUNT_CULTS3D_USERNAME` | Cults3D username |
| `STLHUNT_THINGIVERSE_TOKEN` | Thingiverse OAuth/API token |
| `STLHUNT_CGTRADER_API_TOKEN` | CGTrader REST API token |
| `STLHUNT_SMITHSONIAN_API_KEY` | Smithsonian API key (optional) |
| `STLHUNT_PRINTABLES_TOKEN` | Printables bearer token (optional) |
| `STLHUNT_PRINTABLES_SESSION_COOKIE` | Printables cookie header (optional) |
| `STLHUNT_MAKERWORLD_SESSION_COOKIE` | MakerWorld cookie header (optional) |
| `STLHUNT_GRABCAD_SESSION_COOKIE` | GrabCAD `_grabcad_session` cookie |
| `STLHUNT_TRACEPARTS_SESSION_COOKIE` | TraceParts cookie header |
| `STLHUNT_TRACEPARTS_EMAIL` / `STLHUNT_TRACEPARTS_PASSWORD` | TraceParts login helper credentials |
| `STLHUNT_TRACEPARTS_FORMAT` | TraceParts preferred CAD format override |
| `STLHUNT_GRABCAD_EMAIL` / `STLHUNT_GRABCAD_PASSWORD` | GrabCAD login helper credentials |
| `STLHUNT_PROXY_URL` | Static proxy URL |
| `STLHUNT_WEBSHARE_API_KEY` (alias `WEBSHARE_API_KEY`) | Webshare proxy API key |
| `STLHUNT_HTTP_BACKEND` | `httpx` for unit-test mocks only; production/default uses `curl_cffi` |
| `STLHUNT_IMPERSONATE` | Optional curl_cffi impersonation profile override |
| `ANTHROPIC_API_KEY` | Required for `stlhunt assess` |

---

## File Format Reference

Supported download file formats (from `FileFormat` enum):

| Value | Extension |
|-------|-----------|
| `stl` | `.stl` |
| `obj` | `.obj` |
| `step` | `.step` / `.stp` |
| `3mf` | `.3mf` |
| `ply` | `.ply` |
| `other` | any other |

Supported image formats: `.jpg`, `.jpeg`, `.png`, `.webp`, `.gif` (gallery);
`.jpg`, `.jpeg`, `.png`, `.webp` sent to Claude by `assess`.

## Data Paths

- `~/.config/stlhunt/config.json` — configuration (mode `0600`).
- `~/.config/stlhunt/cookies.json` — unified persistent cookie jar (mode
  `0600`).
- `<tmp>/stlhunt-collages/<slug>_<ts>_<id>/` — auto-generated search page
  folders.
- `~/Downloads/stlhunt/bulk/` — default `bulk fetch` destination.
