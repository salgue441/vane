.DEFAULT_GOAL := help
.PHONY: help install format lint typecheck arch test test-unit check clean

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## Install all workspace packages and dev tools
	uv sync --all-packages

format: ## Format and auto-fix
	uv run ruff format .
	uv run ruff check --fix .

lint: ## Lint and check formatting
	uv run ruff format --check .
	uv run ruff check .

typecheck: ## Static type check (strict)
	uv run mypy

arch: ## Enforce layer dependency rules
	uv run lint-imports

test: ## Run all tests with the coverage gate
	uv run pytest --cov --cov-report=term-missing --cov-report=xml

test-unit: ## Run fast tests only
	uv run pytest -m "not integration and not ollama"

check: lint typecheck arch test ## Everything CI runs

clean: ## Remove caches and build output
	rm -rf .mypy_cache .ruff_cache .pytest_cache .hypothesis .coverage coverage.xml htmlcov dist
