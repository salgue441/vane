import json

from vane_evals.domain.cases import Behaviour, Split
from vane_evals.domain.outcomes import CaseResult
from vane_evals.domain.report import to_document, to_markdown

META = {"model": "scripted/oracle", "snapshot": "abc"}

RESULTS = [
    CaseResult("right", 1, Split.DEV, Behaviour.ANSWER, Behaviour.ANSWER, True, 1, 1500.0),
    CaseResult("wrong-rows", 2, Split.DEV, Behaviour.ANSWER, Behaviour.ANSWER, False, 2, 2500.0),
    CaseResult("secret", 3, Split.HOLDOUT, Behaviour.REFUSE, Behaviour.ANSWER, None, 1, 500.0),
    CaseResult(
        "broke", 3, Split.DEV, Behaviour.REFUSE, None, None, error="ModelTimeoutError: slow | x"
    ),
]


def test_the_document_is_json_with_meta_totals_and_every_case() -> None:
    document = json.loads(json.dumps(to_document(RESULTS, META)))

    assert document["meta"] == META
    total = next(g for g in document["summaries"] if g["split"] == "all" and g["tier"] is None)
    assert (total["cases"], total["passed"], total["accuracy"]) == (4, 1, 0.25)
    assert [c["id"] for c in document["cases"]] == ["right", "wrong-rows", "secret", "broke"]
    assert document["cases"][1]["passed"] is False
    assert document["cases"][2]["got"] == "answer"


def test_the_markdown_has_one_row_per_split_and_tier() -> None:
    text = to_markdown(RESULTS, META)

    assert "| model | scripted/oracle |" in text
    assert "| dev | 1 | 1 | 1/1 (100%) | 1/1 | 1/1 | 1.00 | 1.5 | 1.5 |" in text
    assert "| holdout | all | 1 | 0/1 (0%) | 0/1 | - | 1.00 | 0.5 | 0.5 |" in text


def test_failures_are_listed_for_the_development_split_only() -> None:
    failures = to_markdown(RESULTS, META).split("## Failed development cases")[1]

    assert "| wrong-rows | answer | answer | no |" in failures
    assert "| broke | refuse | error | - | ModelTimeoutError: slow \\| x |" in failures
    assert "secret" not in failures
    assert "| right |" not in failures
