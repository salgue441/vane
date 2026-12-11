from pathlib import Path

import pytest

from vane_evals.adapters.dataset_files import load_cases, read_lock, write_lock
from vane_evals.domain.cases import CaseError

CASE = """
- id: {name}
  tier: 1
  split: dev
  question: {name}?
  expect: refuse
"""


def test_cases_of_every_yaml_file_are_read_in_file_order(tmp_path: Path) -> None:
    (tmp_path / "b.yaml").write_text(CASE.format(name="second"))
    (tmp_path / "a.yaml").write_text(CASE.format(name="first"))
    (tmp_path / "notes.txt").write_text("not cases")

    assert [case.id for case in load_cases(tmp_path)] == ["first", "second"]


def test_uniqueness_holds_across_files(tmp_path: Path) -> None:
    for name in ("a.yaml", "b.yaml"):
        (tmp_path / name).write_text(CASE.format(name="same"))

    with pytest.raises(CaseError, match="twice"):
        load_cases(tmp_path)


@pytest.mark.parametrize("content", ["id: x", "- [", ""])
def test_a_file_that_is_not_a_list_of_cases_is_an_error(tmp_path: Path, content: str) -> None:
    (tmp_path / "a.yaml").write_text(content)

    with pytest.raises(CaseError, match=r"a\.yaml"):
        load_cases(tmp_path)


def test_a_directory_without_cases_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(CaseError, match="no cases"):
        load_cases(tmp_path)


def test_the_record_survives_a_round_trip(tmp_path: Path) -> None:
    path = tmp_path / "results.lock.json"

    write_lock(path, "abc", {"b": "2", "a": "1"})

    assert read_lock(path) == ("abc", {"a": "1", "b": "2"})
    assert path.read_text().endswith("\n")
