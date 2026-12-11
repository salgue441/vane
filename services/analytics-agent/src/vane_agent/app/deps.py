"""What a graph node may use, fixed for the length of one question."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from vane_agent.app.settings import AgentSettings
from vane_agent.domain.glossary import Glossary
from vane_agent.domain.retrieval import SchemaIndexCache
from vane_agent.ports.classifiers import Classifiers
from vane_agent.ports.query_engine import QueryEngine
from vane_agent.ports.snapshots import SnapshotSource
from vane_models.ports.chat import ChatModel
from vane_models.ports.embedder import Embedder


@dataclass(frozen=True, slots=True)
class AgentDeps:
    """The collaborators of one question.

    Settings, glossary and models are the ones in force when the question
    arrived, so a reload never changes them halfway through.
    """

    settings: AgentSettings
    glossary: Glossary
    chat: ChatModel
    embedder: Embedder
    classifiers: Classifiers
    snapshots: SnapshotSource
    engine: QueryEngine
    index_cache: SchemaIndexCache
    now: Callable[[], datetime]
