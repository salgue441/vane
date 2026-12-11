"""Value types of the chat port."""

from collections.abc import Mapping, Sequence
from dataclasses import KW_ONLY, dataclass
from enum import StrEnum


class Role(StrEnum):
    """Who authored a message."""

    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class FinishReason(StrEnum):
    """Why generation stopped, normalised across providers."""

    STOP = "stop"
    LENGTH = "length"
    REFUSAL = "refusal"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Message:
    """One turn of a conversation."""

    role: Role
    content: str


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """A provider-independent chat completion request.

    Attributes:
        messages: The conversation, oldest first. Never empty.
        temperature: Sampling temperature, or None for the provider default.
        max_tokens: Cap on generated tokens, or None for the provider default.
        json_schema: When set, the reply must be JSON that satisfies this schema.
        stop: Sequences that end generation.

    """

    messages: Sequence[Message]
    _: KW_ONLY
    temperature: float | None = None
    max_tokens: int | None = None
    json_schema: Mapping[str, object] | None = None
    stop: Sequence[str] | None = None

    def __post_init__(self) -> None:
        """Validate and freeze the sequences."""
        if not self.messages:
            raise ValueError("a request needs at least one message")
        if self.max_tokens is not None and self.max_tokens <= 0:
            raise ValueError("max_tokens must be positive")
        if self.temperature is not None and self.temperature < 0:
            raise ValueError("temperature must be non-negative")
        object.__setattr__(self, "messages", tuple(self.messages))
        if self.stop is not None:
            object.__setattr__(self, "stop", tuple(self.stop))


@dataclass(frozen=True, slots=True)
class Usage:
    """Token counts reported by the provider."""

    input_tokens: int
    output_tokens: int

    def __post_init__(self) -> None:
        """Reject negative counts."""
        if self.input_tokens < 0 or self.output_tokens < 0:
            raise ValueError("token counts must be non-negative")

    @property
    def total_tokens(self) -> int:
        """Input plus output tokens."""
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True, slots=True)
class ChatResult:
    """A completed chat request.

    Attributes:
        text: The generated text (JSON text when a schema was requested).
        usage: Token counts.
        model: The model name that served the request.
        provider: The adapter name that served the request.
        latency_ms: Wall-clock time of the provider call in milliseconds.
        finish_reason: Why generation stopped.

    """

    text: str
    usage: Usage
    model: str
    provider: str
    latency_ms: float
    finish_reason: FinishReason
