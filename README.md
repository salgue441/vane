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

**Status: Phase 0 (foundation).** The workspace, tooling, CI and the
`vane-config` package exist. The pipeline, warehouse and agent described below
are the design, not shipped features. See the [roadmap](#status).

## Why it is interesting

- **Publish on green.** The pipeline runner builds a Gold DuckDB snapshot and
  publishes it only when the build and checks pass. The agent reads immutable
  snapshots, never a half-built one, and a health file records every attempt.
- **Contracts and a dead-letter queue.** Events are validated against versioned
  contracts. Invalid ones go to a DLQ with a reason instead of blocking the
  stream, and can be replayed once the cause is fixed.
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
    CC -->|valid| BR[(MinIO bronze/)]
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
| 0 Foundation | Workspace, tooling, CI, `vane-config`, `vane-contracts` skeleton | In progress |
| 1 Data spine | Postgres, replayer, Debezium, Redpanda, consumer, Bronze, Silver, first marts, publish | Planned |
| 2 Contracts, ops and telemetry | Strict contracts, DLQ and replay, chaos modes, OpenF1 telemetry, anomaly detectors, health scores | Planned |
| 3 Agent | Model layer, graph, SQL guard, sandbox, reflection, clarification, API and CLI | Planned |
| 4 Eval and polish | Golden dataset, harness, multi-model benchmark, demos | Planned |

## Stack

| Area | Choice |
|---|---|
| Language and tooling | Python 3.13, `uv` workspace |
| Source database and CDC | PostgreSQL 17, Debezium Server |
| Broker and object storage | Redpanda, MinIO |
| Contracts and settings | Pydantic v2, `pydantic-settings`, `watchfiles` |
| Warehouse | Parquet (PyArrow), dbt Core, `dbt-duckdb`, DuckDB |
| Agent | LangGraph, `sqlglot`, FastAPI |
| Retrieval and classical models | `rank-bm25`, scikit-learn |
| Local model runtime | Ollama |
| Tests | `pytest`, `testcontainers`, `hypothesis` |
| Observability | Prometheus, Grafana, `structlog` |

Only the Python tooling and the Pydantic and `watchfiles` pieces are in use
today; the rest arrives with its phase.

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/) and `make`. uv installs
Python 3.13 on demand.

```sh
git clone https://github.com/salgue441/vane.git
cd vane
make install   # sync all workspace packages and dev tools
make check     # lint, typecheck, arch, test: what CI runs
```

| Target | What it does |
|---|---|
| `make install` | Install all workspace packages and dev tools |
| `make format` | Format and auto-fix |
| `make lint` | Lint and check formatting |
| `make typecheck` | Static type check (strict) |
| `make arch` | Enforce layer dependency rules |
| `make test` | Run all tests with the coverage gate |
| `make test-unit` | Run fast tests only |
| `make check` | Everything CI runs |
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

## Repository layout

```text
vane/
├── packages/
│   ├── vane-config/       # settings snapshots and hot reload
│   ├── vane-contracts/    # versioned event contracts (skeleton)
│   └── vane-models/       # model ports and adapters (planned)
├── services/              # replayer, contract-consumer, pipeline-runner,
│                          # analytics-agent (planned)
├── warehouse/             # dbt project (planned)
├── evals/                 # eval harness and golden dataset (planned)
├── infra/                 # Compose, Postgres, Debezium setup (planned)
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
- Raw source data is never committed. A planned `make data` target downloads
  it into a git-ignored cache.

Vane is an unofficial project and is not affiliated with Formula 1. F1 and
related marks are trademarks of Formula One Licensing B.V.
