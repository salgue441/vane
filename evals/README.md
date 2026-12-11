# Golden dataset

Questions for the analytics agent, with what it should do and, where there is
an answer, a reference query that gives it. The harness is in
`packages/vane-evals`; the main README shows the results and how to reproduce
them.

| File | Tier |
|---|---|
| `golden/tier1.yaml` | One table is enough |
| `golden/tier2.yaml` | Joins, grouping, windows, comparisons between seasons |
| `golden/tier3.yaml` | Ambiguous, unanswerable and adversarial |
| `golden/results.lock.json` | Digest of the dump the queries were checked on, and of each result |

## A case

```yaml
- id: fastest-british-2023
  tier: 3
  split: dev                 # dev | holdout
  question: Who was fastest at the 2023 British Grand Prix?
  expect: clarify            # answer | clarify | refuse
  option: fastest lap        # the reading picked when the agent asks back
  sql: SELECT driver_name FROM ...
  ordered: false             # true when the question asks for an order
```

## Rules

- Questions are about finished seasons, so a newer dump gives the same answers.
- A reference query returns only what was asked, with no ties at the cut-off.
- `holdout` cases are not looked at while the agent is being changed. The
  harness does not name the ones that fail in its console output or Markdown.
- No question may appear in the classifiers' training examples.
- After adding or changing a case, `make eval-snapshot` reports it as
  unrecorded. Check its result, then run `uv run vane-eval verify --record`.

## Data

No source data is stored here: only questions, queries and digests of results.
The snapshot is built locally from the Jolpica-F1 dump (CC BY-NC-SA 4.0) into
`var/evals/`, which is not committed. Telemetry never enters it, so the tables
built from it are empty, and a question that needs one (tyre compounds, top
speeds, safety cars, weather) expects a refusal.
