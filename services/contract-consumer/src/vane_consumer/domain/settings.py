"""Settings of the contract consumer."""

from pydantic import Field

from vane_config.domain.settings import Settings


class ConsumerSettings(Settings):
    """Consumer settings, loaded from ``config/contract-consumer.yaml``.

    Reloadable without a restart: ``max_rows``, ``max_seconds``,
    ``poll_timeout_seconds``, ``flush_retry_backoff_seconds`` and
    ``max_flush_failures``. The rest are read once at start-up.

    Attributes:
        max_rows: Flush when this many rows and quarantined messages are buffered.
        max_seconds: Flush when the oldest buffered item is this old.
        poll_timeout_seconds: How long one poll waits for messages.
        flush_retry_backoff_seconds: Pause before retrying a failed flush.
        max_flush_failures: Consecutive failed flushes before the service stops.
        topic_prefix: Prefix of the CDC topics; the rest of the name is the stream.
        group_id: Consumer group (restart required).
        telemetry_topic_prefix: Prefix of the telemetry topics (restart required).
        dlq_topic: Topic receiving quarantined messages (restart required).
        poll_max_messages: Most messages taken per poll (restart required).

    """

    max_rows: int = Field(default=5000, gt=0)
    max_seconds: float = Field(default=2.0, gt=0)
    poll_timeout_seconds: float = Field(default=0.5, gt=0)
    flush_retry_backoff_seconds: float = Field(default=1.0, ge=0)
    max_flush_failures: int = Field(default=5, gt=0)
    topic_prefix: str = "vane.f1."
    telemetry_topic_prefix: str = "vane.telemetry."
    group_id: str = "vane-contract-consumer"
    dlq_topic: str = "vane.dlq"
    poll_max_messages: int = Field(default=500, gt=0)
