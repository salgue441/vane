.DEFAULT_GOAL := help
.PHONY: help install format lint lint-sql typecheck arch test test-unit test-ollama e2e check clean build up down logs ps nuke data dlq-replay replay-status check-data dbt-build dbt-test dbt-docs agent ask telemetry eval eval-snapshot eval-selftest

COMPOSE = docker compose --env-file .env -f infra/compose.yaml --profile core
# Stopping and inspecting cover every profile, so nothing is left running.
COMPOSE_ALL = $(COMPOSE) --profile observability --profile agent

# `make up FIXTURE=1` replays the committed fixture weekend instead of the
# downloaded dump. The runner container runs as the host user so the snapshot
# directory is shared without permission surprises.
SNAPSHOT_DIR ?= var/snapshots
DATA_DIR ?= data
export VANE_DATA_HOST_DIR := $(abspath $(DATA_DIR))
export VANE_SNAPSHOT_HOST_DIR := $(abspath $(SNAPSHOT_DIR))
AGENT_STATE_DIR ?= var/agent
export VANE_AGENT_STATE_HOST_DIR := $(abspath $(AGENT_STATE_DIR))
export VANE_UID := $(shell id -u)
export VANE_GID := $(shell id -g)
ifneq ($(FIXTURE),)
export VANE_REPLAYER_DUMP_DIR := /fixture
endif

help: ## Show available targets
	@grep -E '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}'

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

test: ## Run all tests except end-to-end, with the coverage gate
	uv run pytest -m "not e2e" --cov --cov-report=term-missing --cov-report=xml

test-unit: ## Run fast tests only
	uv run pytest -m "not integration and not ollama and not e2e"

test-ollama: ## Run the tests that need a local Ollama runtime (skip if absent)
	uv run pytest -m ollama --no-cov -v

e2e: ## Build the whole stack, replay the fixture weekend and check the Gold snapshot
	uv run pytest -m e2e tests/e2e --no-cov -v --durations=0

check: lint typecheck arch test ## Everything CI runs except e2e

check-data:
	@if [ -z "$(FIXTURE)" ] && ! grep -qs '^VANE_REPLAYER_DUMP_DIR=.' .env \
	    && ! ls $(DATA_DIR)/jolpica/*/formula_one_round.csv >/dev/null 2>&1; then \
		echo "make up: no dump under $(DATA_DIR)/jolpica. Run 'make data' first, or 'make up FIXTURE=1' to replay the committed fixture weekend." >&2; \
		exit 1; \
	fi

build: .env ## Build the service images
	$(COMPOSE) build

up: .env check-data ## Build and start the stack until healthy (FIXTURE=1: fixture data; OBSERVABILITY=1: Prometheus, Grafana)
	mkdir -p $(SNAPSHOT_DIR)
	$(COMPOSE) $(if $(OBSERVABILITY),--profile observability) up -d --build --wait --wait-timeout 600

dlq-replay: .env ## Land the dead letters that pass now (ARGS="--drop-column TABLE.COLUMN")
	$(COMPOSE) exec -T contract-consumer vane-consumer dlq-replay $(ARGS)

agent: .env check-data ## Start the stack and the analytics agent (needs Ollama; FIXTURE=1: fixture data)
	mkdir -p $(SNAPSHOT_DIR) $(AGENT_STATE_DIR)
	$(COMPOSE) --profile agent up -d --build --wait --wait-timeout 600

ask: ## Ask the running agent a question: make ask Q="Who won?"
	@set -a; [ -f .env ] && . ./.env; set +a; uv run vane-agent ask "$$Q"

replay-status: .env ## Show replay progress, row counts and the current snapshot
	@COMPOSE="$(COMPOSE)" SNAPSHOT_DIR="$(SNAPSHOT_DIR)" infra/scripts/replay-status.sh

down: .env ## Stop the stack, keeping data
	$(COMPOSE_ALL) down

logs: .env ## Follow logs of the core stack
	$(COMPOSE_ALL) logs -f --tail 100

ps: .env ## Show the state of the core stack
	$(COMPOSE_ALL) ps -a

nuke: .env ## Stop the stack and delete its volumes
	$(COMPOSE_ALL) down -v --remove-orphans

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

telemetry: ## Download OpenF1 data for the races in config/replayer.yaml (needs `make data`)
	uv run vane-replayer fetch-telemetry

# The benchmark reads a snapshot of the full dump: the newest one under
# $(DATA_DIR)/jolpica, or EVAL_DUMP=/path/to/csvs.
EVAL_DUMP ?= $(shell ls -td $(DATA_DIR)/jolpica/*/ 2>/dev/null | head -1)

eval-snapshot: ## Build the frozen eval snapshot and check the golden cases against it
	@test -n "$(EVAL_DUMP)" || { echo "make eval: no dump. Run 'make data' first, or set EVAL_DUMP." >&2; exit 1; }
	uv run vane-eval snapshot --dump $(EVAL_DUMP)
	uv run vane-eval verify

eval: eval-snapshot ## Benchmark the agent (MODELS="a b": Ollama models; default: the configured one)
ifeq ($(MODELS),)
	uv run vane-eval run $(ARGS)
else
	for model in $(MODELS); do uv run vane-eval run --model $$model $(ARGS) || exit 1; done
endif

eval-selftest: ## Test the eval harness with a scripted model on the fixture weekend
	uv run vane-eval selftest

clean: ## Remove caches and build output
	rm -rf .mypy_cache .ruff_cache .pytest_cache .hypothesis .coverage coverage.xml htmlcov dist
