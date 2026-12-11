from pathlib import Path

from vane_agent.testing import read_sql_corpus


def test_statements_are_split_on_separator_lines_and_stripped(tmp_path: Path) -> None:
    path = tmp_path / "c.txt"
    path.write_text("SELECT 1\n---\n\n  SELECT 2;\n-- note\n---\nSELECT 3\n")

    assert read_sql_corpus(path) == ["SELECT 1", "SELECT 2;\n-- note", "SELECT 3"]


def test_blank_and_commented_out_statements_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "c.txt"
    path.write_text("# a heading\n---\n\n---\nSELECT 1\n---\n   # SELECT 2\n")

    assert read_sql_corpus(path) == ["SELECT 1"]
