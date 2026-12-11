"""A settings file edited on disk swaps the running chat model."""

from pathlib import Path

import pytest

from vane_config.adapters.yaml_file import YamlFileSource
from vane_config.domain.settings import Settings
from vane_config.domain.store import SettingsStore
from vane_models.app.build import build_chat_model
from vane_models.app.registry import ProviderRegistry, models_settings_for
from vane_models.app.settings import ModelSection
from vane_models.app.swap import SwappableChatModel, bind_chat_to_store
from vane_models.domain.chat import ChatRequest, Message, Role
from vane_models.testing import ScriptedChatModel

pytestmark = pytest.mark.integration

REQUEST = ChatRequest([Message(Role.USER, "hi")])
TEMPLATE = """\
models:
  chat: {{provider: {provider}, model: {model}}}
  embedder: {{provider: other, model: e}}
"""


def _registry() -> ProviderRegistry:
    registry = ProviderRegistry()

    def named(section: ModelSection, _env: object) -> ScriptedChatModel:
        return ScriptedChatModel(responder=lambda _: f"{section.provider}:{section.model}")

    registry.register_chat("first", named)
    registry.register_chat("second", named)
    registry.register_embedder("other", lambda _s, _e: None)  # type: ignore[arg-type,return-value]
    return registry


def test_editing_the_file_swaps_the_provider_and_a_bad_edit_is_ignored(tmp_path: Path) -> None:
    registry = _registry()

    class ServiceSettings(Settings):
        models: models_settings_for(registry)  # type: ignore[valid-type]

    path = tmp_path / "service.yaml"
    path.write_text(TEMPLATE.format(provider="first", model="a"))
    store = SettingsStore(ServiceSettings, YamlFileSource(path))
    chat = SwappableChatModel(build_chat_model(store.current().models, registry, {}))
    bind_chat_to_store(
        store,
        chat,
        lambda models: build_chat_model(models, registry, {}),
        select=lambda s: s.models,
    )
    assert chat.complete(REQUEST).text == "first:a"

    path.write_text(TEMPLATE.format(provider="second", model="b"))
    store.reload()
    assert chat.complete(REQUEST).text == "second:b"

    path.write_text(TEMPLATE.format(provider="unregistered", model="b"))
    store.reload()
    assert store.rejections == 1
    assert chat.complete(REQUEST).text == "second:b"
