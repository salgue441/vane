from vane_consumer.domain.messages import TopicPartition
from vane_consumer.domain.offsets import OffsetTracker

P0 = TopicPartition("vane.f1.circuits", 0)
P1 = TopicPartition("vane.f1.circuits", 1)


def test_nothing_is_ready_before_any_message_is_resolved() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 5)
    assert tracker.ready() == {}


def test_a_resolved_message_makes_the_next_offset_ready() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 5)
    tracker.resolve(P0, 5)
    assert tracker.ready() == {P0: 6}


def test_an_unresolved_message_blocks_the_later_ones() -> None:
    tracker = OffsetTracker()
    for offset in (1, 2, 3):
        tracker.track(P0, offset)
    tracker.resolve(P0, 2)
    tracker.resolve(P0, 3)
    assert tracker.ready() == {}


def test_resolving_the_blocker_releases_everything_before_the_next_gap() -> None:
    tracker = OffsetTracker()
    for offset in (1, 2, 3, 4):
        tracker.track(P0, offset)
    tracker.resolve(P0, 2)
    tracker.resolve(P0, 4)
    tracker.resolve(P0, 1)
    assert tracker.ready() == {P0: 3}


def test_offset_gaps_in_the_log_do_not_block() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 10)
    tracker.track(P0, 14)
    tracker.resolve(P0, 10)
    tracker.resolve(P0, 14)
    assert tracker.ready() == {P0: 15}


def test_partitions_are_tracked_independently() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.track(P1, 0)
    tracker.resolve(P1, 0)
    assert tracker.ready() == {P1: 1}


def test_ready_repeats_until_the_commit_is_confirmed() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.resolve(P0, 0)
    first = tracker.ready()
    assert tracker.ready() == first


def test_confirming_a_commit_clears_the_position() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.resolve(P0, 0)
    tracker.confirm(tracker.ready())
    assert tracker.ready() == {}


def test_a_position_that_advanced_after_the_snapshot_stays_ready() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.resolve(P0, 0)
    snapshot = tracker.ready()
    tracker.track(P0, 1)
    tracker.resolve(P0, 1)
    tracker.confirm(snapshot)
    assert tracker.ready() == {P0: 2}


def test_pending_counts_unresolved_messages() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.track(P0, 1)
    tracker.resolve(P0, 0)
    assert tracker.pending == 1


def test_tracking_an_offset_twice_is_ignored() -> None:
    tracker = OffsetTracker()
    tracker.track(P0, 0)
    tracker.track(P0, 0)
    tracker.resolve(P0, 0)
    assert tracker.pending == 0
    assert tracker.ready() == {P0: 1}
