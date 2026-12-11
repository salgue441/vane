"""The runner image must carry everything publish-on-green depends on."""

from tests.compose_support import REPO


def _rules() -> list[str]:
    lines = (REPO / ".dockerignore").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def test_the_singular_dbt_tests_are_not_ignored_with_the_python_tests() -> None:
    rules = _rules()

    assert (REPO / "warehouse" / "tests").is_dir()
    assert "!warehouse/tests" in rules
    assert rules.index("!warehouse/tests") > rules.index("**/tests")
