# Third-Party Licenses

stlhunt is licensed under the MIT License (see [LICENSE](LICENSE)).

This file inventories the licenses of the third-party Python packages that
stlhunt's base install and optional `dev` and `browser` extras depend on.

## Scope and method

- Inventory date: 2026-12-18.
- Resolved with `pip install -e ".[dev,browser]"` (Python 3.12, macOS) using
  current PyPI releases, and read from installed distribution metadata
  (`importlib.metadata`: `License-Expression`, `License`, and Trove license
  classifiers). Where those fields were blank, prose-only, or inconsistent, the
  bundled `LICENSE` file or classifier is cited in the Notes column.
- Versions reflect what the resolver selected on that date and platform;
  other platforms may install platform-specific packages (for example PyObjC on
  macOS, `jeepney`/`dbus-python` on Linux, `shadowcopy` on Windows) and newer
  releases may use different versions or licenses.
- This is an inventory, not legal advice. The full license text shipped with
  each package governs its use. When redistributing a bundled environment, keep
  each dependency's license and notice files.

## Summary

- **No GPL, AGPL, or non-commercial licensed Python packages** were found in the
  base, dev, or browser dependency closures.
- **LGPL-3.0 (weak copyleft), optional `browser` extra only:**
  `browser-cookie3` (LGPL-3.0; its metadata field says `lgpl` and its bundled
  license file is LGPLv3), `cursory` (LGPL-3.0-or-later), and `myuri`
  (LGPL-3.0-or-later, via `camoufox` -> `camoucore` -> `myuri`). These are not
  required by the core CLI. If redistributing an environment that bundles them,
  comply with LGPL-3.0 obligations (include license notices, make corresponding
  source available, and do not prevent relinking).
- **MPL-2.0 (file-level copyleft):** `certifi` and `tqdm` (runtime),
  `orjson` (browser extra; `MPL-2.0 AND (Apache-2.0 OR MIT)`), `pathspec`
  (dev), and `jinxed` (browser extra). MPL-2.0 applies per file; retain notices
  and make source of any modified MPL-covered files available.
- **Everything else** uses permissive licenses (MIT, BSD-2/3-Clause,
  Apache-2.0, ISC, PSF-2.0 / Python-2.0.1, MIT-CMU, and compound permissive
  expressions).

## Runtime dependencies (base install)

