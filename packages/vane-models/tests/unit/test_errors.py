import pytest

from vane_models.domain.errors import (
    ModelError,
    ModelOutputError,
    ModelTimeoutError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)


@pytest.mark.parametrize(
    ("error", "retryable"),
    [
        (ProviderUnavailableError("down"), True),
        (ProviderRateLimitedError("slow down"), True),
        (ModelTimeoutError("late"), True),
        (ProviderRequestError("bad request"), False),
        (ModelOutputError("not json"), False),
    ],
)
def test_retryable_flag(error: ModelError, retryable: bool) -> None:
    assert isinstance(error, ModelError)
    assert error.retryable is retryable


def test_rate_limit_carries_retry_after() -> None:
    assert ProviderRateLimitedError("x", retry_after=2.5).retry_after == 2.5
    assert ProviderRateLimitedError("x").retry_after is None


def test_request_error_carries_status() -> None:
    assert ProviderRequestError("x", status_code=404).status_code == 404
