# CDC envelope fixtures

Real records captured from the Compose stack (Postgres 17, Debezium Server
3.7.1.Final, Redpanda) using `infra/debezium/application.properties`. All row
data is synthetic. Regenerate with:

    VANE_UPDATE_FIXTURES=1 uv run pytest tests/integration/test_cdc_pipeline.py

Each file is `{"topic", "key", "value"}`, where `key` and `value` are the parsed
JSON of the Kafka record. Files are named `<table>.<op>.json`; every table has a
`c` envelope, `circuits` also has `u` and `d`.

## Envelope

With `schemas.enable=false` the record value is the bare payload, with no
`schema` / `payload` wrapper: `before`, `after`, `source`, `op`, `ts_ms`,
`ts_us`, `ts_ns`, `transaction`. The key is `{"id": "<uuid>"}`. Every table has
`REPLICA IDENTITY FULL`, so `u` carries a complete `before` and `d` a complete
`before`. `source.lsn` is an integer; `source.sequence` is a JSON-encoded string.

| op | before | after |
|----|--------|-------|
| `c` | `null` | full row |
| `u` | full row | full row |
| `d` | full row | `null` |

## Tombstones

Debezium Server does not emit a tombstone (null-value record) after a delete,
even with `tombstones.on.delete=true`: the topic holds exactly `c`, `u`, `d`.
The property is set to `false` to make that explicit. There is no tombstone
fixture; consumers should still tolerate a null value defensively.

## Wire format per Postgres type

| Postgres type | JSON form | Example |
|---------------|-----------|---------|
| `uuid` | string, lowercase hyphenated | `"00000000-0000-0000-0000-000000000016"` |
| `text` | string | `"finished"` |
| `int`, `bigint` | number | `5400123` |
| `numeric(p,s)` | string (`decimal.handling.mode=string`), scale preserved | `"12.50"` |
| `boolean` | `true` / `false` | `true` |
| `date` | integer days since 1970-01-01 (not a string) | `1985-03-14` is `5551` |
| `timestamptz` | ISO-8601 string normalised to UTC, `Z` suffix, 6 fractional digits | `"2031-03-16T13:00:00.000000Z"` |
| any nullable column | JSON `null` | `null` |

`date_of_birth` and `race_date` are the only `date` columns; they must be
converted from epoch days before contract validation. `created_at`,
`updated_at` and `sessions.starts_at` are `timestamptz`. `points` columns are
exact decimal strings and must be parsed to `Decimal`, never `float`.