| Package | Version | Scope | License (metadata-derived) | Notes |
|---|---:|---|---|---|
| annotated-doc | 0.0.7 | runtime | MIT |  |
| annotated-types | 0.8.0 | runtime | MIT |  |
| anthropic | 2.23.0 | runtime | Apache-2.0 | direct dependency; from metadata License field/classifier |
| anyio | 4.16.0 | runtime | MIT |  |
| attrs | 26.1.0 | runtime | MIT |  |
| certifi | 2026.11.20 | runtime | MPL-2.0 | License field; MPL 2.0 classifier |
| cffi | 2.1.1 | runtime | MIT-0 |  |
| charset-normalizer | 3.5.3 | runtime | MIT | from metadata License field/classifier |
| contourpy | 1.4.0 | runtime | BSD-3-Clause |  |
| curl_cffi | 0.17.1 | runtime | MIT | direct dependency |
| cycler | 0.12.1 | runtime | BSD-3-Clause | Bundled LICENSE (3-clause BSD); Trove BSD classifier |
| cyclopts | 5.8.0 | runtime | Apache-2.0 |  |
| docstring_parser | 0.18.0 | runtime | MIT | from metadata License field/classifier |
| fonttools | 4.69.1 | runtime | MIT | from metadata License field/classifier |
| h11 | 0.16.0 | runtime | MIT | from metadata License field/classifier |
| httpcore | 1.0.9 | runtime | BSD-3-Clause |  |
| httpcore2 | 2.18.1 | runtime | BSD-3-Clause |  |
| httpx | 0.28.1 | runtime | BSD-3-Clause | direct dependency; from metadata License field/classifier |
| httpx2 | 2.18.1 | runtime | BSD-3-Clause |  |
| idna | 3.22 | runtime | BSD-3-Clause |  |
| jiter | 0.21.0 | runtime | MIT |  |
| kiwisolver | 1.5.1 | runtime | BSD-3-Clause | Bundled LICENSE (Modified BSD); Trove BSD classifier |
| markdown-it-py | 4.4.0 | runtime | MIT | Trove MIT classifier; License field empty; bundles LICENSE.markdown-it |
| matplotlib | 3.11.2 | runtime | Matplotlib License (PSF-style) | License field (Matplotlib license); PSF classifier; wheel bundles third-party components under compatible licenses |
| mdurl | 0.1.2 | runtime | MIT | Trove MIT classifier; License field empty |
| numpy | 2.5.5 | runtime | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | License-Expression; compound permissive licenses |
| opentelemetry-api | 1.46.2 | runtime | Apache-2.0 |  |
| packaging | 26.4 | runtime | Apache-2.0 OR BSD-2-Clause | License-Expression "Apache-2.0 OR BSD-2-Clause" |
| pillow | 13.0.0 | runtime | MIT-CMU | direct dependency |
| platformdirs | 4.16.0 | runtime | MIT |  |
| pooch | 1.9.0 | runtime | BSD-3-Clause |  |
| pycparser | 3.12 | runtime | BSD-3-Clause |  |
| pydantic | 2.14.4 | runtime | MIT | direct dependency |
| pydantic_core | 2.50.5 | runtime | MIT |  |
| Pygments | 2.21.0 | runtime | BSD-2-Clause |  |
| pyobjc-core | 13.1 | runtime | MIT | macOS only (pyvista marker); from metadata License field/classifier |
| pyobjc-framework-Cocoa | 13.1 | runtime | MIT | macOS only (pyvista marker); from metadata License field/classifier |
| pyparsing | 3.3.4 | runtime | MIT |  |
| python-dateutil | 4.0.0 | runtime | BSD-3-Clause |  |
| pyvista | 0.49.3 | runtime | MIT | direct dependency |
| pyvista-validation | 0.2.2 | runtime | MIT |  |
| requests | 2.34.2 | runtime | Apache-2.0 | from metadata License field/classifier |
| rich | 15.0.0 | runtime | MIT | direct dependency; from metadata License field/classifier |
| rich-rst | 2.2.0 | runtime | MIT |  |
| scooby | 0.12.1 | runtime | MIT |  |
| shellingham | 1.5.4 | runtime | ISC | from metadata License field/classifier |
| sniffio | 1.3.1 | runtime | MIT OR Apache-2.0 | License field "MIT OR Apache-2.0"; both classifiers |
| tenacity | 9.2.1 | runtime | Apache-2.0 | direct dependency |
| tqdm | 4.70.2 | runtime | MPL-2.0 AND MIT | direct dependency; License field "MPL-2.0 AND MIT" |
| trimesh | 5.2.5 | runtime | MIT | direct dependency; License field (MIT text); MIT classifier |
| truststore | 0.10.5 | runtime | MIT |  |
| typer | 0.29.5 | runtime | MIT | direct dependency |
| typing-inspection | 0.4.5 | runtime | MIT |  |
| typing_extensions | 4.16.0 | runtime | PSF-2.0 |  |
| tzdata | 2026.6 | runtime | Apache-2.0 | from metadata License field/classifier |
| urllib3 | 2.8.1 | runtime | MIT |  |
| vtk | 9.7.2 | runtime | BSD (VTK-style; see package LICENSE) | License field "BSD"; Trove BSD classifier |

## Optional `browser` extra

`pip install "stlhunt[browser]"` adds:

| Package | Version | Scope | License (metadata-derived) | Notes |
|---|---:|---|---|---|
| blessed | 1.53.0 | browser | MIT |  |
| browser-cookie3 | 0.20.1 | browser | LGPL-3.0 | direct dependency; License field "lgpl"; bundled LICENSE is LGPLv3 |
| camoucat | 0.5.12 | browser | MIT |  |
| camoucore | 0.8.3 | browser | MIT |  |
| camoufox | 0.5.11 | browser | MIT | direct dependency |
| click | 8.5.1 | browser, dev | BSD-3-Clause |  |
| cursory | 2.1.0 | browser | LGPL-3.0-or-later | License-Expression LGPL-3.0-or-later |
| editor | 2.0.1 | browser | MIT |  |
| fpgen | 1.3.0 | browser | Apache-2.0 | from metadata License field/classifier |
| greenlet | 3.5.6 | browser | MIT AND PSF-2.0 | License-Expression "MIT AND PSF-2.0" |
| indexed_zstd | 1.7.2 | browser | MIT | from metadata License field/classifier |
| inquirer | 3.4.1 | browser | MIT | from metadata License field/classifier |
| jinxed | 2.1.1 | browser | MPL-2.0 | License field "MPLv2.0"; MPL 2.0 classifier |
| language-tags | 1.3.2 | browser | MIT |  |
| lz4 | 4.4.5 | browser | BSD-2-Clause | Bundled LICENSE (2-clause BSD); Trove BSD classifier |
| myuri | 5.1.1 | browser | LGPL-3.0-or-later | License-Expression LGPL-3.0-or-later |
| orjson | 3.13.0 | browser | MPL-2.0 AND (Apache-2.0 OR MIT) | License-Expression; MPL/Apache/MIT classifiers |
| playwright | 1.62.0 | browser | Apache-2.0 |  |
| pycryptodomex | 3.24.2 | browser | BSD + Public Domain | License field "BSD, Public Domain"; BSD/Public Domain classifiers |
| pyee | 13.0.1 | browser | MIT | from metadata License field/classifier |
| pyobjc-framework-Quartz | 13.1 | browser | MIT | macOS only (screeninfo marker); from metadata License field/classifier |
| PySocks | 1.7.1 | browser | BSD-3-Clause | Bundled LICENSE (3-clause BSD); License field "BSD" |
| PyYAML | 6.0.5 | browser | MIT | from metadata License field/classifier |
| readchar | 4.2.2 | browser | MIT | License field (MIT text); MIT classifier |
| rich-click | 1.9.9 | browser | MIT | License field (MIT text) |
| runs | 1.3.0 | browser | MIT |  |
| screeninfo | 0.9.0 | browser | MIT |  |
| ua-parser | 1.0.2 | browser | Apache-2.0 |  |
| ua-parser-builtins | 202610 | browser | Apache-2.0 | from metadata License field/classifier |
| wcwidth | 0.9.6 | browser | MIT | Trove MIT classifier; License field empty |
| xmod | 1.10.0 | browser | MIT |  |
| zstandard | 0.26.0 | browser | BSD-3-Clause |  |

