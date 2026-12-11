"""The HTTP API.

``POST /query`` asks a question and returns an answer, or a question back with
options; ``POST /query/{id}/clarify`` picks one; ``GET /health`` says the
service is up and which data it reads. Bodies are size-limited, every request
has an id that appears in the response and the logs, and an error never carries
a stack trace or an internal message.

There are no user accounts. What the API does defend against is a web page,
open in a browser on the same machine, driving it:

- only local ``Host`` names are served, so a name rebound to 127.0.0.1 is
  refused;
- a ``POST`` must be ``application/json``, which a browser will not send across
  sites without asking first (and the API grants no cross-origin access);
- when a token is configured, everything but ``GET /health`` requires it.
"""

import hmac
import logging
import math
import re
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from datetime import date, datetime, time
from typing import Annotated, Any, Protocol

from fastapi import FastAPI, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from vane_agent.app.service import Outcome, UnknownOptionError, UnknownQueryError
from vane_agent.domain.answer import Answer
from vane_models.domain.errors import ModelError

logger = logging.getLogger(__name__)

REQUEST_ID: ContextVar[str] = ContextVar("request_id", default="-")
"""Id of the request being served, for log lines."""

LOCAL_HOSTS = ("localhost", "127.0.0.1", "[::1]", "analytics-agent")
"""``Host`` names always served: loopback and the Compose service name."""

_REQUEST_ID_HEADER = b"x-request-id"
_VALID_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")
_QUERY_ID = r"^[0-9a-f]{32}$"
_LONGEST_QUESTION = 4000
"""A hard ceiling; the configurable, lower limit is applied by the agent."""


class Agent(Protocol):
    """What the API needs of the agent service."""

    def ask(self, question: str) -> Outcome:
        """Answer a question or ask one back."""
        ...

    def clarify(self, query_id: str, option: str) -> Outcome:
        """Resume a question with the chosen option."""
        ...


class QueryBody(BaseModel):
    """Body of ``POST /query``."""

    model_config = ConfigDict(extra="forbid", strict=True)

    question: Annotated[str, Field(max_length=_LONGEST_QUESTION)]


class ClarifyBody(BaseModel):
    """Body of ``POST /query/{id}/clarify``."""

    model_config = ConfigDict(extra="forbid", strict=True)

    option: Annotated[str, Field(min_length=1, max_length=100)]


class RequestIdFilter(logging.Filter):
    """Adds ``request_id`` to log records, for use in a format string."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Annotate ``record``; nothing is filtered out."""
        if not hasattr(record, "request_id"):
            record.request_id = REQUEST_ID.get()
        return True


class _Envelope:
    """Middleware: assigns the request id, bounds the body and hides crashes."""

    def __init__(self, app: ASGIApp, max_body_bytes: int) -> None:
        self._app = app
        self._max_body_bytes = max_body_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        request_id = _request_id(scope)
        REQUEST_ID.set(request_id)
        started = False

        async def tagged(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
                headers = [*message.get("headers", []), (_REQUEST_ID_HEADER, request_id.encode())]
                message = {**message, "headers": headers}
            await send(message)

        body = await self._read(receive)
        if body is None:
            await _error(413, "the request body is too large")(scope, receive, tagged)
            return
        try:
            await self._app(scope, _replay(body, receive), tagged)
        except Exception:
            logger.exception("request failed", extra={"request_id": request_id})
            if not started:
                await _error(500, "internal error")(scope, receive, tagged)

    async def _read(self, receive: Receive) -> bytes | None:
        """Read the whole body, or ``None`` as soon as it is over the limit."""
        body = bytearray()
        more = True
        while more:
            message = await receive()
            body += message.get("body", b"")
            more = message.get("more_body", False)
            if len(body) > self._max_body_bytes:
                return None
        return bytes(body)


class _Gate:
    """Middleware: requires the token, if there is one, and JSON on every ``POST``."""

    def __init__(self, app: ASGIApp, token: str | None) -> None:
        self._app = app
        self._expected = None if token is None else f"Bearer {token}".encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        headers = dict(scope["headers"])
        refusal = None
        if not self._authorised(scope, headers.get(b"authorization", b"")):
            refusal = _error(401, "a valid bearer token is required")
            refusal.headers["WWW-Authenticate"] = "Bearer"
        elif scope["method"] == "POST" and not _is_json(headers.get(b"content-type", b"")):
            refusal = _error(415, "the Content-Type must be application/json")
        await (refusal or self._app)(scope, receive, send)

    def _authorised(self, scope: Scope, given: bytes) -> bool:
        if self._expected is None:
            return True
        if scope["method"] == "GET" and scope["path"] == "/health":
            return True
        # Takes the same time however much of the token is right.
        return hmac.compare_digest(given, self._expected)


def create_app(
    agent: Agent,
    *,
    status: Callable[[], Mapping[str, object]],
    max_body_bytes: int = 16_384,
    token: str | None = None,
    extra_hosts: Sequence[str] = (),
) -> FastAPI:
    """Build the application.

    Args:
        agent: Answers the questions.
        status: Extra fields of the health response.
        max_body_bytes: Largest request body accepted.
        token: Bearer token required on every route but ``GET /health``;
            ``None`` requires none.
        extra_hosts: ``Host`` names served besides :data:`LOCAL_HOSTS`.

    Returns:
        The ASGI application.

    """
    app = FastAPI(title="Vane analytics agent")
    # The last one added runs first: envelope, then host, then token and type.
    app.add_middleware(_Gate, token=token)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=[*LOCAL_HOSTS, *extra_hosts], www_redirect=False
    )
    app.add_middleware(_Envelope, max_body_bytes=max_body_bytes)
    _handle_errors(app)

    @app.post("/query")
    def query(body: QueryBody) -> dict[str, Any]:
        return answer_body(agent.ask(body.question))

    @app.post("/query/{query_id}/clarify")
    def clarify(
        query_id: Annotated[str, Path(pattern=_QUERY_ID)], body: ClarifyBody
    ) -> dict[str, Any]:
        return answer_body(agent.clarify(query_id, body.option))

    @app.get("/health")
    def health() -> dict[str, object]:
        return {"status": "ok", **status()}

    return app


