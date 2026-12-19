# Contributing to stlhunt

Contributions are welcome — bug reports, new source adapters, dataset catalog
entries, documentation, and test improvements.

## Development setup

```bash
git clone https://github.com/roboalchemist/stlhunt.git
cd stlhunt
python -m venv .venv
source .venv/bin/activate
make build          # pip install -e ".[dev]"
make test-unit      # fast unit tests
make test           # full test suite
make lint           # ruff check + format check
```

Tests use `pytest-httpx` mocks and do not require live API keys. Keep network
failures isolated per source/file so one unavailable platform does not abort a
multi-source operation.

## Pull requests

1. Fork the repository and create a feature branch.
2. Keep changes focused and add/update tests for behavior changes.
3. Run `make test-unit` and `make lint` before opening a PR.
4. Describe the motivation, behavior change, and verification in the PR body.

## Source adapters and bulk datasets

- New search sources live under `src/stlhunt/sources/` and should follow the
  `Source` base class, use the shared `HTTPClient` (`curl_cffi` browser
  impersonation), and declare a natural `default_page_size`.
- Bulk catalog additions live in `src/stlhunt/bulk.py` with accurate URL,
  license, formats, and access notes.
- Never commit API keys, cookies, session state, or personal credentials.

## Reporting security issues

Please do **not** open a public issue for security vulnerabilities. See
[SECURITY.md](SECURITY.md).
