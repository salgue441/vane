.DEFAULT_GOAL := help
.PHONY: help install format lint typecheck arch test test-unit test-ollama check clean up down logs ps nuke data
.PHONY: help install format lint lint-sql typecheck arch test test-unit check clean up down logs ps nuke data dbt-build dbt-test dbt-docs

COMPOSE = docker compose --env-file .env -f infra/compose.yaml --profile core

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

install: ## Install all workspace packages and dev tools
	uv sync --all-packages

format: ## Format and auto-fix
	uv run ruff format .
	uv run ruff check --fix .

lint: lint-sql ## Lint and check formatting
	uv run ruff format --check .
	uv run ruff check .

lint-sql: ## Lint the dbt models and tests with sqlfluff (dbt templater)
	@mkdir -p var/lint
	cd warehouse && VANE_BRONZE_ROOT=$(CURDIR)/var/lint/bronze VANE_WORK_DB=$(CURDIR)/var/lint/lint.duckdb uv run sqlfluff lint models tests

typecheck: ## Static type check (strict)
	uv run mypy packages/*/src services/*/src
	@for tests in packages/*/tests services/*/tests tests warehouse/tests_py; do \
		echo "mypy $$tests"; uv run mypy $$tests || exit 1; \
	done

arch: ## Enforce layer dependency rules
	uv run lint-imports

test: ## Run all tests with the coverage gate
	uv run pytest --cov --cov-report=term-missing --cov-report=xml

test-unit: ## Run fast tests only
	uv run pytest -m "not integration and not ollama"

test-ollama: ## Run the tests that need a local Ollama runtime (skip if absent)
	uv run pytest -m ollama --no-cov -v

check: lint typecheck arch test ## Everything CI runs

up: .env ## Start the core stack and wait until it is healthy
	$(COMPOSE) up -d --wait

down: .env ## Stop the core stack, keeping data
	$(COMPOSE) down

logs: .env ## Follow logs of the core stack
	$(COMPOSE) logs -f --tail 100

ps: .env ## Show the state of the core stack
	$(COMPOSE) ps -a

nuke: .env ## Stop the core stack and delete its volumes
	$(COMPOSE) down -v --remove-orphans

.env:
	cp .env.example .env

DBT = set -a; [ -f .env ] && . ./.env; set +a; mkdir -p var/work var/dbt; uv run dbt
DBT_ARGS = --project-dir warehouse --profiles-dir warehouse --target-path $(CURDIR)/var/dbt/target --log-path $(CURDIR)/var/dbt/logs

dbt-build: ## Build Silver and Gold and run every dbt test (Bronze from VANE_BRONZE_ROOT or s3://VANE_S3_BUCKET)
	$(DBT) build $(DBT_ARGS)

dbt-test: ## Run the dbt tests on the models built by dbt-build
	$(DBT) test $(DBT_ARGS)

dbt-docs: ## Generate the dbt documentation and manifest
	$(DBT) docs generate $(DBT_ARGS)

data: ## Download the Jolpica CSV dump into VANE_DATA_DIR (default data/)
	uv run vane-replayer fetch

clean: ## Remove caches and build output
	rm -rf .mypy_cache .ruff_cache .pytest_cache .hypothesis .coverage coverage.xml htmlcov dist
