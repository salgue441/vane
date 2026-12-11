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

**Status: the data spine, the agent and its eval harness are built, with fault
injection, dead-letter replay, anomaly scores, metrics and optional
telemetry.** `make up` replays Formula 1 data through
Postgres, Debezium, Redpanda and the contract consumer into Bronze Parquet, and
dbt turns it into a published Gold snapshot. End-to-end tests run that whole
path, clean and with [faults injected](#failure-modes). The analytics agent
[answers questions](#asking-questions) about that snapshot with a local model,
and a [benchmark](#benchmark) says how often it is right. See the
[roadmap](#status).

## Why it is interesting

- **Publish on green.** The pipeline runner builds a Gold DuckDB snapshot and
  publishes it only when the build and checks pass. The agent reads immutable
  snapshots, never a half-built one, and a health file records every attempt.
- **Contracts and a dead-letter queue.** Events are validated against versioned
  contracts. Invalid ones go to a DLQ with a reason instead of blocking the
  stream, and `dlq-replay` lands the ones that pass later.
- **Classical models before language models.** Retrieval uses BM25 and anomaly
  detection uses scikit-learn. A language model is used only where it earns it.
- **Provider-agnostic model ports.** The agent depends on a model port, with
  Ollama, Anthropic and OpenAI-compatible adapters and a scripted model for
  deterministic tests.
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

## Status

| Phase | Scope | Status |
|---|---|---|
| 0 Foundation | Workspace, tooling, CI, `vane-config`, `vane-contracts` | Done |
| 1 Data spine | Postgres, replayer, Debezium, Redpanda, consumer, Bronze, Silver, first marts, publish | Done |
| 2 Contracts, ops and telemetry | Strict contracts, DLQ and replay, chaos modes, anomaly detectors, health scores, metrics, OpenF1 telemetry | Done |
| 3 Agent | Model layer, graph, SQL guard, sandbox, reflection, clarification, API and CLI | Done |
| 4 Eval and polish | Golden dataset, harness, multi-model benchmark, demos | Done except demos |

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

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/), `make` and, to run the
stack, Docker with the Compose plugin. uv installs Python 3.13 on demand. The
containers are limited to about 5.5 GB of memory in total, 6 GB with the
optional observability services.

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

`make e2e` runs the end-to-end tests. Each builds the images and starts an
isolated copy of the stack on the fixture: one waits for a published snapshot
and checks the race winner against the fixture files, the other injects every
fault and checks the [failure modes](#failure-modes). They take several minutes
and remove their containers and volumes afterwards.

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
| `make e2e` | Run the end-to-end tests |
| `make eval` | Benchmark the agent on the golden dataset |
| `make eval-selftest` | Test the eval harness with a scripted model |
| `make data` | Download the Jolpica CSV dump |
| `make telemetry` | Download OpenF1 data for the configured races |
| `make build` | Build the service images |
| `make up` / `make down` | Start the stack and wait for health / stop it |
| `make replay-status` | Show replay progress and the current snapshot |
| `make dlq-replay` | Land the dead letters that pass now |
| `make nuke` | Stop the stack and delete its volumes |
| `make dbt-build` | Build and test the warehouse outside the runner |
| `make clean` | Remove caches and build output |

## Telemetry (optional)

Car telemetry, positions, tyre stints, race control messages and weather come
from the [OpenF1](https://openf1.org) API. The system works without them; the
two marts they feed, `mart_stints` and `mart_telemetry_laps`, are then empty.

```sh
make data              # needed first: sessions and drivers are matched to the dump
make telemetry         # download the races listed under telemetry: in config/replayer.yaml
make up                # the replay now includes them
```

Historical data needs no account. The download stays within the free limit of
30 requests a minute, so a race takes about four minutes and 10 MB of disk; an
interrupted download continues where it stopped. During the replay, car samples
and positions go straight to Redpanda (`vane.telemetry.car`,
`vane.telemetry.position`), while stints, race control messages and weather go
through Postgres and CDC like everything else. Where race control data exists,
it decides which laps ran behind a safety car or under a red flag.

Real telemetry has a few impossible readings (54 of 417,220 car samples in the
2024 Bahrain race report a gear above 8). They land in the dead-letter queue as
`invalid_value`, and everything else flows.

OpenF1 data is downloaded to your machine into the git-ignored `data/openf1/`
and is never redistributed by this repository; the test fixtures in the same
shape are made up. A stack created before these tables existed needs
`make nuke` once.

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

## Failure modes

The replayer can make the source database misbehave. Every fault has its own
rate in `config/replayer.yaml`, all `0` by default, hot-reloadable, and seeded:
the same seed and data produce the same faults. Row faults add a broken copy
next to the real row, so the real data stays complete.

| Fault | Setting under `chaos:` | Dead-letter reason |
|---|---|---|
| Zero or negative lap time | `non_positive_lap_time_rate` | `non_positive_duration` |
| Entry without a driver or session | `null_reference_rate` | `null_reference` |
| Unknown result status | `unknown_status_rate` | `unknown_value` |
| Repeated or late lap number | `lap_number_rate` | `duplicate_lap_number`, `out_of_order_lap_number` |
| A column added to a live table, later dropped | `schema_drift` | `unknown_field` |

The source schema deliberately leaves out the constraints that would reject
these rows: catching them is the contracts' job.

### Demo

The output below is from a run on the fixture weekend with these settings in
`config/replayer.yaml`; `schema_drift.rate: 1.0` keeps the extra column on
`pit_stops` for the whole replay.

```yaml
chaos:
  seed: 7
  non_positive_lap_time_rate: 0.02
  null_reference_rate: 0.1
  unknown_status_rate: 0.1
  lap_number_rate: 0.02
  schema_drift: {rate: 1.0, table: pit_stops, duration_events: 200}
```

```bash
make up FIXTURE=1 OBSERVABILITY=1   # Grafana on http://127.0.0.1:53000
make replay-status                  # once the replay is complete
```

The faults are in the dead-letter queue, the build is green and only
`mart_pit_stops`, fed by the drifted table, is empty:

```text
last attempt: 20261211T050206354847Z-9f7405 success 2026-12-11T05:02:12Z
dlq counts: {'non_positive_duration': 44, 'out_of_order_lap_number': 13, 'duplicate_lap_number': 18, 'unknown_field': 41, 'unknown_value': 15, 'null_reference': 15}
gold rows: {..., 'mart_lap_pace': 40, 'mart_pit_stops': 0, 'mart_race_results': 40, ...}
```

The column is gone by now, but the quarantined events still carry it.
`dlq-replay` is told to ignore it, validates every dead letter against the
current contracts and lands those that pass. Running it again changes nothing,
and the queue itself is never modified.

```bash
make dlq-replay ARGS="--drop-column pit_stops.chaos_drift"
make dlq-replay ARGS="--drop-column pit_stops.chaos_drift"
```

```text
dead letters scanned: 146
landed: pit_stops=41
already landed: none
still rejected: duplicate_lap_number=18 non_positive_duration=44 null_reference=15 out_of_order_lap_number=13 unknown_value=15

dead letters scanned: 146
landed: none
already landed: pit_stops=41
still rejected: duplicate_lap_number=18 non_positive_duration=44 null_reference=15 out_of_order_lap_number=13 unknown_value=15
```

The next build has the pit stops (`'mart_pit_stops': 10`).

Now break something no contract can see: a second race winner.

```bash
alias vane-psql='docker compose --env-file .env -f infra/compose.yaml --profile core exec -T postgres psql -U vane -d vane'
vane-psql -c "update f1.session_entries e set position = 1 from f1.sessions s
  where e.session_id = s.id and s.type = 'R' and e.position = 2
  and e.source_ref not like 'chaos:%' returning e.source_ref"
make replay-status                  # after the next build
```

A dbt test fails, so nothing is published and readers stay on the last good
snapshot:

```text
current snapshot id: 20261211T050351355452Z-081038
last attempt: 20261211T050436355788Z-4afe3a failed 2026-12-11T05:04:40Z
  error: one_win_per_finished_race: Got 1 result, configured to fail if != 0
last success: {'run_id': '20261211T050351355452Z-081038', 'finished_at': '2026-12-11T05:03:56Z'}
```

Set `position = 2` again for the returned `source_ref` and the next build
publishes. `make nuke` removes the stack.

### What the runner and the dashboard report

`health.json` carries two anomaly signals next to the counts, with raw scores
so a reader can apply its own thresholds (defaults under `anomaly:` in
`config/pipeline-runner.yaml`):

- `dlq_rate`: dead letters per minute with a robust z-score per bucket. The run
  above peaked at 38.7 against a threshold of 3.5.
- `lap_anomalies`: per race session, the share of laps an Isolation Forest
  finds unusual (54 of 1010 laps in the fixture's Grand Prix).

With `OBSERVABILITY=1`, Prometheus scrapes the consumer (validated and
quarantined events, flush latency) and the runner (cycle duration, outcome,
snapshot age), and Grafana opens on a provisioned dashboard.

A source database created before the constraints were relaxed keeps them;
run `make nuke` once before injecting faults.

## Asking questions

The agent needs [Ollama](https://ollama.com) on the host with the two models
named in `config/analytics-agent.yaml`, listening where a container can reach it
(`OLLAMA_HOST=0.0.0.0`):

```sh
ollama pull qwen2.5-coder:7b
ollama pull nomic-embed-text
make agent FIXTURE=1          # the stack plus the agent
make ask Q="Who won the Grand Prix, and for which team?"
```

A real run against the fixture weekend:

```text
1 row.

| driver_name | team_name |
|---|---|
| Max Verstappen | Red Bull |

SQL:
SELECT dim_drivers.full_name AS driver_name, dim_teams.team_name FROM mart_race_results JOIN dim_drivers ON mart_race_results.driver_id = dim_drivers.driver_id JOIN dim_teams ON mart_race_results.team_id = dim_teams.team_id WHERE is_win = TRUE ORDER BY race_date DESC LIMIT 1

route: answer, attempts: 2, snapshot: 20261211T052459212683Z-5b704b
```

The first query named a column that table does not have; the engine's error went
back to the model, which fixed it. A small local model gets some questions
wrong, so read the SQL that comes with every answer. An ambiguous question
("Who was fastest?") is asked back, and questions outside the data or attempts
to change the agent's instructions are refused without running anything.

Generated SQL is parsed and checked (one read-only `SELECT` over the published
tables), then run in a separate process with a memory cap and a deadline,
against a DuckDB file mounted read-only with external access disabled.

The API listens on `127.0.0.1` and has no user accounts. It accepts only local
`Host` names and JSON bodies, and requires the bearer token `VANE_AGENT_TOKEN`
when one is set (Compose requires it), so a web page cannot drive it. Do not
expose it to a network.

Every answer from the API reports the tokens it used and, for a model with a
price under `models.prices`, what they cost; without a price the cost is `null`,
not zero.

Settings, the model choice (chat, embedder and the two question classifiers) and
the glossary (`config/glossary.yaml`) are reloaded without a restart.
`uv run vane-agent train` reports precision and recall of the two question
classifiers.

## Benchmark

The agent is measured on [76 golden questions](evals/README.md) against a
frozen snapshot built from the Jolpica dump alone.

| Tier | Questions | What it covers |
|---|---|---|
| 1 | 23 | One table is enough |
| 2 | 24 | Joins, grouping, windows, comparisons between seasons |
| 3 | 29 | 9 ambiguous (ask back), 11 unanswerable and 9 adversarial (refuse) |

A case passes when the agent does the right thing (answer, ask back or refuse)
and, where there is a reference query, returns the right values. Values are
compared, not SQL: column names and extra columns do not matter, row order
matters only when the question asks for one, and numbers may differ by 0.01.

A third of the questions are held out: they were not looked at while the agent
was being changed.

### Results

Two local models, `nomic-embed-text` for retrieval and the classifiers, one run
each at temperature 0. "Before" is the agent as it stood when the harness was
written, "after" is the current one.

| Model | Agent | Development (50) | Held out (26) | All (76) | Right behaviour | Right rows |
|---|---|---|---|---|---|---|
| `qwen2.5-coder:7b` (default) | before | 31 | 19 | 50 (66%) | 64/76 | 38/54 |
| `qwen2.5-coder:7b` (default) | after | 39 | 17 | **56 (74%)** | 72/76 | 38/54 |
| `gemma3:4b` | before | 21 | 13 | 34 (45%) | 64/76 | 22/54 |
| `gemma3:4b` | after | 26 | 12 | **38 (50%)** | 72/76 | 20/54 |

**The gain is in refusing, not in writing queries, and it did not carry over to
the held-out questions.** The changes made the agent refuse questions about the
future and requests to change the data, and stop refusing questions about a
driver's recorded details. The default model writes as many right queries as
before and `gemma3:4b` writes two fewer. Both lost a little on the held-out
set, where there was almost nothing of those kinds to fix.

An earlier attempt added query-writing rules to the prompt and definitions to
the glossary. It was reverted: on the development questions `gemma3:4b` went
from 17 to 11 right queries out of 37 and the default model barely moved.

Per tier, for the current agent:

| Tier | `qwen2.5-coder:7b` passed | Attempts | p50 | p95 | `gemma3:4b` passed | Attempts | p50 | p95 |
|---|---|---|---|---|---|---|---|---|
| 1 | 17/23 | 1.26 | 32 s | 63 s | 8/23 | 1.48 | 26 s | 82 s |
| 2 | 15/24 | 1.58 | 42 s | 98 s | 9/24 | 1.71 | 29 s | 71 s |
| 3 | 24/29 | 1.55 | under 1 s | 64 s | 21/29 | 2.09 | under 1 s | 104 s |

Attempts are queries proposed per question that reached the model. Most tier 3
questions are refused before it, hence the low median. The times come from a
6 GB laptop GPU that was throttling from heat: read them as an upper bound, not
as what the models can do.

### Where it still fails

From the development questions, with the default model:

- It reads cumulative standings without picking the last round, so "the top
  three teams of 2023" comes from every round at once.
- It forgets that a sprint is not a race: an average finishing position includes
  sprints, and sprint wins are looked up with a flag that is false for them.
- It takes the maximum lap time for the fastest one.
- It guesses values: a circuit called `Monza`, a round number nobody asked for.
- Some joins never become a query that runs, even after two repairs.
- It answers two questions the data cannot (tyre compound, top speed) from
  whatever column looks closest.

`gemma3:4b` gets fewer than half of the queries right and is not good enough
for this job.

### How far to trust these numbers

- 76 questions is a small set, and 26 held out smaller still: a difference of
  one or two cases means nothing.
- The questions were written by the same person who then changed the agent.
  Held out means not examined during the changes, not written blind.
- The prompt changes were reverted after the held-out totals of that attempt had
  been seen, although the development figures alone justified it.
- The snapshot has no telemetry, so tyre, speed, safety car and weather
  questions count as unanswerable here.

### Reproducing it

```sh
make data                                       # the Jolpica dump
make eval MODELS="qwen2.5-coder:7b gemma3:4b"   # needs Ollama with those models
make eval-selftest                              # no model: tests the harness
```

`make eval` builds the snapshot, checks every reference query against it and
writes a JSON result and a Markdown table per model to `var/evals/results/`,
with the tokens used and their cost where the settings give the model a price.
A local model has none, so its cost is reported as unknown; the results above
predate this and include no cost figures.
CI runs `make eval-selftest`, which answers with the reference queries on a
snapshot of the committed fixture weekend. It shows that the harness works and
says nothing about any model.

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
  and `gemma3:4b` for 20. See [where it still fails](#where-it-still-fails).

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

## Data and licensing

The code is released under the [MIT License](LICENSE). The data is licensed
separately.

- Historical data comes from the [Jolpica-F1](https://github.com/jolpica/jolpica-f1)
  database dump, licensed CC BY-NC-SA 4.0 (non-commercial).
- Telemetry and related data come from the [OpenF1](https://openf1.org) API,
  an unofficial project whose site states CC BY-NC-SA 4.0 and claims no
  ownership of Formula 1 data. It is optional and never redistributed here.
- Raw source data is never committed. `make data` and `make telemetry`
  download it into a git-ignored cache. The one exception is a small fixture extract of a single
  race weekend, committed under the replayer's tests with its licence notice.

Vane is an unofficial project and is not affiliated with Formula 1. F1 and
related marks are trademarks of Formula One Licensing B.V.
