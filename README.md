<div align="center">

# Vane

**Live lakehouse and governed analytics agent over Formula 1 data.**

[![CI](https://github.com/salgue441/vane/actions/workflows/ci.yml/badge.svg)](https://github.com/salgue441/vane/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![Ruff](https://img.shields.io/badge/lint-ruff-261230)
![mypy: strict](https://img.shields.io/badge/mypy-strict-2a6db2)
![Coverage gate 95%](https://img.shields.io/badge/coverage%20gate-95%25-brightgreen)

</div>

## What it is

Vane replays real Formula 1 data as if it were a live operational workload,
streams the changes through CDC into a governed lakehouse with versioned data
contracts, and answers questions about it through a guarded Text-to-SQL agent.
The agent is measured by an evaluation harness rather than by demos.

**Status: Phase 1 (data spine) is complete.** `make up` replays Formula 1 data
through Postgres, Debezium, Redpanda and the contract consumer into Bronze
Parquet, and dbt turns it into a published Gold snapshot. An end-to-end test
runs that whole path. The agent is not usable yet. See the [roadmap](#status).

## Why it is interesting

- **Publish on green.** The pipeline runner builds a Gold DuckDB snapshot and
  publishes it only when the build and checks pass. The agent reads immutable
  snapshots, never a half-built one, and a health file records every attempt.
- **Contracts and a dead-letter queue.** Events are validated against versioned
  contracts. Invalid ones go to a DLQ with a reason instead of blocking the
  stream. Replaying them is planned for Phase 2.
- **Classical models before language models.** Retrieval uses BM25 and anomaly
  detection uses scikit-learn. A language model is used only where it earns it.
- **Provider-agnostic model ports.** The agent depends on a model port, with
  planned Ollama, Anthropic and OpenAI-compatible adapters and a scripted model
  for deterministic tests.
- **Hot-reloadable settings.** Services pick up a changed YAML file without a
  restart. Invalid edits are rejected and the last good snapshot stays in force.
- **Value-level evals.** The harness checks the values the agent returns
  against a frozen snapshot, not only that the SQL parses.

## Architecture

```mermaid
flowchart LR
    SRC[(Jolpica dump<br/>OpenF1 cache)] --> REP[replayer]
    REP --> PG[(Postgres)]
    REP -->|telemetry| RP
    PG -->|WAL| DBZ[Debezium Server]
    DBZ --> RP[Redpanda]
    RP --> CC[contract-consumer]
    CC -->|valid| BR[(object store bronze/)]
    CC -->|invalid| DLQ[(DLQ topic + bronze/dlq/)]
    BR --> RUN[pipeline-runner<br/>dbt build, score, publish]
    DLQ --> RUN
    RUN -->|green only| SNAP[(gold snapshot .duckdb)]
    RUN -->|every attempt| HEALTH[health.json]
    RUN --> MAN[manifest.json]
    SNAP --> AG[analytics-agent]
    HEALTH --> AG
    MAN --> AG
    SNAP -.frozen copy.-> EV[eval harness]
    EV --> AG
```

Three zones, each with one direction of data flow: operational (the replayer
alone writes to Postgres), lakehouse (validate, land as Bronze, transform to
Silver and Gold, publish a snapshot) and inference (the agent reads a snapshot,
read-only).

## Status

| Phase | Scope | Status |
|---|---|---|
| 0 Foundation | Workspace, tooling, CI, `vane-config`, `vane-contracts` | Done |
| 1 Data spine | Postgres, replayer, Debezium, Redpanda, consumer, Bronze, Silver, first marts, publish | Done |
| 2 Contracts, ops and telemetry | Strict contracts, DLQ and replay, chaos modes, OpenF1 telemetry, anomaly detectors, health scores | Planned |
| 3 Agent | Model layer, graph, SQL guard, sandbox, reflection, clarification, API and CLI | Planned |
| 4 Eval and polish | Golden dataset, harness, multi-model benchmark, demos | Planned |

## Stack

| Area | Choice |
|---|---|
| Language and tooling | Python 3.13, `uv` workspace |
| Source database and CDC | PostgreSQL 17, Debezium Server (no Kafka Connect) |
| Broker and object storage | Redpanda, SeaweedFS (S3 API) |
| Contracts and settings | Pydantic v2, `pydantic-settings`, `watchfiles` |
| Warehouse | Parquet (PyArrow), dbt Core, `dbt-duckdb`, DuckDB |
| Agent | LangGraph, `sqlglot`, FastAPI |
| Retrieval and classical models | `rank-bm25`, scikit-learn |
| Local model runtime | Ollama |
| Tests | `pytest`, `testcontainers`, `hypothesis` |
| Observability | Prometheus, Grafana, `structlog` |

The data pipeline uses everything down to the warehouse row, plus the test
tools. The agent, retrieval and observability rows arrive with their phases.

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/), `make` and, to run the
stack, Docker with the Compose plugin. uv installs Python 3.13 on demand. The
containers are limited to about 5.5 GB of memory in total.

```sh
git clone https://github.com/salgue441/vane.git
cd vane
make install   # sync all workspace packages and dev tools
make check     # lint, typecheck, arch, test
```

The fastest way to see the pipeline work is the one-weekend fixture committed
with the replayer, which needs no download:

```sh
make up FIXTURE=1      # build images, start the stack, wait until healthy
make replay-status     # replay progress, row counts, current snapshot
make down              # stop, keeping data; `make nuke` also deletes volumes
```

To replay the full history:

```sh
make data              # download the Jolpica CSV dump into data/ (once)
make up                # backfill past seasons, then replay the live season
```

To keep the dump somewhere else, download it with
`VANE_DATA_DIR=/path/to/data make data` and start with
`make up DATA_DIR=/path/to/data`. `make up` refuses to start when there is no
dump and `FIXTURE` is not set. Run `make nuke` before switching between the
fixture and the full dump, because the replay resumes from where it stopped.

The runner publishes a Gold snapshot to `var/snapshots/` every minute:
`CURRENT` names the latest one (`gold-<run_id>.duckdb`) and `health.json`
records the outcome of the last attempt and the dead-letter counts. A snapshot
taken while the backfill is still running holds only the data landed so far.

If the Compose network's default subnet (`VANE_SUBNET`, `10.213.0.0/24`) is
taken on your host, set another in `.env` (the first `make up` creates it from
`.env.example`).

`make e2e` runs the end-to-end smoke test: it builds the images, starts an
isolated copy of the stack on the fixture, waits for a published snapshot and
checks the race winner against the fixture files. It takes a few minutes and
removes its containers and volumes afterwards.

| Target | What it does |
|---|---|
| `make install` | Install all workspace packages and dev tools |
| `make format` | Format and auto-fix |
| `make lint` | Lint and check formatting, SQL included |
| `make typecheck` | Static type check (strict) |
| `make arch` | Enforce layer dependency rules |
| `make test` | Run all tests except end-to-end, with the coverage gate |
| `make test-unit` | Run fast tests only |
| `make check` | Lint, typecheck, arch and test |
| `make e2e` | Run the end-to-end smoke test |
| `make data` | Download the Jolpica CSV dump |
| `make build` | Build the service images |
| `make up` / `make down` | Start the stack and wait for health / stop it |
| `make replay-status` | Show replay progress and the current snapshot |
| `make nuke` | Stop the stack and delete its volumes |
| `make dbt-build` | Build and test the warehouse outside the runner |
| `make clean` | Remove caches and build output |

## Hot-reloadable settings

`vane-config` loads a validated, immutable settings snapshot and swaps it when
the file changes. A reload that fails validation is rejected and the previous
snapshot keeps serving.

```python
from pathlib import Path

from vane_config.adapters.watcher import start_watching
from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore


class ReplayerSettings(Settings):
    speed: float = 1.0


path = Path("config/replayer.yaml")
store = SettingsStore(ReplayerSettings, YamlFileSource(path))
store.subscribe(lambda old, new: print(f"speed {old.speed} -> {new.speed}"))
watcher = start_watching(store, path)

settings = store.current()  # pin one snapshot for this unit of work
```

Pinning `store.current()` once per batch or request means a reload mid-way
never gives that unit of work a mix of old and new values.

## Hot reload in a running stack

`config/` is mounted read-only into the replayer, consumer and runner
containers, which poll it for changes. Edit a file on the host and the running
service applies it without a restart:

```sh
make up FIXTURE=1
sed -i 's/^speed: .*/speed: 200000.0/' config/replayer.yaml   # replay faster, live
```

A change that fails validation is rejected and the previous settings stay in
force. Settings marked as restart-only in each file (for example
`live_season`) need `docker compose restart <service>`.

## Repository layout

```text
vane/
├── packages/
│   ├── vane-config/       # settings snapshots and hot reload
│   ├── vane-contracts/    # versioned event contracts
│   └── vane-models/       # model ports, adapters and registry
├── services/
│   ├── replayer/          # replays Jolpica data into Postgres
│   ├── contract-consumer/ # validates CDC events, writes Bronze Parquet
│   ├── pipeline-runner/   # dbt build and snapshot publish
│   └── analytics-agent/   # (planned)
├── config/                # per-service YAML settings, hot reloaded
├── warehouse/             # dbt project: Silver and Gold models and their tests
├── evals/                 # eval harness and golden dataset (planned)
├── infra/                 # Compose, Dockerfile, Postgres and Debezium setup
├── tests/                 # integration and end-to-end tests of the stack
├── .github/               # CI and release workflows
├── Makefile
└── pyproject.toml         # uv workspace root
```

Each package and service uses the same layers: `domain` (pure logic),
`ports` (Protocols), `adapters` (I/O implementations), `app` (use cases) and a
`main.py` composition root.

## Engineering practices

- **Test-first.** A failing test precedes each behaviour. Unit tests use
  in-memory fakes of ports; adapters get integration tests.
- **Coverage gate.** Builds fail below 95% coverage, with branch coverage on.
- **Strict typing.** `mypy --strict` and a broad `ruff` rule set run in
  pre-commit and CI.
- **Layered architecture.** `domain` and `ports` never import `adapters`;
  adapters implement ports; only the composition root knows concrete classes.
  import-linter enforces this in CI.
- **Conventional Commits.** Small, single-purpose commits, checked by a
  commit-msg hook. Releases are cut from `v*` tags.

## Data and licensing

The code is released under the [MIT License](LICENSE). The data is licensed
separately.

- Historical data comes from the [Jolpica-F1](https://github.com/jolpica/jolpica-f1)
  database dump, licensed CC BY-NC-SA 4.0 (non-commercial).
- Telemetry and related data come from the [OpenF1](https://openf1.org) API,
  which publishes no explicit data licence.
- Raw source data is never committed. `make data` downloads it into a
  git-ignored cache. The one exception is a small fixture extract of a single
  race weekend, committed under the replayer's tests with its licence notice.

Vane is an unofficial project and is not affiliated with Formula 1. F1 and
related marks are trademarks of Formula One Licensing B.V.
