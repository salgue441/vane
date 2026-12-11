"""The agent being measured."""

from typing import Protocol

from vane_agent.app.service import Outcome


class Agent(Protocol):
    """What the harness needs of an agent; ``AgentService`` is one."""

    def ask(self, question: str) -> Outcome:
        """Answer ``question``, or ask back."""
        ...

    def clarify(self, query_id: str, option: str) -> Outcome:
        """Resume a question with the chosen reading."""
        ...
