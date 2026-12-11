"""The dead-letter replay: land what passes now, leave the queue as it is.

Replaying is idempotent. The object a recovered row goes to is named after the
dead-letter object it came from and the offsets recovered from it, so a second
run finds it there and writes nothing.
"""

from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from hashlib import blake2b
from pathlib import PurePosixPath

from vane_consumer.domain.bronze import BronzeBatch, BronzeRow
from vane_consumer.domain.dlq import DlqRecord
from vane_consumer.domain.envelope import Op
from vane_consumer.domain.replay import Recovered, Revalidator
from vane_consumer.domain.rules import LAPS_STREAM
from vane_consumer.ports.replay import DlqArchive, LapHistory, ReplayLanding


@dataclass(frozen=True, slots=True)
class ReplayReport:
    """What a replay found and did.

    Attributes:
        scanned: Distinct dead letters examined.
        landed: Rows written by this run, per stream.
        already_landed: Rows an earlier run had written, per stream.
        rejected: Dead letters that still fail, per current reason.

    """

    scanned: int
    landed: Mapping[str, int] = field(default_factory=dict)
    already_landed: Mapping[str, int] = field(default_factory=dict)
    rejected: Mapping[str, int] = field(default_factory=dict)

    def lines(self) -> list[str]:
        """Return the report as printable lines."""
        return [
            f"dead letters scanned: {self.scanned}",
            f"landed: {_counts(self.landed)}",
            f"already landed: {_counts(self.already_landed)}",
            f"still rejected: {_counts(self.rejected)}",
        ]


def _counts(counts: Mapping[str, int]) -> str:
    return " ".join(f"{name}={n}" for name, n in sorted(counts.items())) or "none"


@dataclass(frozen=True, slots=True)
class _Letter:
    source: str
    record: DlqRecord


class DlqReplay:
    """Re-validates every dead letter and lands those that pass."""

    def __init__(
        self,
        archive: DlqArchive,
        landing: ReplayLanding,
        history: LapHistory,
        revalidator: Revalidator,
    ) -> None:
        """Wire the replay to its ports."""
        self._archive = archive
        self._landing = landing
        self._history = history
        self._revalidator = revalidator

    def run(self) -> ReplayReport:
        """Replay the whole queue."""
        self._remember_laps()
        letters = list(self._letters())
        rejected: Counter[str] = Counter()
        groups: dict[tuple[str, str], list[tuple[DlqRecord, BronzeRow]]] = defaultdict(list)
        for letter in letters:
            verdict = self._revalidator.judge(letter.record)
            if isinstance(verdict, Recovered):
                groups[(letter.source, verdict.stream)].append((letter.record, verdict.row))
            else:
                rejected[verdict.reason] += 1
        landed: Counter[str] = Counter()
        present: Counter[str] = Counter()
        for (source, stream), recovered in groups.items():
            counter = landed if self._land(source, stream, recovered) else present
            counter[stream] += len(recovered)
        return ReplayReport(len(letters), dict(landed), dict(present), dict(rejected))

    def _remember_laps(self) -> None:
        for op, record in self._history.laps():
            self._revalidator.lap_numbers.check(LAPS_STREAM, Op(op), record)

    def _letters(self) -> Iterator[_Letter]:
        """Yield each quarantined message once, in the order the broker had them."""
        found: dict[tuple[str, int, int], _Letter] = {}
        for key in sorted(self._archive.keys()):
            for record in self._archive.read(key):
                position = (record.topic, record.partition, record.offset)
                found.setdefault(position, _Letter(key, record))
        for position in sorted(found):
            yield found[position]

    def _land(self, source: str, stream: str, recovered: list[tuple[DlqRecord, BronzeRow]]) -> bool:
        """Write the rows unless an earlier run did; report whether this run wrote."""
        first = recovered[0][0]
        rows = tuple(row for _, row in recovered)
        key = replay_key(source, stream, rows)
        if self._landing.exists(key):
            return False
        batch = BronzeBatch(stream, first.topic, first.partition, first.quarantined_at, rows)
        self._landing.write(key, batch)
        return True


def replay_key(source: str, stream: str, rows: tuple[BronzeRow, ...]) -> str:
    """Name the Bronze object of the rows recovered from one dead-letter object.

    ``<stream>/<dt=…>/replay-<dead-letter object>-<digest of offsets>.parquet``
    """
    path = PurePosixPath(source)
    offsets = ",".join(str(row.offset) for row in rows).encode()
    digest = blake2b(offsets, digest_size=6).hexdigest()
    return f"{stream}/{path.parent.name}/replay-{path.stem}-{digest}.parquet"
