"""A web page open in a browser on the same machine must not drive the local API.

It could try a cross-site form post (a "simple request" needs no preflight),
or rebind a name it controls to 127.0.0.1 and talk to the API as if same-origin.
"""

from collections.abc import Sequence

import pytest
from fastapi.testclient import TestClient

from vane_agent.adapters.http_api import create_app
from vane_agent.app.service import Outcome
from vane_agent.domain.answer import Answer, Route

TOKEN = "s3cret-token"  # noqa: S105 - a test value
QUERY_ID = "a" * 32
BEARER = {"Authorization": f"Bearer {TOKEN}"}
POSTS = [("/query", {"question": "q"}), (f"/query/{QUERY_ID}/clarify", {"option": "a"})]


class FakeAgent:
    def __init__(self) -> None:
        self.calls = 0

    def ask(self, question: str) -> Outcome:
        self.calls += 1
        return Outcome(QUERY_ID, Answer(Route.ANSWER, question))

    def clarify(self, query_id: str, option: str) -> Outcome:
        self.calls += 1
        return Outcome(query_id, Answer(Route.ANSWER, option))


def client(
    agent: FakeAgent,
    *,
    token: str | None = None,
    extra_hosts: Sequence[str] = (),
    host: str = "localhost",
) -> TestClient:
    app = create_app(agent, status=dict, token=token, extra_hosts=extra_hosts)
    return TestClient(app, base_url=f"http://{host}")


@pytest.mark.parametrize(
    "host",
    ["localhost", "127.0.0.1", "[::1]", "localhost:58080", "[::1]:58080", "analytics-agent:8080"],
)
def test_local_names_are_served(host: str) -> None:
    response = client(FakeAgent()).get("/health", headers={"Host": host})

    assert response.status_code == 200


@pytest.mark.parametrize(
    "host",
    ["attacker.example", "localhost.attacker.example", "127.0.0.1.nip.io", "[::1].evil", "0.0.0.0"],  # noqa: S104 - refused
)
def test_a_rebound_name_is_refused_before_anything_runs(host: str) -> None:
    agent = FakeAgent()

    response = client(agent).post("/query", json={"question": "q"}, headers={"Host": host})

    assert response.status_code == 400
    assert agent.calls == 0


def test_more_hosts_can_be_allowed() -> None:
    allowed = client(FakeAgent(), extra_hosts=["agent.internal"], host="agent.internal")

    assert allowed.get("/health").status_code == 200


@pytest.mark.parametrize(
    "content_type",
    [
        "text/plain",
        "application/x-www-form-urlencoded",
        "multipart/form-data; boundary=x",
        "application/jsonp",
        "",
    ],
)
@pytest.mark.parametrize(("path", "_body"), POSTS)
def test_a_post_that_is_not_json_is_refused(
    path: str, _body: dict[str, str], content_type: str
) -> None:
    agent = FakeAgent()

    response = client(agent).post(
        path, content=b'{"question": "q"}', headers={"Content-Type": content_type}
    )

    assert response.status_code == 415
    assert agent.calls == 0


def test_a_post_with_no_content_type_is_refused() -> None:
    assert client(FakeAgent()).post("/query", content=b"{}").status_code == 415


def test_a_charset_parameter_is_fine() -> None:
    response = client(FakeAgent()).post(
        "/query",
        content=b'{"question": "q"}',
        headers={"Content-Type": "Application/JSON; charset=utf-8"},
    )

    assert response.status_code == 200


@pytest.mark.parametrize(("path", "body"), POSTS)
@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer wrong", f"Basic {TOKEN}", TOKEN, f"Bearer {TOKEN}x", "Bearer é"],
)
def test_with_a_token_a_request_needs_it(
    path: str, body: dict[str, str], authorization: str | None
) -> None:
    agent = FakeAgent()
    headers = [] if authorization is None else [(b"Authorization", authorization.encode())]

    response = client(agent, token=TOKEN).post(path, json=body, headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert TOKEN not in response.text
    assert agent.calls == 0


@pytest.mark.parametrize(("path", "body"), POSTS)
def test_the_right_token_is_accepted(path: str, body: dict[str, str]) -> None:
    response = client(FakeAgent(), token=TOKEN).post(path, json=body, headers=BEARER)

    assert response.status_code == 200


@pytest.mark.parametrize("path", ["/docs", "/openapi.json", "/nothing-here"])
def test_every_other_route_needs_the_token_too(path: str) -> None:
    assert client(FakeAgent(), token=TOKEN).get(path).status_code == 401


def test_the_health_check_needs_no_token() -> None:
    assert client(FakeAgent(), token=TOKEN).get("/health").status_code == 200
    assert client(FakeAgent(), token=TOKEN).post("/health", json={}).status_code == 401


def test_without_a_token_none_is_asked_for() -> None:
    assert client(FakeAgent()).post("/query", json={"question": "q"}).status_code == 200


def test_refusals_carry_the_request_id() -> None:
    response = client(FakeAgent(), token=TOKEN).post("/query", json={"question": "q"})

    assert response.json()["request_id"] == response.headers["x-request-id"]
