# vane-models

The provider-agnostic model layer. Every model the system uses sits behind a
small port with interchangeable implementations chosen by configuration:

| Port | Method | Implementations |
|---|---|---|
| `ChatModel` | `complete(ChatRequest) -> ChatResult` | `ollama`, `openai_compatible`, `anthropic`, `ScriptedChatModel` (tests) |
| `Embedder` | `embed(texts) -> list[Embedding]`, `dimension` | `ollama`, `openai_compatible`, `hashing` |
| `TextClassifier` | `classify(text) -> Classification`, `labels` | `rules`, `sklearn` |
| `AnomalyDetector` | `score(rows) -> list[AnomalyScore]` | `robust_zscore`, `isolation_forest` |

## Synchronous by design

The ports are synchronous. The agent graph runs synchronous nodes, and a sync
API keeps the adapters, the retry decorator and the tests simple. Adapters hold
no global state (each owns its HTTP client or SDK client), so an async variant
can be added next to them without changing the domain or the registry.

## Layout

`domain` (value types, errors, pure logic) and `ports` import nothing from
`adapters`; `app` (registry, settings, decorators, hot swap) depends on ports
only; `providers.py` is the composition root that registers the shipped
adapters. Heavy libraries (`scikit-learn`, `anthropic`) are imported only inside
the adapters that need them, so `import vane_models` stays light.

## Configuration

```yaml
models:
  chat:
    provider: ollama            # ollama | openai_compatible | anthropic | <yours>
    model: <model id>           # always from configuration, never in code
    base_url: http://127.0.0.1:11434
    timeout_seconds: 60
    options: {}                 # provider specific
  embedder:
    provider: ollama
    model: <embedding model id>
  retry: {max_attempts: 3, base_delay_seconds: 0.5, max_delay_seconds: 30}
  prices:                       # per million tokens; unlisted models cost zero
    "provider/model": {input_per_mtok: 3, output_per_mtok: 15}
```

Options: `openai_compatible` reads `api_key_env` (default `OPENAI_API_KEY`),
`max_tokens_field`, `strict_schema`; `anthropic` reads `default_max_tokens` and
takes its key only from `ANTHROPIC_API_KEY`; `ollama` passes `options` to the
daemon as model options; embedders accept `dimension`.

Use `models_settings_for(registry)` as the settings model (or as the type of the
service's `models` field) so an unknown provider fails when the file is loaded,
with the list of registered names.

## Adding a provider

Write an adapter module that implements the port, then register it once:

```python
registry = default_registry()
registry.register_chat("my_provider", lambda section, env: MyChat(section.model, ...))
```

Callers keep using `build_chat_model(settings, registry, env)`.

## Hot swap

```python
chat = SwappableChatModel(build_chat_model(store.current().models, registry, env))
bind_chat_to_store(store, chat, lambda m: build_chat_model(m, registry, env),
                   select=lambda s: s.models)
```

The holder is rebuilt only when the chat, retry or price settings change. A call
in flight finishes on the implementation it started with; a failed rebuild is
logged and the previous implementation stays.

## Tests

`make test` runs everything except what cannot run on the machine: tests marked
`ollama` skip with a reason when the daemon or a model is missing and never
download models. `make test-ollama` runs only those (default `llama3.2:3b` and
`nomic-embed-text`; override with `VANE_TEST_OLLAMA_CHAT_MODEL`,
`VANE_TEST_OLLAMA_EMBED_MODEL`, `VANE_OLLAMA_URL`). The `anthropic` adapter is
tested with an injected fake client only.
