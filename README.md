<div align="center">

<img src="assets/banner.svg" alt="Vane: live lakehouse and governed analytics agent over Formula 1 data" width="100%">

<br>

[![CI](https://github.com/salgue441/vane/actions/workflows/ci.yml/badge.svg)](https://github.com/salgue441/vane/actions/workflows/ci.yml)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue)
![mypy: strict](https://img.shields.io/badge/mypy-strict-2a6db2)
![Coverage gate 95%](https://img.shields.io/badge/coverage%20gate-95%25-brightgreen)
![License: MIT](https://img.shields.io/badge/license-MIT-green)

**[Quickstart](#quickstart)** ·
**[How it works](#how-it-works)** ·
**[Benchmark](#how-good-is-it)** ·
**[Guides](#guides)**

</div>

Vane replays real Formula 1 history as if it were happening now, streams every
change into a lakehouse that refuses bad data, and lets you ask questions about
it in plain English.

```console
$ make ask Q="Who won the Grand Prix, and for which team?"
1 row.

| driver_name    | team_name |
|----------------|-----------|
| Max Verstappen | Red Bull  |

SQL:
SELECT dim_drivers.full_name AS driver_name, dim_teams.team_name FROM mart_race_results ...

route: answer, attempts: 2
```

<sub>A real run on a local 7B model (SQL shortened). Its first query named a column that does not exist; the error went back to the model, which fixed it.</sub>

## Highlights

<table>
<tr>
<td width="50%" valign="top">

### Real change data capture
Postgres to Debezium to Redpanda to Parquet. The full history, about
700,000 rows, backfills in under a minute.

</td>
<td width="50%" valign="top">

### Bad data stays out
Versioned contracts send broken events to a dead-letter queue with a reason.
Replay them once they pass.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Publish on green
A snapshot goes live only if every dbt test passes. Readers never see a
half-built or failing one.

</td>
<td width="50%" valign="top">

### A guarded agent
Generated SQL is parsed against an allow-list, then run in an isolated,
memory-capped, read-only process.

</td>
</tr>
<tr>
<td width="50%" valign="top">

### Break it on purpose
Inject zero lap times, duplicate laps or schema drift into a running system and
watch it cope.

</td>
<td width="50%" valign="top">

### Measured, not demoed
76 golden questions scored on the values returned, with a third held out.

</td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
    subgraph Source
        R[Replayer] --> PG[(Postgres)]
    end
    subgraph Stream
        PG -->|CDC| D[Debezium] --> K[Redpanda]
        K --> C{Contracts}
    end
    subgraph Lakehouse
        C -->|valid| B[(Bronze)] --> DBT[dbt + DuckDB] -->|tests pass| G[(Gold snapshot)]
        C -->|invalid| Q[(Dead letters)]
    end
    subgraph Ask
        G --> A[LangGraph agent] --> U((You))
    end
```

The agent works with local models through Ollama, or with Anthropic and any
OpenAI-compatible API. Settings, models included, reload without a restart.

## Quickstart

You need [uv](https://docs.astral.sh/uv/), `make` and Docker with Compose
(about 6 GB of memory).

```sh
git clone https://github.com/salgue441/vane.git && cd vane
make install
make up FIXTURE=1        # whole pipeline on one race weekend, no download
make replay-status       # watch the data arrive
```

To ask questions, add [Ollama](https://ollama.com), listening where a container
can reach it (`OLLAMA_HOST=0.0.0.0`):

```sh
ollama pull qwen2.5-coder:7b && ollama pull nomic-embed-text
make agent FIXTURE=1
make ask Q="Who won the Grand Prix?"
```

`make down` stops everything. For the full history and optional telemetry, see
[Getting started](guides/getting-started.md).

## How good is it?

Honest numbers from two models running on a 6 GB laptop GPU:

| Model | All 76 questions | 26 held-out questions |
|---|---|---|
| `qwen2.5-coder:7b` (default) | **74%** | 17 / 26 |
| `gemma3:4b` | 50% | 12 / 26 |

It is good at knowing when to ask back or refuse, and weaker at writing SQL:
the default model returns the right rows for 38 of 54 queries. Read the SQL that
comes with each answer. The [benchmark guide](guides/benchmark.md) shows where
it fails and how to reproduce every number.

## Built with

| | |
|---|---|
| **Data** | PostgreSQL · Debezium · Redpanda · SeaweedFS · Parquet · dbt · DuckDB |
| **Agent** | LangGraph · sqlglot · FastAPI · Ollama · scikit-learn |
| **Quality** | pytest · testcontainers · hypothesis · mypy strict · ruff · import-linter |
| **Operations** | Docker Compose · GitHub Actions · Prometheus · Grafana |

Hexagonal architecture enforced in CI, test-first development, and a build that
fails below 95% coverage.

## Guides

| Guide | What is inside |
|---|---|
| [Getting started](guides/getting-started.md) | Full dataset, telemetry, every `make` target |
| [Asking questions](guides/agent.md) | The agent, its safety limits and its API |
| [Operations](guides/operations.md) | Fault injection demo, dead-letter replay, hot reload |
| [Benchmark](guides/benchmark.md) | Method, results by tier, known failures |
| [Architecture](guides/architecture.md) | Design, stack, layout, practices, limitations |

## Data and license

Code is [MIT](LICENSE). Data comes from
[Jolpica-F1](https://github.com/jolpica/jolpica-f1) (CC BY-NC-SA 4.0,
non-commercial) and, optionally, [OpenF1](https://openf1.org) (its site states
CC BY-NC-SA 4.0). Apart from a one-weekend test fixture, no source data is
committed.

<sub>Vane is an unofficial project and is not affiliated with Formula 1. F1 and related marks are trademarks of Formula One Licensing B.V.</sub>
