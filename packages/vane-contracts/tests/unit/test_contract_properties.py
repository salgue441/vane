from collections.abc import Callable

from hypothesis import assume, given
from hypothesis import strategies as st

from vane_contracts.catalog import default_registry
from vane_contracts.domain.result import Violation, ViolationReason

VALID_LAP: dict[str, object] = {
    "id": "11111111-1111-4111-8111-111111111111",
    "source_ref": "src-1",
    "session_entry_id": "22222222-2222-4222-8222-222222222222",
    "lap_number": 12,
    "position": 3,
    "lap_time_ms": 91_234,
    "is_deleted": False,
    "created_at": "2026-12-10T10:00:00Z",
    "updated_at": "2026-12-10T10:00:01+00:00",
}


def _json_like(floats: st.SearchStrategy[float]) -> st.SearchStrategy[object]:
    return st.recursive(
        st.none() | st.booleans() | st.integers() | floats | st.text(),
        lambda children: st.lists(children) | st.dictionaries(st.text(), children),
        max_leaves=25,
    )


json_values = _json_like(st.floats(allow_nan=False, allow_infinity=False))
hostile_values = _json_like(st.floats())


@given(
    key=st.text().filter(lambda key: key not in VALID_LAP),
    value=json_values,
)
def test_any_extra_key_is_an_unknown_field(key: str, value: object) -> None:
    result = default_registry().validate("laps", {**VALID_LAP, key: value})

    assert isinstance(result, Violation)
    assert result.reason is ViolationReason.UNKNOWN_FIELD


@given(payload=hostile_values, stream=st.text(), version=st.none() | st.integers())
def test_validate_never_raises_on_json_like_values(
    payload: object, stream: str, version: int | None
) -> None:
    registry = default_registry()

    registry.validate("laps", payload, version)
    registry.validate(stream, payload, version)


@given(payload=st.dictionaries(st.text(), hostile_values))
def test_validate_never_raises_on_arbitrary_objects_for_laps(payload: dict[str, object]) -> None:
    default_registry().validate("laps", payload)


@given(data=st.data(), extra=st.text(min_size=1), value=json_values)
def test_every_stream_flags_missing_and_unknown_columns(
    data: st.DataObject,
    extra: str,
    value: object,
    stream_names: tuple[str, ...],
    make_payload: Callable[..., dict[str, object]],
) -> None:
    stream = data.draw(st.sampled_from(stream_names))
    payload = make_payload(stream)
    column = data.draw(st.sampled_from(sorted(payload)))
    registry = default_registry()

    without = {key: val for key, val in payload.items() if key != column}
    missing = registry.validate(stream, without)
    assert isinstance(missing, Violation)
    assert missing.reason is ViolationReason.MISSING_FIELD

    assume(extra not in payload)
    surplus = registry.validate(stream, {**payload, extra: value})
    assert isinstance(surplus, Violation)
    assert surplus.reason is ViolationReason.UNKNOWN_FIELD
