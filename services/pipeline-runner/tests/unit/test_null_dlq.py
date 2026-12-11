from vane_runner.adapters.null_dlq import NullDlqCounter


def test_a_runner_without_an_object_store_reports_no_dead_letters() -> None:
    assert NullDlqCounter().counts() == {}
