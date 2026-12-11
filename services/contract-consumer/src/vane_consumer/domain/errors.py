"""Errors raised by the consumer."""


class IngestAbortedError(RuntimeError):
    """Delivery kept failing, so the service stopped without committing past the failure."""
