"""Registry of versioned stream contracts."""

import json
from collections.abc import Sequence

from pydantic import ValidationError
from pydantic_core import ErrorDetails

from vane_contracts.domain.base import Contract
from vane_contracts.domain.result import Valid, Violation, ViolationReason

_ROOT = "<root>"
_REASON_BY_ERROR_TYPE = {
    "extra_forbidden": ViolationReason.UNKNOWN_FIELD,
    "missing": ViolationReason.MISSING_FIELD,
    "enum": ViolationReason.UNKNOWN_VALUE,
}
_PRECEDENCE = (
    ViolationReason.UNKNOWN_FIELD,
    ViolationReason.MISSING_FIELD,
    ViolationReason.NULL_REFERENCE,
    ViolationReason.UNKNOWN_VALUE,
    ViolationReason.NON_POSITIVE_DURATION,
    ViolationReason.INVALID_VALUE,
)
_REFERENCE_SUFFIX = "_id"
_DURATION_SUFFIX = "_ms"


class UnknownStreamError(LookupError):
    """No contract is registered for the requested stream."""


class ContractRegistry:
    """Maps stream names and versions to contracts and validates payloads."""

    def __init__(self) -> None:
        """Create an empty registry."""
        self._contracts: dict[str, dict[int, type[Contract]]] = {}

    def register(self, stream: str, version: int, model: type[Contract]) -> None:
        """Register a contract version for a stream.

        Args:
            stream: Stream name.
            version: Contract version, unique within the stream.
            model: Contract class describing that version.

        Raises:
            ValueError: If the stream already has that version.

        """
        versions = self._contracts.setdefault(stream, {})
        if version in versions:
            msg = f"contract already registered for {stream!r} version {version}"
            raise ValueError(msg)
        versions[version] = model

    def streams(self) -> frozenset[str]:
        """Return the names of all registered streams.

        Returns:
            The registered stream names.

        """
        return frozenset(self._contracts)

    def latest(self, stream: str) -> int:
        """Return the highest registered version of a stream.

        Args:
            stream: Stream name.

        Returns:
            The highest version number.

        Raises:
            UnknownStreamError: If the stream has no registered contract.

        """
        versions = self._contracts.get(stream)
        if not versions:
            raise UnknownStreamError(stream)
        return max(versions)

    def model(self, stream: str, version: int | None = None) -> type[Contract]:
        """Return the contract class registered for a stream version.

        Args:
            stream: Stream name.
            version: Contract version, or None for the latest.

        Returns:
            The contract class.

        Raises:
            UnknownStreamError: If the stream or the version is not registered.

        """
        chosen = self.latest(stream) if version is None else version
        try:
            return self._contracts[stream][chosen]
        except KeyError:
            raise UnknownStreamError(f"{stream} version {chosen}") from None

    def validate(
        self, stream: str, payload: object, version: int | None = None
    ) -> Valid | Violation:
        """Validate a JSON-typed payload without ever raising.

        Args:
            stream: Stream name.
            payload: Decoded JSON value to validate.
            version: Contract version, or None for the latest.

        Returns:
            Valid with the parsed record, or Violation describing the failure.

        """
        if stream not in self._contracts:
            return Violation(stream, None, ViolationReason.UNKNOWN_STREAM, stream, payload)
        chosen = self.latest(stream) if version is None else version
        model = self._contracts[stream].get(chosen)
        if model is None:
            detail = f"{stream} version {chosen}"
            return Violation(stream, chosen, ViolationReason.UNKNOWN_VERSION, detail, payload)
        return _parse(stream, chosen, model, payload)


def _parse(stream: str, version: int, model: type[Contract], payload: object) -> Valid | Violation:
    try:
        text = json.dumps(payload, allow_nan=False)
    except (TypeError, ValueError, RecursionError):
        detail = f"{_ROOT}: not_json_serialisable"
        return Violation(stream, version, ViolationReason.INVALID_VALUE, detail, payload)
    try:
        return Valid(stream, version, model.model_validate_json(text))
    except ValidationError as error:
        errors = error.errors(include_input=False, include_url=False)
        reason, detail = _summarise(errors, payload)
        return Violation(stream, version, reason, detail, payload)


def _summarise(errors: Sequence[ErrorDetails], payload: object) -> tuple[ViolationReason, str]:
    reasons = {_reason_of(error, payload) for error in errors}
    reason = next(r for r in _PRECEDENCE if r in reasons)
    detail = "; ".join(f"{_path_of(error)}: {error['type']}" for error in errors)
    return reason, detail


def _reason_of(error: ErrorDetails, payload: object) -> ViolationReason:
    if known := _REASON_BY_ERROR_TYPE.get(error["type"]):
        return known
    field = _path_of(error)
    if field.endswith(_REFERENCE_SUFFIX) and _is_null(payload, field):
        return ViolationReason.NULL_REFERENCE
    if field.endswith(_DURATION_SUFFIX) and error["type"] == "greater_than":
        return ViolationReason.NON_POSITIVE_DURATION
    return ViolationReason.INVALID_VALUE


def _is_null(payload: object, field: str) -> bool:
    return isinstance(payload, dict) and field in payload and payload[field] is None


def _path_of(error: ErrorDetails) -> str:
    return ".".join(str(part) for part in error["loc"]) or _ROOT
