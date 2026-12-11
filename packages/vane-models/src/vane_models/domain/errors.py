"""Typed errors every adapter translates vendor failures into."""


class ModelError(Exception):
    """Base class for all model-layer errors.

    Attributes:
        retryable: Whether repeating the same request may succeed.

    """

    retryable: bool = False


class ProviderUnavailableError(ModelError):
    """The provider could not be reached or failed on its side (network, 5xx)."""

    retryable = True


class ProviderRateLimitedError(ModelError):
    """The provider asked the caller to slow down."""

    retryable = True

    def __init__(self, message: str, *, retry_after: float | None = None) -> None:
        """Create the error.

        Args:
            message: What happened. Never includes prompts or credentials.
            retry_after: Seconds the provider asked to wait, when it said so.

        """
        super().__init__(message)
        self.retry_after = retry_after


class ProviderRequestError(ModelError):
    """The provider rejected the request (4xx); repeating it cannot help."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        """Create the error.

        Args:
            message: What happened. Never includes prompts or credentials.
            status_code: The HTTP status, when there was one.

        """
        super().__init__(message)
        self.status_code = status_code


class ModelOutputError(ModelError):
    """The response violated the requested schema or the expected wire shape."""


class ModelTimeoutError(ModelError):
    """The provider did not answer within the configured timeout."""

    retryable = True