def answer_body(outcome: Outcome) -> dict[str, Any]:
    """Render an outcome as the JSON the API returns."""
    answer = outcome.answer
    return {
        "query_id": outcome.query_id,
        "route": answer.route.value,
        "text": answer.text,
        "sql": answer.sql,
        "result": _result_body(answer),
        "caveats": [caveat.value for caveat in answer.caveats],
        "attempts": answer.attempts,
        "snapshot_run_id": answer.snapshot_run_id,
        "clarification": _clarification_body(answer),
        "usage": {
            "calls": answer.usage.calls,
            "input_tokens": answer.usage.input_tokens,
            "output_tokens": answer.usage.output_tokens,
            "latency_ms": answer.usage.latency_ms,
            "cost": None if answer.usage.cost is None else format(answer.usage.cost, "f"),
        },
    }


def json_value(value: object) -> object:
    """Turn a value from a result row into something JSON can hold.

    Decimals become strings so that no digit is lost; so do the floats JSON
    has no spelling for.
    """
    if isinstance(value, list | tuple):
        return [json_value(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): json_value(item) for key, item in value.items()}
    return _scalar(value)


def _scalar(value: object) -> object:
    if value is None or isinstance(value, bool | int | str):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    if isinstance(value, date | datetime | time):
        return value.isoformat()
    return value.hex() if isinstance(value, bytes) else str(value)


def _result_body(answer: Answer) -> dict[str, Any] | None:
    result = answer.result
    if result is None:
        return None
    return {
        "columns": list(result.columns),
        "types": list(result.types),
        "rows": [json_value(row) for row in result.rows],
        "truncated": result.truncated,
        "elapsed_ms": result.elapsed_ms,
    }


def _clarification_body(answer: Answer) -> dict[str, Any] | None:
    back = answer.clarification
    if back is None:
        return None
    return {
        "question": back.question,
        "options": [{"label": o.label, "meaning": o.meaning} for o in back.options],
    }


def _handle_errors(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def invalid(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return _error(422, "invalid request")

    @app.exception_handler(UnknownQueryError)
    async def unknown_query(_request: Request, _exc: UnknownQueryError) -> JSONResponse:
        return _error(404, "no question is waiting under that id")

    @app.exception_handler(UnknownOptionError)
    async def unknown_option(_request: Request, error: UnknownOptionError) -> JSONResponse:
        return _error(422, str(error))

    @app.exception_handler(ModelError)
    async def model_down(_request: Request, error: ModelError) -> JSONResponse:
        logger.error("a model call failed: %s: %s", type(error).__name__, error)
        return _error(503, "a model is unavailable; try again later")


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message, "request_id": REQUEST_ID.get()}, status_code=status)


def _is_json(content_type: bytes) -> bool:
    return content_type.split(b";")[0].strip().lower() == b"application/json"


def _request_id(scope: Scope) -> str:
    given = dict(scope["headers"]).get(_REQUEST_ID_HEADER, b"").decode("latin-1")
    return given if _VALID_REQUEST_ID.fullmatch(given) else uuid.uuid4().hex[:16]


def _replay(body: bytes, receive: Receive) -> Receive:
    sent = False

    async def replayed() -> Message:
        nonlocal sent
        if sent:
            return await receive()
        sent = True
        return {"type": "http.request", "body": body, "more_body": False}

    return replayed
