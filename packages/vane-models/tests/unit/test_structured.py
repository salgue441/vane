import pytest

from vane_models.domain.errors import ModelOutputError
from vane_models.domain.structured import check_json_output

SCHEMA = {
    "type": "object",
    "properties": {"answer": {"type": "string"}},
    "required": ["answer"],
}


def test_accepts_conforming_object() -> None:
    check_json_output('{"answer": "x"}', SCHEMA)


@pytest.mark.parametrize(
    "text",
    ["", "not json", "[1]", "{}", '{"other": 1}'],
)
def test_rejects_non_conforming_output(text: str) -> None:
    with pytest.raises(ModelOutputError):
        check_json_output(text, SCHEMA)


@pytest.mark.parametrize(
    ("schema_type", "text", "ok"),
    [
        ("array", "[1]", True),
        ("array", "{}", False),
        ("string", '"s"', True),
        ("string", "1", False),
        ("integer", "3", True),
        ("integer", "true", False),
        ("number", "1.5", True),
        ("boolean", "true", True),
        ("boolean", "1", False),
        ("null", "null", True),
    ],
)
def test_checks_top_level_type(schema_type: str, text: str, ok: bool) -> None:
    if ok:
        check_json_output(text, {"type": schema_type})
    else:
        with pytest.raises(ModelOutputError):
            check_json_output(text, {"type": schema_type})


def test_schema_without_type_only_needs_valid_json() -> None:
    check_json_output("[1]", {})
