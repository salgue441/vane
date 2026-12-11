# Operations

[Back to the README](../README.md)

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
