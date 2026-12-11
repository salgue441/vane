"""Accounting decorator for chat models."""

import time
from collections.abc import Callable

from vane_models.domain.chat import ChatRequest, ChatResult, Usage
from vane_models.domain.usage import UsageEvent
from vane_models.ports.chat import ChatModel
from vane_models.ports.usage import UsageRecorder


class MeteredChatModel:
    """``ChatModel`` that reports every call, successful or failed, to a recorder."""

    def __init__(
        self,
        inner: ChatModel,
        recorder: UsageRecorder,
        *,
        model: str,
        provider: str,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        """Wrap ``inner``.

        Args:
            inner: The model to meter.
            recorder: Receives one event per call.
            model: Model label used for failed calls, which have no result.
            provider: Provider label used for failed calls.
            clock: Monotonic clock in seconds, used to time failed calls.

        """
        self._inner = inner
        self._recorder = recorder
        self._model = model
        self._provider = provider
        self._clock = clock

    def complete(self, request: ChatRequest) -> ChatResult:
        """Complete ``request`` and record the outcome."""
        started = self._clock()
        try:
            result = self._inner.complete(request)
        except Exception as error:
            latency_ms = (self._clock() - started) * 1000.0
            self._recorder.record(
                UsageEvent(
                    self._provider, self._model, Usage(0, 0), latency_ms, type(error).__name__
                )
            )
            raise
        self._recorder.record(
            UsageEvent(result.provider, result.model, result.usage, result.latency_ms)
        )
        return result
