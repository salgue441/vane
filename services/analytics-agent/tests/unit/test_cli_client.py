import json
from collections.abc import Callable, Iterator
from typing import Any

import httpx
import pytest

from vane_agent.adapters.cli_client import ask

ANSWERED = {
    "query_id": "a" * 32,
    "route": "answer",
    "text": "1 row.\n\n| wins |\n|---|\n| 3 |",
    "sql": "SELECT 3 AS wins",
    "attempts": 1,
    "snapshot_run_id": "run-1",
    "clarification": None,
}
ASKED_BACK = {
    "query_id": "a" * 32,
    "route": "clarify",
    "text": 'What do you mean by "fastest"?',
    "sql": None,
    "attempts": 0,
    "snapshot_run_id": None,
    "clarification": {
        "question": 'What do you mean by "fastest"?',
        "options": [
            {"label": "fastest lap", "meaning": "One lap."},
            {"label": "race pace", "meaning": "The median."},
        ],
    },
}


class Server:
    def __init__(self, *replies: dict[str, Any] | httpx.Response | Exception) -> None:
        self.replies = list(replies)
        self.requests: list[tuple[str, Any]] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.url.path, json.loads(request.content)))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply if isinstance(reply, httpx.Response) else httpx.Response(200, json=reply)


class Terminal:
    def __init__(self, *typed: str) -> None:
        self._typed: Iterator[str] = iter(typed)
        self.shown = ""

    def read(self, prompt: str) -> str:
        self.shown += prompt
        try:
            return next(self._typed)
        except StopIteration:
            raise EOFError from None

    def write(self, text: str) -> None:
        self.shown += text + "\n"


def run(
    server: Callable[[httpx.Request], httpx.Response],
    terminal: Terminal,
    *,
    option: str | None = None,
    as_json: bool = False,
) -> int:
    return ask(
        "Who?",
        url="http://agent",
        option=option,
        as_json=as_json,
        read=terminal.read,
        write=terminal.write,
        transport=httpx.MockTransport(server),
    )


def test_an_answer_is_printed_with_its_sql() -> None:
    server, terminal = Server(ANSWERED), Terminal()

    assert run(server, terminal) == 0
    assert "| 3 |" in terminal.shown
    assert "SELECT 3 AS wins" in terminal.shown
    assert "run-1" in terminal.shown
    assert server.requests == [("/query", {"question": "Who?"})]


@pytest.mark.parametrize("typed", ["2", "race pace", " RACE PACE "])
def test_a_clarification_is_asked_interactively(typed: str) -> None:
    server, terminal = Server(ASKED_BACK, ANSWERED), Terminal(typed)

    assert run(server, terminal) == 0
    assert "1) fastest lap - One lap." in terminal.shown
    assert server.requests[1] == (f"/query/{'a' * 32}/clarify", {"option": "race pace"})


def test_a_wrong_choice_is_asked_again() -> None:
    server, terminal = Server(ASKED_BACK, ANSWERED), Terminal("9", "nope", "1")

    assert run(server, terminal) == 0
    assert server.requests[1][1] == {"option": "fastest lap"}


def test_an_option_can_be_given_up_front() -> None:
    server, terminal = Server(ASKED_BACK, ANSWERED), Terminal()

    assert run(server, terminal, option="race pace") == 0
    assert server.requests[1][1] == {"option": "race pace"}


def test_without_anyone_to_choose_the_command_fails() -> None:
    server, terminal = Server(ASKED_BACK), Terminal()

    assert run(server, terminal) == 2
    assert "--option" in terminal.shown


def test_the_raw_reply_can_be_printed() -> None:
    terminal = Terminal()

    run(Server(ANSWERED), terminal, as_json=True)

    assert json.loads(terminal.shown) == ANSWERED


@pytest.mark.parametrize(
    ("reply", "fragment"),
    [
        (httpx.Response(503, json={"error": "a model is unavailable"}), "a model is unavailable"),
        (httpx.Response(502, text="Bad Gateway"), "HTTP 502"),
        (httpx.ConnectError("refused"), "cannot reach the agent at http://agent"),
        (httpx.ReadTimeout("slow"), "cannot reach the agent"),
    ],
)
def test_failures_are_explained(reply: httpx.Response | Exception, fragment: str) -> None:
    terminal = Terminal()

    assert run(Server(reply), terminal) == 1
    assert fragment in terminal.shown


@pytest.mark.parametrize(("token", "header"), [("t0k", "Bearer t0k"), (None, None)])
def test_the_token_is_sent_when_there_is_one(token: str | None, header: str | None) -> None:
    seen: list[str | None] = []

    def server(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json=ASKED_BACK if len(seen) == 1 else ANSWERED)

    ask(
        "Who?",
        url="http://agent",
        token=token,
        option="race pace",
        write=lambda _: None,
        transport=httpx.MockTransport(server),
    )

    assert seen == [header, header]
