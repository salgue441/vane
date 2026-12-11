import json
from collections.abc import Mapping

import httpx
import pytest

from vane_models.testing import (
    FakeAnthropicClient,
    fake_ollama_transport,
    fake_openai_transport,
    sample_instance,
)


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"type": "string"}, "x"),
        ({"type": "integer"}, 1),
        ({"type": "number"}, 1.0),
        ({"type": "boolean"}, True),
        ({"type": "null"}, None),
        ({"type": "array", "items": {"type": "string"}}, ["x"]),
        ({"enum": ["a", "b"]}, "a"),
        (
            {
                "type": "object",
                "properties": {"a": {"type": "string"}, "n": {"type": "integer"}},
                "required": ["a"],
            },
            {"a": "x", "n": 1},
        ),
        ({}, "x"),
    ],
)
def test_sample_instance(schema: dict[str, object], expected: object) -> None:
    assert sample_instance(schema) == expected


def test_fake_anthropic_builds_structured_text_from_the_schema() -> None:
    client = FakeAnthropicClient()
    schema = {"type": "object", "properties": {"k": {"type": "string"}}, "required": ["k"]}
    reply = client.messages.create(
        output_config={"format": {"type": "json_schema", "schema": schema}}
    )
    assert json.loads(reply.content[0].text) == {"k": "x"}


def _post(transport: httpx.MockTransport, path: str, body: Mapping[str, object]) -> httpx.Response:
    with httpx.Client(transport=transport, base_url="http://fake") as client:
        return client.post(path, json=body)


def test_fake_ollama_modes() -> None:
    chat = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    assert _post(fake_ollama_transport("ok"), "/api/chat", chat).status_code == 200
    assert _post(fake_ollama_transport("reject"), "/api/chat", chat).status_code == 404
    with pytest.raises(httpx.ConnectError):
        _post(fake_ollama_transport("down"), "/api/chat", chat)
    embed = _post(fake_ollama_transport("ok"), "/api/embed", {"model": "m", "input": ["a", "b"]})
    assert len(embed.json()["embeddings"]) == 2


def test_fake_openai_modes() -> None:
    chat = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    assert _post(fake_openai_transport("ok"), "/chat/completions", chat).status_code == 200
    assert _post(fake_openai_transport("reject"), "/chat/completions", chat).status_code == 400
    with pytest.raises(httpx.ConnectError):
        _post(fake_openai_transport("down"), "/chat/completions", chat)
    embed = _post(fake_openai_transport("ok"), "/embeddings", {"model": "m", "input": ["a"]})
    assert embed.json()["data"][0]["index"] == 0


def test_fake_servers_reject_unknown_paths() -> None:
    assert _post(fake_ollama_transport("ok"), "/nope", {}).status_code == 404
    assert _post(fake_openai_transport("ok"), "/nope", {}).status_code == 404
