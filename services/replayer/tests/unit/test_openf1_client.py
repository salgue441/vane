"""The OpenF1 client: URLs, pacing within the rate limit, and retries."""

import io
import json
from datetime import UTC, datetime
from email.message import Message
from typing import IO
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from vane_replayer.adapters.openf1_http import OpenF1Client
from vane_replayer.ports.openf1 import OpenF1Error
from vane_replayer.testing import RecordingSleeper


class ManualClock:
    """Moves only when told to."""

    def __init__(self) -> None:
        self.now = 100.0

    def monotonic(self) -> float:
        return self.now


class Server:
    """Answers each request with the next scripted reply."""

    def __init__(self, *replies: object) -> None:
        self.replies = list(replies)
        self.requests: list[Request] = []

    def __call__(self, request: Request, timeout: float) -> IO[bytes]:  # noqa: ARG002 - Opener
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return io.BytesIO(json.dumps(reply).encode())


def error(code: int, retry_after: str | None = None) -> HTTPError:
    headers = Message()
    if retry_after:
        headers["Retry-After"] = retry_after
    return HTTPError("https://api.openf1.org", code, "no", headers, None)


def client(server: Server, sleeper: RecordingSleeper | None = None) -> OpenF1Client:
    return OpenF1Client(
        "vane/9.9", sleeper=sleeper or RecordingSleeper(), clock=ManualClock(), opener=server
    )


def test_a_request_names_the_endpoint_and_its_filters() -> None:
    server = Server([{"a": 1}])

    found = client(server).get("stints", {"session_key": 7})

    assert found == [{"a": 1}]
    [request] = server.requests
    assert request.full_url == "https://api.openf1.org/v1/stints?session_key=7"
    assert request.get_header("User-agent") == "vane/9.9"


def test_a_time_window_is_encoded_as_comparisons() -> None:
    server = Server([])
    window = (datetime(2024, 3, 9, 17, 0, tzinfo=UTC), datetime(2024, 3, 9, 17, 5, tzinfo=UTC))

    client(server).get("car_data", {"session_key": 7}, window)

    assert server.requests[0].full_url == (
        "https://api.openf1.org/v1/car_data?session_key=7"
        "&date%3E=2024-03-09T17%3A00%3A00&date%3C2024-03-09T17%3A05%3A00"
    )


def test_requests_are_spaced_to_stay_within_thirty_a_minute() -> None:
    sleeper = RecordingSleeper()
    api = client(Server([], [], []), sleeper)

    for _ in range(3):
        api.get("stints", {})

    assert sleeper.waits == [pytest.approx(2.1), pytest.approx(2.1)]


def test_no_results_is_an_empty_list() -> None:
    assert client(Server(error(404))).get("stints", {}) == []


@pytest.mark.parametrize("failure", [error(429), error(503), URLError("reset"), TimeoutError()])
def test_a_passing_failure_is_retried(failure: Exception) -> None:
    server = Server(failure, [{"a": 1}])

    assert client(server).get("stints", {}) == [{"a": 1}]
    assert len(server.requests) == 2


def test_the_server_says_how_long_to_wait() -> None:
    sleeper = RecordingSleeper()

    client(Server(error(429, retry_after="30"), []), sleeper).get("stints", {})

    assert 30.0 in sleeper.waits


def test_it_gives_up_after_a_few_attempts() -> None:
    server = Server(*[error(429)] * 6)

    with pytest.raises(OpenF1Error, match="429"):
        client(server).get("stints", {})

    assert len(server.requests) == 6


@pytest.mark.parametrize("code", [401, 403])
def test_a_refusal_explains_what_is_free(code: int) -> None:
    with pytest.raises(OpenF1Error, match="live session"):
        client(Server(error(code))).get("stints", {})


def test_other_client_errors_are_not_retried() -> None:
    server = Server(error(422))

    with pytest.raises(OpenF1Error, match="422"):
        client(server).get("car_data", {})

    assert len(server.requests) == 1


def test_a_reply_that_is_not_a_list_is_an_error() -> None:
    with pytest.raises(OpenF1Error, match="list"):
        client(Server({"detail": "?"})).get("stints", {})
