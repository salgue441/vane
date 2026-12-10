import io
from pathlib import Path
from urllib.request import Request

import pytest

from vane_replayer.adapters.http_client import UrllibHttpClient


class Recorder:
    def __init__(self, body: bytes) -> None:
        self.body = body
        self.requests: list[Request] = []

    def __call__(self, request: Request, timeout: float) -> io.BytesIO:
        assert timeout > 0
        self.requests.append(request)
        return io.BytesIO(self.body)


def test_get_json_sends_the_user_agent_and_parses_the_body() -> None:
    recorder = Recorder(b'{"delay_days": 14}')

    payload = UrllibHttpClient("vane/0.1", recorder).get_json("https://example.test/list")

    assert payload == {"delay_days": 14}
    assert recorder.requests[0].get_header("User-agent") == "vane/0.1"


def test_download_streams_the_body_to_the_destination(tmp_path: Path) -> None:
    recorder = Recorder(b"x" * 3_000_000)
    target = tmp_path / "dump.zip"

    UrllibHttpClient("vane/0.1", recorder).download("https://example.test/dump", target)

    assert target.read_bytes() == b"x" * 3_000_000
    assert recorder.requests[0].get_header("User-agent") == "vane/0.1"


def test_get_json_rejects_a_body_that_is_not_an_object() -> None:
    with pytest.raises(ValueError, match="JSON object"):
        UrllibHttpClient("vane/0.1", Recorder(b"[1]")).get_json("https://example.test/list")


@pytest.mark.parametrize(
    "url", ["http://example.test/x", "file:///etc/passwd", "ftp://example.test"]
)
def test_only_https_urls_are_fetched(url: str) -> None:
    recorder = Recorder(b"{}")

    with pytest.raises(ValueError, match="https"):
        UrllibHttpClient("vane/0.1", recorder).get_json(url)

    assert recorder.requests == []
