# Benchmark

[Back to the README](../README.md)

The agent is measured on [76 golden questions](../evals/README.md) against a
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

## Results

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

## Where it still fails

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

## How far to trust these numbers

- 76 questions is a small set, and 26 held out smaller still: a difference of
  one or two cases means nothing.
- The questions were written by the same person who then changed the agent.
  Held out means not examined during the changes, not written blind.
- The prompt changes were reverted after the held-out totals of that attempt had
  been seen, although the development figures alone justified it.
- The snapshot has no telemetry, so tyre, speed, safety car and weather
  questions count as unanswerable here.

## Reproducing it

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
