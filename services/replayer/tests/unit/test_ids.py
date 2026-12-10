from uuid import UUID

from vane_replayer.domain.ids import VANE_NAMESPACE, derive_id


def test_namespace_is_pinned() -> None:
    assert UUID("4b5a5ac7-af89-572f-8833-9fcc31501a66") == VANE_NAMESPACE


def test_id_is_stable_for_a_source_reference() -> None:
    assert derive_id("driver_NNme7ruE") == UUID("2044b1f2-5abc-5f4a-8ee9-ae1efec04e39")


def test_different_references_give_different_ids() -> None:
    assert derive_id("driver_a") != derive_id("driver_b")
