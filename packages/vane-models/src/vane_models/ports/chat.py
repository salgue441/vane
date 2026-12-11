"""Chat model port."""

from typing import Protocol, runtime_checkable

from vane_models.domain.chat import ChatRequest, ChatResult


@runtime_checkable
class ChatModel(Protocol):
    """Messages in, text or schema-constrained JSON plus usage out.

    The API is synchronous: agent graph nodes run synchronously. Implementations
    keep no global state, so an async variant can be added alongside.
    """

    def complete(self, request: ChatRequest) -> ChatResult:
        """Run one chat completion.

        Raises:
            ProviderUnavailableError: Network failure or provider-side error.
            ProviderRateLimitedError: The provider throttled the call.
            ProviderRequestError: The provider rejected the request.
            ModelOutputError: The reply violated the requested schema.
            ModelTimeoutError: The provider did not answer in time.

        """
        ...
