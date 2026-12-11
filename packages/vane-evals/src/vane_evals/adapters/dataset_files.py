"""The golden dataset on disk: YAML case files and the record of their results."""

import json
from collections.abc import Mapping
from pathlib import Path

import yaml

from vane_evals.domain.cases import Case, CaseError, parse_cases

LOCK_NAME = "results.lock.json"


def load_cases(directory: Path) -> tuple[Case, ...]:
    """Read every ``*.yaml`` file of ``directory``, in name order.

    Raises:
        CaseError: There are no cases, or a file is not a list of valid ones.

    """
    documents: list[object] = []
    for path in sorted(directory.glob("*.yaml")):
        try:
            content = yaml.safe_load(path.read_text(encoding="utf-8"))
        except yaml.YAMLError as error:
            raise CaseError(f"{path.name}: {error}") from error
        if not isinstance(content, list):
            raise CaseError(f"{path.name}: a case file holds a list of cases")
        documents += content
    if not documents:
        raise CaseError(f"no cases in {directory}")
    return parse_cases(documents)


def write_lock(path: Path, dump_sha256: str, fingerprints: Mapping[str, str]) -> None:
    """Record which data the cases were verified on and what they returned."""
    document = {"dump_sha256": dump_sha256, "cases": dict(sorted(fingerprints.items()))}
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")


def read_lock(path: Path) -> tuple[str, dict[str, str]]:
    """Return the data digest and fingerprints ``write_lock`` recorded."""
    document = json.loads(path.read_text(encoding="utf-8"))
    return str(document["dump_sha256"]), dict(document["cases"])
