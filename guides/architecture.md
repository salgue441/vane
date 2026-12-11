# Architecture and engineering

[Back to the README](../README.md)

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
    SRC -.Jolpica dump only.-> EVB[eval snapshot builder<br/>backfill, Bronze, dbt, publish]
    EVB --> FROZEN[(frozen eval snapshot)]
    FROZEN --> EV[eval harness]
    EV -->|runs its own agent| AG
```

Three zones, each with one direction of data flow: operational (the replayer
alone writes to Postgres), lakehouse (validate, land as Bronze, transform to
Silver and Gold, publish a snapshot) and inference (the agent reads a snapshot,
read-only). The eval harness does not copy what the stack published: it builds
its own snapshot from the Jolpica dump with the same code, and runs the agent on
it.

## Stack

| Area | Choice |
|---|---|
| Language and tooling | Python 3.13, `uv` workspace |
| Source database and CDC | PostgreSQL 17, Debezium Server (no Kafka Connect) |
| Broker and object storage | Redpanda, SeaweedFS (S3 API) |
| Contracts and settings | Pydantic v2, PyYAML, `watchfiles` |
| Warehouse | Parquet (PyArrow), dbt Core, `dbt-duckdb`, DuckDB |
| Agent | LangGraph, `sqlglot`, FastAPI |
| Retrieval and classical models | BM25 (implemented in the agent) with embeddings, scikit-learn |
| Models | Ollama (local); Anthropic and OpenAI-compatible adapters |
| Tests | `pytest`, `testcontainers`, `hypothesis` |
| Observability | Prometheus, Grafana |

## Repository layout

```text
vane/
├── packages/
│   ├── vane-config/       # settings snapshots and hot reload
│   ├── vane-contracts/    # versioned event contracts
│   ├── vane-models/       # model ports, adapters and registry
│   ├── vane-snapshots/    # how readers find the published snapshot
│   └── vane-evals/        # eval harness of the agent
├── services/
│   ├── replayer/          # replays Jolpica data into Postgres
│   ├── contract-consumer/ # validates CDC events, writes Bronze Parquet
│   ├── pipeline-runner/   # dbt build and snapshot publish
│   └── analytics-agent/   # guarded Text-to-SQL over the snapshot
├── config/                # per-service YAML settings, hot reloaded
├── warehouse/             # dbt project: Silver and Gold models and their tests
├── evals/                 # golden dataset the agent is measured on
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
- **Layered architecture.** `domain` imports neither `ports`, `app` nor
  `adapters`; `ports` and `app` never import `adapters`; adapters implement
  ports; only the composition root wires concrete classes.
  import-linter enforces this in CI.
- **Conventional Commits.** Small, single-purpose commits, checked by a
  commit-msg hook. Releases are cut from `v*` tags.

## Status

| Phase | Scope | Status |
|---|---|---|
| 0 Foundation | Workspace, tooling, CI, `vane-config`, `vane-contracts` | Done |
| 1 Data spine | Postgres, replayer, Debezium, Redpanda, consumer, Bronze, Silver, first marts, publish | Done |
| 2 Contracts, ops and telemetry | Strict contracts, DLQ and replay, chaos modes, anomaly detectors, health scores, metrics, OpenF1 telemetry | Done |
| 3 Agent | Model layer, graph, SQL guard, sandbox, reflection, clarification, API and CLI | Done |
| 4 Eval and polish | Golden dataset, harness, multi-model benchmark, demos | Done except demos |

## Known limitations

- **No replication-slot lag alerting.** If Debezium stops reading, Postgres
  keeps WAL for its slot up to 2 GB and then invalidates it. Nothing warns
  before or when that happens.
- **Logs are plain text,** not structured JSON.
- **No model-written summary.** An answer is a template around the rows and the
  SQL; the language model only writes and repairs queries.
- **Telemetry marts are not incremental.** `mart_stints` and
  `mart_telemetry_laps` are rebuilt in full on every cycle, like every other
  model.
- **Small local models get SQL wrong often.** The default model returns the
  right rows for 38 of the 54 benchmark questions that have a reference query,
  and `gemma3:4b` for 20. See [where it still fails](benchmark.md#where-it-still-fails).
