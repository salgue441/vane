import pytest

from vane_models.domain.urls import validate_http_url


@pytest.mark.parametrize("url", ["http://localhost:11434", "https://api.example.com/v1"])
def test_accepts_http_and_https(url: str) -> None:
    assert validate_http_url(url) == url


def test_strips_trailing_slash() -> None:
    assert validate_http_url("http://h:1/v1/") == "http://h:1/v1"


@pytest.mark.parametrize(
    "url", ["ftp://h/x", "file:///etc/passwd", "localhost:11434", "http://", ""]
)
def test_rejects_other_schemes_and_missing_hosts(url: str) -> None:
    with pytest.raises(ValueError, match="http"):
        validate_http_url(url)
