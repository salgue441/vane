# Asking questions

[Back to the README](../README.md)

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
