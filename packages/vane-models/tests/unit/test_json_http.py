from collections.abc import Callable

import httpx
import pytest

from vane_models.adapters.http import JsonHttp
from vane_models.domain.errors import (
    ModelOutputError,
    ModelTimeoutError,
    ProviderRateLimitedError,
    ProviderRequestError,
    ProviderUnavailableError,
)


def _http(handler: httpx.MockTransport | None = None, **kwargs: object) -> JsonHttp:
    transport = handler or httpx.MockTransport(lambda _: httpx.Response(200, json={"ok": 1}))
    return JsonHttp("http://host:1/base", timeout_seconds=5, transport=transport, **kwargs)  # type: ignore[arg-type]


def _with(handler: Callable[[httpx.Request], httpx.Response]) -> JsonHttp:
    return _http(httpx.MockTransport(handler))


def test_posts_json_and_returns_object() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"echo": request.content.decode()})

    result = _with(handler).post("/x", {"a": 1})
    assert str(seen[0].url) == "http://host:1/base/x"
    assert result == {"echo": '{"a":1}'}


def test_sends_configured_headers() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    http = JsonHttp(
        "http://h",
        timeout_seconds=1,
        headers={"Authorization": "Bearer k"},
        transport=httpx.MockTransport(handler),
    )
    http.post("/x", {})
    assert seen[0].headers["authorization"] == "Bearer k"


def test_rejects_non_http_base_url() -> None:
    with pytest.raises(ValueError, match="http"):
        JsonHttp("ftp://h", timeout_seconds=1)


@pytest.mark.parametrize("status", [500, 502, 503])
def test_server_errors_are_unavailable(status: int) -> None:
    with pytest.raises(ProviderUnavailableError):
        _with(lambda _: httpx.Response(status, text="boom")).post("/x", {})


def test_rate_limit_carries_retry_after() -> None:
    response = httpx.Response(429, headers={"Retry-After": "7"})
    with pytest.raises(ProviderRateLimitedError) as info:
        _with(lambda _: response).post("/x", {})
    assert info.value.retry_after == 7.0


def test_rate_limit_without_header() -> None:
    with pytest.raises(ProviderRateLimitedError) as info:
        _with(lambda _: httpx.Response(429)).post("/x", {})
    assert info.value.retry_after is None


def test_rate_limit_with_unparseable_header() -> None:
    response = httpx.Response(429, headers={"Retry-After": "soon"})
    with pytest.raises(ProviderRateLimitedError) as info:
        _with(lambda _: response).post("/x", {})
    assert info.value.retry_after is None


def test_client_errors_are_request_errors_with_status() -> None:
    with pytest.raises(ProviderRequestError) as info:
        _with(lambda _: httpx.Response(404, json={"error": "model not found"})).post("/x", {})
    assert info.value.status_code == 404
    assert "model not found" in str(info.value)


def test_error_message_is_truncated() -> None:
    with pytest.raises(ProviderRequestError) as info:
        _with(lambda _: httpx.Response(400, text="x" * 5000)).post("/x", {})
    assert len(str(info.value)) < 400


def test_connection_failure_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderUnavailableError):
        _with(handler).post("/x", {})


def test_timeout_is_a_model_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ModelTimeoutError):
        _with(handler).post("/x", {})


@pytest.mark.parametrize("body", [b"not json", b"[1, 2]", b""])
def test_non_object_json_is_an_output_error(body: bytes) -> None:
    with pytest.raises(ModelOutputError):
        _with(lambda _: httpx.Response(200, content=body)).post("/x", {})


def test_oversized_response_is_rejected() -> None:
    http = JsonHttp(
        "http://h",
        timeout_seconds=1,
        max_response_bytes=100,
        transport=httpx.MockTransport(
            lambda _: httpx.Response(200, content=b"{" + b" " * 500 + b"}")
        ),
    )
    with pytest.raises(ModelOutputError, match="exceeds"):
        http.post("/x", {})
