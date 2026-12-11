"""Cheap structural check of schema-constrained replies.

Providers constrain generation to the schema; this check catches the cases
where they did not (truncation, refusals, servers that ignore the field). It
verifies valid JSON, the top-level type and the required keys of an object. It
is deliberately not a full JSON Schema validator.
"""

import json
from collections.abc import Callable, Mapping

from vane_models.domain.errors import ModelOutputError

_TYPE_CHECKS: dict[str, Callable[[object], bool]] = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "number": lambda v: isinstance(v, int | float) and not isinstance(v, bool),
    "boolean": lambda v: isinstance(v, bool),
    "null": lambda v: v is None,
}


def check_json_output(text: str, schema: Mapping[str, object]) -> None:
    """Raise ``ModelOutputError`` unless ``text`` plausibly satisfies ``schema``."""
    try:
        value = json.loads(text)
    except ValueError as error:
        raise ModelOutputError("reply is not valid JSON") from error
    declared = schema.get("type")
    check = _TYPE_CHECKS.get(declared) if isinstance(declared, str) else None
    if check is not None and not check(value):
        raise ModelOutputError(f"reply is not of the requested type {declared}")
    _check_required(value, schema)


def _check_required(value: object, schema: Mapping[str, object]) -> None:
    required = schema.get("required")
    if not isinstance(value, dict) or not isinstance(required, list):
        return
    missing = [key for key in required if key not in value]
    if missing:
        raise ModelOutputError(f"reply is missing required keys: {missing}")
