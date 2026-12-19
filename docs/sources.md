# stlhunt Source APIs

stlhunt integrates with **29 search sources**: 22 marketplace, gallery, and
dataset adapters plus 7 open CAD repositories. Source adapters live in
`src/stlhunt/sources/` and are registered in `src/stlhunt/sources/__init__.py`.
Natural page sizes are declared by each adapter's `default_page_size`; the
current table is in [README.md](../README.md#supported-sources) and
[AGENTS.md](../AGENTS.md). See [architecture.md](architecture.md) for the
module map and request flow.

## Marketplace, gallery, and dataset sources (22)

| Source | Auth | Natural page | Notes |
|---|---|---:|---|
| Printables (`printables`) | None; optional token/cookie | 36 | Unofficial GraphQL API; optional auth raises limits |
| Thingiverse (`thingiverse`) | Website login helper JWT or legacy OAuth/API token | 20 | Strictly headless helper `tools/thingiverse_login.py` stores the v2 session JWT + cookies; legacy REST API still supported |
| MyMiniFactory (`mmf`) | Website session cookie or API key | 100 | Official REST v2 with API key; website `/api/search` + object page + `/download/<id>` fallback with session cookies from `tools/myminifactory_login.py` |
| Cults3D (`cults3d`) | Username + API key | 48 | GraphQL; exposes `price`/`currency`/`is_free`/`open_priced` and supports `--free`; metadata only (DRM-restricted downloads) |
| Thangs (`thangs`) | None | 50 | Public search API; downloads require account/JWT |
| Pinshape (`pinshape`) | None | 12 | Public items search API + item HTML; public STL links when available |
| Fab (`fab`) | None | 24 | Public listing JSON API; downloads require account entitlement |
| MakerWorld (`makerworld`) | None; optional session cookie | 20 | Public search/detail API; no file download URLs |
| MakerOnline (`makeronline`) | None | 20 | Public search/detail JSON API; account needed for downloads |
| CGTrader (`cgtrader`) | API token | 120 | Official REST API v1 |
| GrabCAD (`grabcad`) | Optional session cookie | 100 | Search anonymous; full details/downloads need `_grabcad_session`; helper in `tools/grabcad_login.py` |
| NASA 3D (`nasa3d`) | None | 100 | GitHub-hosted NASA 3D Resources; raw file downloads |
| NIH 3D (`nih3d`) | None | 50 | Public API; no native search endpoint (adapter scans IDs) |
| Smithsonian (`smithsonian`) | Optional API key | 24 | Open Access 3D API; uses `DEMO_KEY` when unset |
| TraceParts (`traceparts`) | Browser session cookies | 40 | MTCaptcha/WAF gate; strictly headless helper `tools/traceparts_login.py` validates the session, writes state atomically (0600), and auto-imports into `~/.config/stlhunt/cookies.json`; proprietary on-demand CAD |
| Creality Cloud (`crealitycloud`) | None | 20 | Public `cxy` search/detail API; downloads need account (encrypted) |
| YouMagine (`youmagine`) | None | 20 | Public HTML search/detail; files downloaded externally |
| Threeding (`threeding`) | None | 24 | Public HTML search/detail; downloads need sign-in |
| TurboSquid (`turbosquid`) | None | 50 | Public HTML; DataDome 403 degrades gracefully to empty results |
| 3D Warehouse (`3dwarehouse`) | None | 64 | Public SketchUp 3D Warehouse search/detail; downloads need SketchUp account |
| Tinkercad (`tinkercad`) | None | 60 | Public gallery search/detail; STL export needs account |
| CNCKing (`cncking`) | None | 9 | WooCommerce Store API; purchases/downloads external |

## Open CAD repositories (7)

These adapters query public APIs and are excluded from `--source all` so a
normal search stays fast. Use `--source open` or a source name.

| Source | Auth | Natural page | Notes |
|---|---|---:|---|
| FreeCAD-library (`freecad`) | None | 100 | GitHub tree API — ~8,700 `.FCStd/.STEP/.STL` parts |
| SparkFun 3D_Models (`sparkfun`) | None | 100 | GitHub tree API — board/product models |
| Prusa i3 (`prusa`) | None | 100 | GitHub tree API — Original Prusa i3 MK3S |
| MuJoCo Menagerie (`mujoco`) | None | 100 | GitHub tree API — MJCF + STL/OBJ meshes |
| VoronDesign (`voron`) | None | 100 | GitHub tree API across 5 Voron repositories |
| KiCad (`kicad`) | None | 100 | GitLab tree API — official kicad-packages3D STEP/WRL |
| Gazebo Fuel (`gazebo`) | None | 20 | Fuel REST API; files populated only when exposed by record |

## Pricing metadata and `search --free`

Search results and model details include optional pricing fields:
`price` (float in `currency`, or `null` if unknown), `currency` (e.g. `EUR`),
`is_free` (`true` for a known zero price, `false` for paid, `null` unknown),
and `open_priced` (bool, Cults3D's flexible/open pricing flag; default
`false`). Cults3D fills these from GraphQL `price { cents currency formatted
value }` and `openPriced`; other sources currently leave them unknown.

`stlhunt search ... --free` returns only results with `is_free == true`
(known free); paid and unknown-priced results are excluded, so sources without
price metadata contribute no matches. Without `--free`, search output is
unchanged.

## Configuration and credentials

Credentials resolve in this order:

1. Environment variables (`STLHUNT_MMF_API_KEY`, `STLHUNT_THINGIVERSE_TOKEN`,
   `STLHUNT_CULTS3D_API_KEY`, `STLHUNT_CULTS3D_USERNAME`,
   `STLHUNT_MMF_SESSION_COOKIE`, `STLHUNT_MMF_EMAIL`, `STLHUNT_MMF_PASSWORD`,
   `STLHUNT_CGTRADER_API_TOKEN`, `STLHUNT_SMITHSONIAN_API_KEY`,
   `STLHUNT_PRINTABLES_TOKEN`, `STLHUNT_PRINTABLES_SESSION_COOKIE`,
   `STLHUNT_MAKERWORLD_SESSION_COOKIE`, `STLHUNT_GRABCAD_SESSION_COOKIE`,
   `STLHUNT_TRACEPARTS_SESSION_COOKIE`, `STLHUNT_TRACEPARTS_EMAIL`,
   `STLHUNT_TRACEPARTS_PASSWORD`, `STLHUNT_TRACEPARTS_FORMAT`,
   `STLHUNT_THINGIVERSE_EMAIL`, `STLHUNT_THINGIVERSE_PASSWORD`,
   `STLHUNT_PROXY_URL`, `STLHUNT_WEBSHARE_API_KEY`, etc.)
2. Optional `gopass` entries under `env/STLHUNT_*`
3. `~/.config/stlhunt/config.json` (mode `0600`, directory `0700`)

Use `stlhunt config set <key> <value>` or `stlhunt auth set <source> <token>`
to configure credentials. `stlhunt auth import-state <source> <state.json>`
imports Playwright/camoufox storage state for `printables`, `makerworld`,
`traceparts`, `grabcad`, `thingiverse`, or `mmf`; `stlhunt auth import-cookies <source>` supports
`thingiverse`, `grabcad`, and `cgtrader` from a Netscape cookie file or the
browser cookie store (`--from-browser`, requires `browser-cookie3` from the
`browser` extra). Session cookies and refreshed cookies are persisted in the
unified cookie jar at `~/.config/stlhunt/cookies.json` (mode `0600`).

All source requests use the shared `curl_cffi` browser-impersonating HTTP
client (`HTTPClient`, default `chrome124` profile). `STLHUNT_HTTP_BACKEND=httpx`
exists for unit-test mocks only; production code must use `HTTPClient`.
No API keys or session data should ever be committed.

## Bulk catalog

`stlhunt bulk list` lists the curated open-license catalog in
`src/stlhunt/bulk.py`: **84 sources** — 19 mechanical, 8 ECAD, 21 robotics, and
36 research datasets. Entries are GitHub/GitLab ZIP archives (`github_zip`,
`gitlab_zip`), project-page ZIP links (`page_zip`), shallow git clones
(`git_clone`), or `external`/manual downloads and gated datasets. Some research
datasets are non-commercial and several git clones are very large
(`cad-1000-hours`, `zero-to-cad`, `zero-to-cad-100k`, `cad-recode`,
`omni-cad`); large or selective-only HF repos include `simready-assets`,
`cadquarry`, `usdcraft-10k`, and `omniobject3d`. Check each entry's license and notes with `stlhunt bulk info
<name>`, and use `--dry-run` before fetching large datasets.
