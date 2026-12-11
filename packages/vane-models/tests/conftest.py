"""Shared fixtures: reachability of a local Ollama daemon and its models."""

import os
from collections.abc import Callable

import httpx
import pytest

OLLAMA_URL = os.environ.get("VANE_OLLAMA_URL", "http://127.0.0.1:11434")
OLLAMA_CHAT_MODEL = os.environ.get("VANE_TEST_OLLAMA_CHAT_MODEL", "llama3.2:3b")
OLLAMA_EMBED_MODEL = os.environ.get("VANE_TEST_OLLAMA_EMBED_MODEL", "nomic-embed-text")


@pytest.fixture(scope="session")
def ollama_models() -> set[str]:
    """Names of the models the local Ollama daemon serves; skips when it is unreachable."""
    try:
        reply = httpx.get(f"{OLLAMA_URL}/api/tags", timeout=2.0)
        reply.raise_for_status()
        names = {str(entry["name"]) for entry in reply.json()["models"]}
    except (httpx.HTTPError, KeyError, ValueError) as error:
        pytest.skip(f"Ollama is not reachable at {OLLAMA_URL}: {type(error).__name__}")
    return names | {name.removesuffix(":latest") for name in names}


@pytest.fixture
def require_ollama_model(ollama_models: set[str]) -> Callable[[str], None]:
    """Return a function that skips the test unless the named model is installed."""

    def require(name: str) -> None:
        if name not in ollama_models:
            pytest.skip(f"Ollama model {name!r} is not installed (tests never download models)")

    return require


@pytest.fixture(scope="session")
def ollama_url() -> str:
    """Base URL of the local Ollama daemon."""
    return OLLAMA_URL


@pytest.fixture(scope="session")
def ollama_chat_model() -> str:
    """Name of the small local chat model used by the ollama-marked tests."""
    return OLLAMA_CHAT_MODEL


@pytest.fixture(scope="session")
def ollama_embed_model() -> str:
    """Name of the local embedding model used by the ollama-marked tests."""
    return OLLAMA_EMBED_MODEL
