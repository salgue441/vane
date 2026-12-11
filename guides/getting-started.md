# Getting started

[Back to the README](../README.md)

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
fault and checks the [failure modes](operations.md#failure-modes). They take several minutes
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
