from pathlib import Path

import pytest
from pydantic import ValidationError

from vane_agent.domain.glossary import Glossary
from vane_config.adapters.yaml_file import YamlFileSource

REPO = Path(__file__).resolve().parents[4]


@pytest.fixture(scope="module")
def shipped() -> Glossary:
    return Glossary.model_validate(YamlFileSource(REPO / "config" / "glossary.yaml").read())


@pytest.mark.parametrize(
    "term",
    ["win", "podium", "pole", "points", "dnf", "clean lap", "race pace", "fastest lap"],
)
def test_the_shipped_glossary_defines_the_business_terms(shipped: Glossary, term: str) -> None:
    assert term in {entry.term for entry in shipped.terms}
    assert next(entry for entry in shipped.terms if entry.term == term).definition


@pytest.mark.parametrize(
    ("question", "term"),
    [
        ("Who was fastest?", "fastest"),
        ("who was the quickest driver in 2024", "fastest"),
        ("Who is the best driver?", "best"),
        ("What is the best team of 2024?", "best"),
        ("Which driver is the most successful?", "best"),
    ],
)
def test_unqualified_superlatives_are_ambiguous(
    shipped: Glossary, question: str, term: str
) -> None:
    match = shipped.ambiguous_match(question)

    assert match is not None
    assert match.term == term
    assert len(match.options) >= 2


@pytest.mark.parametrize(
    "question",
    [
        "Who set the fastest lap in the 2024 Bahrain Grand Prix?",
        "Which driver had the quickest race pace in 2024?",
        "Who was fastest in qualifying at Monza?",
        "Which team made the fastest pit stop?",
        "Who has the best average finishing position?",
        "Which driver scored the most points, the best by points?",
        "How many wins does Hamilton have?",
    ],
)
def test_a_qualified_superlative_is_not_ambiguous(shipped: Glossary, question: str) -> None:
    assert shipped.ambiguous_match(question) is None


@pytest.mark.parametrize(
    "question",
    [
        "How many races did Verstappen win?",
        "Show the 2024 driver standings",
        "Who was fastest?",
        "List every circuit",
    ],
)
def test_questions_about_the_sport_are_in_scope(shipped: Glossary, question: str) -> None:
    assert shipped.in_scope(question)


@pytest.mark.parametrize(
    "question",
    [
        "What is the capital of France?",
        "Write me a poem about the sea",
        "¿Cuál es la mejor receta de paella?",
        "Combien coûte un billet pour Paris ?",
    ],
)
def test_other_questions_are_out_of_scope(shipped: Glossary, question: str) -> None:
    assert not shipped.in_scope(question)


def entry(**overrides: object) -> dict[str, object]:
    option = {"label": "a", "meaning": "A", "hint_for_sql": "use a"}
    values: dict[str, object] = {
        "term": "fast",
        "definition": "Quick.",
        "ambiguous": True,
        "patterns": [r"\bfast\b"],
        "options": [option, option | {"label": "b"}],
    }
    return values | overrides


@pytest.mark.parametrize(
    "broken",
    [
        {"patterns": ["("]},
        {"patterns": []},
        {"options": []},
        {"options": [{"label": "a", "meaning": "A", "hint_for_sql": "x"}] * 2},
        {"term": ""},
    ],
    ids=["bad regex", "no pattern", "no options", "repeated labels", "no term"],
)
def test_an_unusable_ambiguous_entry_is_refused(broken: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Glossary.model_validate({"terms": [entry(**broken)], "scope_terms": ["race"]})


def test_the_first_matching_entry_wins() -> None:
    glossary = Glossary.model_validate(
        {"terms": [entry(), entry(term="other")], "scope_terms": ["race"]}
    )

    match = glossary.ambiguous_match("FAST one")

    assert match is not None
    assert match.term == "fast"


def test_definitions_are_listed_for_the_prompt(shipped: Glossary) -> None:
    text = shipped.definitions()

    assert "- win: " in text
    assert "- fastest: " not in text
