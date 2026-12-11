import json
import subprocess
import sys

import pytest

HEAVY = ["sklearn", "anthropic"]


def _heavy_modules_after(statement: str) -> list[str]:
    report = f"print(json.dumps([m for m in {HEAVY!r} if m in sys.modules]))"
    code = f"{statement}\nimport json, sys\n{report}\n"
    result = subprocess.run(  # noqa: S603 - fixed interpreter and inline code
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    loaded: list[str] = json.loads(result.stdout)
    return loaded


@pytest.mark.parametrize(
    "statement",
    [
        "import vane_models",
        "import vane_models.app.build, vane_models.app.swap, vane_models.testing",
        "from vane_models.providers import default_registry; default_registry()",
    ],
)
def test_importing_does_not_load_heavy_libraries(statement: str) -> None:
    assert _heavy_modules_after(statement) == []


def test_heavy_adapters_load_them_on_import() -> None:
    assert _heavy_modules_after("import vane_models.adapters.anthropic_chat") == ["anthropic"]
    assert _heavy_modules_after("import vane_models.adapters.sklearn_classifier") == ["sklearn"]
