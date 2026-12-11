"""``vane-agent ask``: put a question to a running agent from the terminal."""

import json
from collections.abc import Callable
from typing import Any

import httpx

_TIMEOUT_SECONDS = 600.0
"""Generation on a laptop CPU, with repairs, can take minutes."""

_EXIT_FAILED = 1
_EXIT_UNCLARIFIED = 2


class _AgentError(Exception):
    """The agent could not be asked."""


def ask(  # noqa: PLR0913 - one command's options, keyword-only
    question: str,
    *,
    url: str,
    token: str | None = None,
    option: str | None = None,
    as_json: bool = False,
    read: Callable[[str], str] = input,
    write: Callable[[str], None] = print,
    transport: httpx.BaseTransport | None = None,
) -> int:
    """Ask the agent at ``url`` and print the answer.

    Args:
        question: The question.
        url: Base URL of the agent.
        token: Bearer token of the agent, if it requires one.
        option: Reading to pick if the agent asks back.
        as_json: Print the reply as JSON instead of text.
        read: Prompts for input.
        write: Prints a line.
        transport: Replaces the network in tests.

    Returns:
        0 on an answer, 1 when the agent could not be asked, 2 when it asked
        back and nobody chose.

    """
    headers = {} if token is None else {"Authorization": f"Bearer {token}"}
    with httpx.Client(
        base_url=url, timeout=_TIMEOUT_SECONDS, headers=headers, transport=transport
    ) as client:
        try:
            reply = _post(client, "/query", {"question": question})
            if reply["clarification"] is not None:
                choice = option or _choose(reply["clarification"], read, write)
                if choice is None:
                    write("No choice was made; pass one with --option.")
                    return _EXIT_UNCLARIFIED
                reply = _post(client, f"/query/{reply['query_id']}/clarify", {"option": choice})
        except httpx.HTTPError:
            write(f"cannot reach the agent at {url}; is it running? (make agent)")
            return _EXIT_FAILED
        except _AgentError as error:
            write(f"the agent refused the request: {error}")
            return _EXIT_FAILED
    write(json.dumps(reply, indent=2) if as_json else _render(reply))
    return 0


def _post(client: httpx.Client, path: str, body: dict[str, str]) -> dict[str, Any]:
    response = client.post(path, json=body)
    if response.is_success:
        reply: dict[str, Any] = response.json()
        return reply
    try:
        message = str(response.json()["error"])
    except (ValueError, KeyError, TypeError):
        message = f"HTTP {response.status_code}"
    raise _AgentError(message)


def _choose(
    clarification: dict[str, Any],
    read: Callable[[str], str],
    write: Callable[[str], None],
) -> str | None:
    options = clarification["options"]
    write(clarification["question"])
    for number, option in enumerate(options, start=1):
        write(f"  {number}) {option['label']} - {option['meaning']}")
    by_answer = {str(n): o["label"] for n, o in enumerate(options, start=1)}
    by_answer |= {o["label"].casefold(): o["label"] for o in options}
    while True:
        try:
            typed = read(f"Choose 1-{len(options)}: ")
        except EOFError:
            return None
        chosen: str | None = by_answer.get(typed.strip().casefold())
        if chosen is not None:
            return chosen


def _render(reply: dict[str, Any]) -> str:
    parts = [reply["text"]]
    if reply["sql"]:
        parts.append(f"SQL:\n{reply['sql']}")
    details = [f"route: {reply['route']}", f"attempts: {reply['attempts']}"]
    if reply["snapshot_run_id"]:
        details.append(f"snapshot: {reply['snapshot_run_id']}")
    parts.append(", ".join(details))
    return "\n\n".join(parts)