## Optional `dev` extra

`pip install "stlhunt[dev]"` adds:

| Package | Version | Scope | License (metadata-derived) | Notes |
|---|---:|---|---|---|
| backports.zstd | 1.9.0 | dev | PSF-2.0 |  |
| click | 8.5.1 | browser, dev | BSD-3-Clause |  |
| coverage | 7.18.0 | dev | Apache-2.0 | from metadata License field/classifier |
| distlib | 0.4.5 | dev | Python-2.0.1 | License field; PSF classifier |
| filelock | 4.6.2 | dev | MIT |  |
| hatch | 1.18.2 | dev | MIT | direct dependency |
| hatchling | 1.33.0 | dev | MIT |  |
| hyperlink | 21.0.0 | dev | MIT | from metadata License field/classifier |
| iniconfig | 2.3.1 | dev | MIT |  |
| jaraco.classes | 3.4.0 | dev | MIT | Trove MIT classifier; License field empty |
| jaraco.context | 6.1.2 | dev | MIT |  |
| jaraco.functools | 4.6.0 | dev | MIT |  |
| keyring | 25.7.0 | dev | MIT |  |
| more-itertools | 11.2.1 | dev | MIT |  |
| pathspec | 1.1.1 | dev | MPL-2.0 | Trove MPL 2.0 classifier; License field empty |
| pexpect | 4.9.0 | dev | ISC | from metadata License field/classifier |
| pluggy | 1.7.0 | dev | MIT | from metadata License field/classifier |
| ptyprocess | 0.7.0 | dev | ISC | Trove ISC classifier; License field "UNKNOWN" |
| pyproject_hooks | 1.3.3 | dev | MIT |  |
| pytest | 9.2.0 | dev | MIT | direct dependency |
| pytest-cov | 7.1.0 | dev | MIT | direct dependency |
| pytest-httpx | 0.36.2 | dev | MIT | direct dependency; License field (MIT text); MIT classifier |
| python-discovery | 1.9.14 | dev | MIT |  |
| ruff | 0.17.8 | dev | MIT | direct dependency |
| tomli_w | 1.2.0 | dev | MIT | Trove MIT classifier; License field empty |
| tomlkit | 0.15.3 | dev | MIT |  |
| trove-classifiers | 2026.9.21.13 | dev | Apache-2.0 | Trove Apache classifier; License field empty |
| userpath | 1.9.2 | dev | MIT |  |
| uv | 0.14.0 | dev | MIT OR Apache-2.0 |  |
| virtualenv | 21.19.0 | dev | MIT |  |

## Fetched content and dataset catalog

The MIT license above covers stlhunt's source code and documentation, not the
third-party 3D models, CAD files, or research datasets that users download
through the search, download, or `bulk` commands. Each platform model carries
its own license (reported when available), and the curated `bulk` catalog
includes datasets with non-commercial, research-only, gated, or external/manual
terms (for example ABC Dataset, Fusion 360 Gallery, DeepCAD, MFCAD++, Text2CAD,
and CAD-1000-hours). Check `stlhunt bulk info <name>` and each upstream
license before downloading or using fetched content.
