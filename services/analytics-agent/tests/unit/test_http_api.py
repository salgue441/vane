import json
import logging
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from vane_agent.adapters.http_api import answer_body, create_app, json_value
from vane_agent.app.service import Outcome, UnknownOptionError, UnknownQueryError
from vane_agent.domain.answer import (
    Answer,
    Caveat,
    Clarification,
    ClarificationOption,
    Route,
    UsageTotals,
)
from vane_agent.domain.results import QueryResult
from vane_models.domain.errors import ProviderUnavailableError

QUERY_ID = "a" * 32
ANSWER = Answer(
    Route.ANSWER,
    "1 row.",
    sql="SELECT 1",
    result=QueryResult(("points",), ("DECIMAL(5,2)",), ((Decimal("75.00"),),), False, 1.5),
    caveats=(Caveat.STALE_DATA,),
    attempts=2,
    snapshot_run_id="run",
    usage=UsageTotals(2, 10, 4, 3.0, priced_cost=Decimal("0.000060")),
)
BACK = Answer(
    Route.CLARIFY,
    "What do you mean?",
    clarification=Clarification("What do you mean?", (ClarificationOption("a", "A"),)),
)


class FakeAgent:
    def __init__(self) -> None:
        self.result: Callable[[], Outcome] = lambda: Outcome(QUERY_ID, ANSWER)
        self.asked: list[str] = []
        self.chosen: list[tuple[str, str]] = []

    def ask(self, question: str) -> Outcome:
        self.asked.append(question)
        return self.result()

    def clarify(self, query_id: str, option: str) -> Outcome:
        self.chosen.append((query_id, option))
        return self.result()


def raising(error: Exception) -> Callable[[], Outcome]:
    def fail() -> Outcome:
        raise error

    return fail


@pytest.fixture
def agent() -> FakeAgent:
    return FakeAgent()


@pytest.fixture
def client(agent: FakeAgent) -> Iterator[TestClient]:
    app = create_app(agent, status=lambda: {"snapshot_run_id": "run"}, max_body_bytes=2000)
    with TestClient(app, base_url="http://localhost", raise_server_exceptions=False) as opened:
        yield opened


def test_a_question_gets_an_answer(client: TestClient, agent: FakeAgent) -> None:
    response = client.post("/query", json={"question": "Who won?"})

    assert response.status_code == 200
    assert response.json() == {
        "query_id": QUERY_ID,
        "route": "answer",
        "text": "1 row.",
        "sql": "SELECT 1",
        "result": {
            "columns": ["points"],
            "types": ["DECIMAL(5,2)"],
            "rows": [["75.00"]],
            "truncated": False,
            "elapsed_ms": 1.5,
        },
        "caveats": ["stale_data"],
        "attempts": 2,
        "snapshot_run_id": "run",
        "clarification": None,
        "usage": {
            "calls": 2,
            "input_tokens": 10,
            "output_tokens": 4,
            "latency_ms": 3.0,
            "cost": "0.000060",
        },
    }
    assert agent.asked == ["Who won?"]


def test_an_ambiguous_question_gets_options(client: TestClient, agent: FakeAgent) -> None:
    agent.result = lambda: Outcome(QUERY_ID, BACK)

    body = client.post("/query", json={"question": "fastest?"}).json()

    assert (body["route"], body["query_id"], body["result"]) == ("clarify", QUERY_ID, None)
    assert body["clarification"] == {
        "question": "What do you mean?",
        "options": [{"label": "a", "meaning": "A"}],
    }


def test_a_chosen_option_resumes_the_question(client: TestClient, agent: FakeAgent) -> None:
    response = client.post(f"/query/{QUERY_ID}/clarify", json={"option": "a"})

    assert response.status_code == 200
    assert agent.chosen == [(QUERY_ID, "a")]


