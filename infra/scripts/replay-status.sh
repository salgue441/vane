#!/bin/sh
# Print replay progress (from Postgres) and the published snapshot (from the
# snapshot directory). Called by `make replay-status` with the compose command
# in $COMPOSE and the snapshot directory in $SNAPSHOT_DIR.
set -eu

psql_run() {
    $COMPOSE exec -T postgres sh -c 'psql -X -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -P footer=off'
}

echo "== replay progress"
if [ "$(echo "select to_regclass('f1_meta.replay_progress') is not null" \
        | $COMPOSE exec -T postgres sh -c 'psql -X -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"')" = t ]; then
    psql_run <<'SQL'
select name, session_ref, events_done, complete, updated_at from f1_meta.replay_progress;
SQL
else
    echo "the replayer has not started yet"
fi
psql_run <<'SQL'
select 'sessions' as table, count(*) from f1.sessions
union all select 'session_entries', count(*) from f1.session_entries
union all select 'laps', count(*) from f1.laps
union all select 'pit_stops', count(*) from f1.pit_stops;
SQL

echo
echo "== snapshot"
if [ -f "$SNAPSHOT_DIR/CURRENT" ]; then
    echo "current snapshot id: $(cat "$SNAPSHOT_DIR/CURRENT")"
else
    echo "no snapshot published yet"
fi
if [ -f "$SNAPSHOT_DIR/health.json" ]; then
    uv run python -c '
import json, sys
health = json.load(open(sys.argv[1]))
attempt = health["last_attempt"]
print("last attempt:", attempt["run_id"], attempt["status"], attempt["finished_at"])
if attempt.get("error"):
    print("  error:", attempt["error"])
print("last success:", health["last_success"])
print("dlq counts:", health.get("dlq_counts", {}))
print("gold rows:", health.get("row_counts", {}))
' "$SNAPSHOT_DIR/health.json"
else
    echo "no health.json yet"
fi
