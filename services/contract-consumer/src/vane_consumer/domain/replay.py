"""Judging a quarantined message again, against the contracts as they are now."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from vane_consumer.domain.bronze import BronzeRow
from vane_consumer.domain.decoding import MessageDecoder, TopicDecoder
from vane_consumer.domain.dlq import DlqRecord
from vane_consumer.domain.envelope import CdcEvent, Tombstone
from vane_consumer.domain.messages import RawMessage
from vane_consumer.domain.normaliser import Normaliser
from vane_consumer.domain.rules import DomainReason, LapNumberRule
from vane_contracts.domain.registry import ContractRegistry
from vane_contracts.domain.result import Valid


@dataclass(frozen=True, slots=True)
class DroppedColumns:
    """Columns the source no longer has, to be ignored in old events.

    An event captured while a column existed still carries it after the column
    is gone. Naming it here is the operator saying the drift is over.
    """

    by_stream: Mapping[str, frozenset[str]]

    @classmethod
    def parse(cls, arguments: Sequence[str], registry: ContractRegistry) -> "DroppedColumns":
        """Read ``STREAM.COLUMN`` arguments.

        Raises:
            ValueError: An argument is malformed, names an unknown stream, or
                names a column the contract expects.

        """
        found: dict[str, set[str]] = {}
        for argument in arguments:
            stream, dot, column = argument.partition(".")
            if not (stream and dot and column):
                raise ValueError(f"{argument!r} is not of the form STREAM.COLUMN")
            if stream not in registry.streams():
                raise ValueError(f"unknown stream {stream!r}")
            if column in registry.model(stream).model_fields:
                raise ValueError(f"{column!r} is part of the contract of {stream!r}")
            found.setdefault(stream, set()).add(column)
        return cls({stream: frozenset(columns) for stream, columns in found.items()})

    def strip(self, stream: str, record: Mapping[str, Any]) -> dict[str, Any]:
        """Return ``record`` without the dropped columns of its stream."""
        gone = self.by_stream.get(stream, frozenset())
        return {name: value for name, value in record.items() if name not in gone}


@dataclass(frozen=True, slots=True)
class Recovered:
    """A quarantined message that now passes."""

    stream: str
    row: BronzeRow


@dataclass(frozen=True, slots=True)
class StillRejected:
    """A quarantined message that stays quarantined, and why."""

    reason: str


class Revalidator:
    """Applies decoding, contracts and domain rules to dead letters."""

    def __init__(
        self,
        registry: ContractRegistry,
        normaliser: Normaliser,
        dropped: DroppedColumns,
        decoder: MessageDecoder | None = None,
    ) -> None:
        """Judge against ``registry``, ignoring the ``dropped`` columns."""
        self._registry = registry
        self._normaliser = normaliser
        self._dropped = dropped
        self._decoder = decoder or TopicDecoder()
        self.lap_numbers = LapNumberRule()

    def judge(self, letter: DlqRecord) -> Recovered | StillRejected:
        """Decide whether ``letter`` can be landed now.

        A message that broke a domain rule is not reconsidered: it is a valid
        record that must not exist, and no contract change alters that. A
        recovered row keeps its offset, LSN and the time it was quarantined,
        so landing it again produces the same bytes.
        """
        if letter.reason in set(DomainReason):
            return StillRejected(letter.reason)
        raw = RawMessage(
            letter.topic, letter.partition, letter.offset, None, letter.payload.encode()
        )
        decoded = self._decoder.decode(raw)
        if not isinstance(decoded, CdcEvent):
            reason = letter.reason if isinstance(decoded, Tombstone) else decoded.reason
            return StillRejected(str(reason))
        return self._validate(letter, decoded)

    def _validate(self, letter: DlqRecord, event: CdcEvent) -> Recovered | StillRejected:
        image = self._dropped.strip(event.stream, event.record)
        event = replace(event, record=image)
        payload = self._normaliser.normalise(event.stream, event.record)
        result = self._registry.validate(event.stream, payload)
        if not isinstance(result, Valid):
            return StillRejected(result.reason.value)
        values = result.record.model_dump()
        if broken := self.lap_numbers.check(event.stream, event.op, values):
            return StillRejected(broken.reason.value)
        row = BronzeRow(
            offset=letter.offset,
            op=event.op,
            lsn=event.lsn,
            source_ts_ms=event.source_ts_ms,
            contract_version=result.version,
            ingested_at=letter.quarantined_at,
            values=values,
        )
        return Recovered(event.stream, row)