@pytest.mark.parametrize(
    ("error", "status", "fragment"),
    [
        (UnknownQueryError(QUERY_ID), 404, "no question is waiting"),
        (UnknownOptionError(("a", "b")), 422, "choose one of: a, b"),
        (ProviderUnavailableError("http://secret-host refused"), 503, "model is unavailable"),
        (RuntimeError("boom at /srv/secret/path.py"), 500, "internal error"),
    ],
)
def test_failures_are_reported_without_internals(
    client: TestClient, agent: FakeAgent, error: Exception, status: int, fragment: str
) -> None:
    agent.result = raising(error)

    response = client.post(f"/query/{QUERY_ID}/clarify", json={"option": "a"})

    assert response.status_code == status
    assert fragment in response.json()["error"]
    assert response.json()["request_id"] == response.headers["x-request-id"]
    for leak in ("secret", "Traceback", "RuntimeError", 'File "'):
        assert leak not in response.text


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"question": 5},
        {"question": "x" * 1900, "extra": 1},
        {"query": "who"},
    ],
)
def test_a_malformed_request_is_refused_without_echoing_it(
    client: TestClient, agent: FakeAgent, body: dict[str, object]
) -> None:
    response = client.post("/query", json=body)

    assert response.status_code == 422
    assert response.json()["error"] == "invalid request"
    assert "xxx" not in response.text
    assert agent.asked == []


def test_a_body_over_the_size_limit_is_refused(client: TestClient, agent: FakeAgent) -> None:
    response = client.post("/query", json={"question": "x" * 3000})

    assert response.status_code == 413
    assert agent.asked == []


def test_a_streamed_body_over_the_limit_is_refused_too(
    client: TestClient, agent: FakeAgent
) -> None:
    chunks = iter([b'{"question": "', b"x" * 1500, b"x" * 1500, b'"}'])

    response = client.post("/query", content=chunks, headers={"content-type": "application/json"})

    assert response.status_code == 413
    assert agent.asked == []


@pytest.mark.parametrize("query_id", ["short", "Z" * 32, "a" * 33])
def test_only_well_formed_query_ids_are_looked_up(
    client: TestClient, agent: FakeAgent, query_id: str
) -> None:
    response = client.post(f"/query/{query_id}/clarify", json={"option": "a"})

    assert response.status_code == 422
    assert agent.chosen == []


def test_the_health_check_reports_the_data(client: TestClient) -> None:
    assert client.get("/health").json() == {"status": "ok", "snapshot_run_id": "run"}


def test_the_request_id_reaches_the_log_and_the_response(
    client: TestClient, agent: FakeAgent, caplog: pytest.LogCaptureFixture
) -> None:
    agent.result = raising(RuntimeError("boom"))

    with caplog.at_level(logging.ERROR):
        response = client.post(
            "/query", json={"question": "q"}, headers={"X-Request-ID": "trace-123"}
        )

    assert response.headers["x-request-id"] == "trace-123"
    assert any(getattr(r, "request_id", None) == "trace-123" for r in caplog.records)


def test_a_strange_request_id_is_replaced(client: TestClient) -> None:
    response = client.get("/health", headers={"X-Request-ID": "bad id\twith spaces"})

    assert response.headers["x-request-id"].isalnum()


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (True, True),
        (3, 3),
        (1.5, 1.5),
        (float("nan"), "nan"),
        (float("inf"), "inf"),
        ("a", "a"),
        (Decimal("1.50"), "1.50"),
        (date(2024, 3, 2), "2024-03-02"),
        (datetime(2024, 3, 2, 1, 2), "2024-03-02T01:02:00"),
        (timedelta(seconds=90), "0:01:30"),
        (UUID(int=1), "00000000-0000-0000-0000-000000000001"),
        (b"\x00\xff", "00ff"),
        ([Decimal(1), None], ["1", None]),
        ((1, 2), [1, 2]),
        ({"a": date(2024, 1, 1), 2: 3}, {"a": "2024-01-01", "2": 3}),
    ],
)
def test_every_value_duckdb_returns_becomes_json(value: object, expected: object) -> None:
    assert json_value(value) == expected
    json.dumps(json_value(value), allow_nan=False)


def test_an_unknown_cost_is_null() -> None:
    answer = Answer(Route.ANSWER, "t", usage=UsageTotals(1, 10, 4, 3.0, unpriced_calls=1))

    assert answer_body(Outcome("q", answer))["usage"]["cost"] is None
