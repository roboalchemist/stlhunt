# Changelog

## 0.1.3 — 2026-12-18

- Fixed Printables downloads to resolve the real model file URL from the
  GraphQL `filePreviewPath` instead of saving preview PNG images with
  `.stl`/`.3mf`/`.step` names. Opaque preview-only entries now fail with a
  clear message instead of silently saving or skipping.
- Added download validation: preview-image URLs are refused and downloaded
  content is checked by format/magic bytes (STL, 3MF, STEP/STP, OBJ, PLY,
  ZIP, 7z, RAR) before saving; images, HTML error pages, and malformed files
  are rejected and temp files cleaned up.
- Homebrew formula version bumped to 0.1.3.
- Thingiverse headless website login helper (`tools/thingiverse_login.py`)
- MyMiniFactory headless website login helper (`tools/myminifactory_login.py`)
  with website search/detail/download fallback when no API key is configured.
  with v2 API search/detail support; legacy OAuth/API tokens still work.

## 0.1.2 — 2026-12-18

- Search collages auto-generated in temporary search-page folders with
  parallel thumbnail downloads and manifests.
- Natural per-source search page sizes; source-wide `curl_cffi` browser
  impersonation and unified persistent cookie store with atomic, locked writes.
- Additional sources: Fab, Creality Cloud, Thangs, Pinshape, YouMagine,
  MakerOnline, Threeding, TurboSquid, 3D Warehouse, Tinkercad, CNCKing.
- Bulk CAD/research/robotics catalog expanded to 84 sources, including CAD
  datasets, Physical AI / SimReady assets, BOLTS, and Adafruit CAD Parts.
- Cults3D pricing metadata (`price`, `currency`, `is_free`, `open_priced`) and
  `search --free` filtering.
- TraceParts headless session refresh/import workflow and cookie rotation;
  source QA fixes for Printables, Thangs, MakerWorld, 3D Warehouse, Gazebo,
  NIH 3D, Smithsonian rate limiting, and credential hints.
- CI workflow, lint/test health, third-party license inventory, public docs,
  architecture diagram, and Homebrew formula/workflow updates.
