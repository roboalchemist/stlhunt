.PHONY: build deps install test test-smoke test-unit test-integration test-all lint lint-fix fmt check docs docs-gen docs-config help clean release test-proxy

PYTHON ?= python3
STLHUNT_ENV = PYTHONPATH=src

# Install package and development dependencies in editable mode
deps:
	$(PYTHON) -m pip install -e ".[dev]"

# Alias for build (installs the stlhunt console script)
build: deps
install: build

# Smoke tests: no API key and no network required
test-smoke:
	PYTHON=$(PYTHON) ./scripts/smoke_test.sh

# Default test target: fast smoke tests (matches CLI standards)
test: test-smoke

# Unit tests with >=90% coverage target (configured in pyproject.toml)
test-unit:
	$(STLHUNT_ENV) $(PYTHON) -m pytest tests/unit -v --cov=stlhunt --cov-report=term-missing

# Integration tests (subprocess; live public API checks; set READONLY=1 for read-only)
test-integration:
	$(STLHUNT_ENV) $(PYTHON) -m pytest tests/integration -v --timeout=120

# Full unit + integration suite
test-all: test-unit test-integration

# Lint: ruff check + format check
lint:
	ruff check src tests tools
	ruff format --check src tests tools

# Fix lint and formatting issues
lint-fix:
	ruff check --fix src tests tools
	ruff format src tests tools

fmt: lint-fix

# Verification bundle (format check + smoke + unit)
check: lint test-smoke test-unit

# Print CLI documentation (README)
docs:
	$(STLHUNT_ENV) $(PYTHON) -m stlhunt docs

# Generate markdown command reference from the Click command tree
docs-gen:
	$(STLHUNT_ENV) $(PYTHON) scripts/gen_cli_docs.py

# Show docs/config.md
docs-config:
	@cat docs/config.md

# Remove build artifacts and caches
clean:
	rm -rf .venv dist build __pycache__ .pytest_cache .ruff_cache .coverage htmlcov
	find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	find . -type f -name "*.pyc" -delete 2>/dev/null || true
	find . -type d -name "*.egg-info" -exec rm -rf {} + 2>/dev/null || true

# Create a new release tag and push (triggers bump-tap CI workflow)
# Usage: make release VERSION=x.y.z
release:
	@test -n "$(VERSION)" || (echo "Usage: make release VERSION=x.y.z" && exit 1)
	@sed -i '' 's/^version = .*/version = "$(VERSION)"/' pyproject.toml
	@sed -i '' 's/__version__ = .*/__version__ = "$(VERSION)"/' src/stlhunt/__init__.py
	@sed -i '' 's/version ".*"/version "$(VERSION)"/' docs/brew-formula.rb
	@sed -i '' 's/tag:      "v.*"/tag:      "v$(VERSION)"/' docs/brew-formula.rb
	git add pyproject.toml src/stlhunt/__init__.py docs/brew-formula.rb
	git commit -m "chore: bump version to $(VERSION)"
	git tag -a "v$(VERSION)" -m "Release v$(VERSION)"
	git push origin main "v$(VERSION)"

test-proxy:
	@$(STLHUNT_ENV) $(PYTHON) -c "from stlhunt.config import get_config; cfg = get_config(); url = cfg.get_proxy_url(); print(f'Proxy URL: {url}')"

help:
	@echo "stlhunt Makefile targets:"
	@echo "  build / deps / install  Install package + dev deps (editable)"
	@echo "  test / test-smoke       No-key, no-network CLI smoke tests"
	@echo "  test-unit               Unit tests with >=90% coverage"
	@echo "  test-integration        Subprocess integration tests (live public checks)"
	@echo "  test-all                Unit + integration"
	@echo "  lint / fmt / lint-fix   Ruff checks and formatting"
	@echo "  check                   Lint + smoke + coverage unit tests"
	@echo "  docs / docs-gen         Print README or generate docs/cli-reference.md"
	@echo "  docs-config             Show docs/config.md"
	@echo "  clean                   Remove caches/build artifacts"
	@echo "  release VERSION=x.y.z   Bump version, tag, and push"
