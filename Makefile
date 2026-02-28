# Safe Route Vancouver — common tasks.
#
# `make bootstrap` is the one command that takes a fresh clone to a running
# app: it installs everything and builds every data layer in dependency order.
# Everything else assumes that has been run at least once.

.DEFAULT_GOAL := help
.PHONY: help install data bootstrap api web dev test test-py test-web lint format check clean validate

PY := uv run

help:  ## Show this help
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
		| awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install:  ## Install Python and Node dependencies
	uv sync --all-groups
	cd web && npm install

data:  ## Build every data layer (downloads ~200 MB on first run, takes a while)
	# Census FIRST: ingest.crime reads the population denominator and silently
	# falls back to raw-count ranking if it is missing, which is a different
	# (and worse) crime layer. Order matters here.
	$(PY) python -m ingest.census
	$(PY) python -m ingest.crime --download --render
	$(PY) python -m ingest.network
	$(PY) python -m ingest.collisions
	$(PY) python -m ingest.lighting --download
	$(PY) python -m ingest.venues
	$(PY) python -m ingest.transit --download

bootstrap: install data  ## Fresh clone -> ready to run
	@echo
	@echo "Ready. Run 'make dev' (or 'make api' and 'make web' in two shells)."

api:  ## Run the FastAPI backend on :8000
	$(PY) uvicorn api.main:app --port 8000 --reload

web:  ## Run the Vite dev server on :5173
	cd web && npm run dev

dev:  ## Run backend and frontend together
	@$(MAKE) -j2 api web

test: test-py test-web  ## Run all tests

test-py:  ## Run the Python test suite
	$(PY) pytest

test-web:  ## Run the frontend test suite
	cd web && npm test

lint:  ## Lint both codebases
	$(PY) ruff check .
	$(PY) ruff format --check .
	cd web && npm run lint

format:  ## Auto-format Python
	$(PY) ruff check --fix .
	$(PY) ruff format .

check: lint test  ## What CI runs

validate:  ## Re-run the collision backtest (needs the raw VPD archive)
	$(PY) python -m analysis.backtest_collisions

clean:  ## Remove build output and caches (keeps downloaded data)
	rm -rf web/dist .pytest_cache .ruff_cache
	find . -name __pycache__ -type d -prune -exec rm -rf {} +
