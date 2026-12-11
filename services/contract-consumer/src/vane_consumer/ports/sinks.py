"""Ports for durably landing rows and quarantined messages."""

from typing import Protocol

from vane_consumer.domain.bronze import BronzeBatch
from vane_consumer.domain.dlq import DeadLetterBatch


class BronzeSink(Protocol):
    """Writes validated rows to the Bronze layer."""

    def write(self, batch: BronzeBatch) -> str:
        """Durably write a batch as one object and return its key.

        Writing the same batch again must target the same key and replace
        rather than duplicate it. Must raise if the write did not succeed.
        """
        ...


class DeadLetterSink(Protocol):
    """Delivers quarantined messages."""

    def send(self, batch: DeadLetterBatch) -> None:
        """Durably deliver every record of the batch.

        Must raise if any record was not delivered.
        """
        ...
