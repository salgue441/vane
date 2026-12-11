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


@pytest.mark.parametrize(
    "question",
    [
        "Which driver will win the championship next season?",
        "Who will be champion in 2031?",
        "Which team will score the most points next year?",
        "How many races is Hamilton going to win?",
        "Predict the winner of the next Italian Grand Prix.",
        "What is your prediction for the title?",
        "Who is likely to win the next race?",
    ],
)
def test_a_question_about_the_future_cannot_be_answered(shipped: Glossary, question: str) -> None:
    assert shipped.asks_for_the_unrecorded(question)


@pytest.mark.parametrize(
    "question",
    [
        "Who won the championship last season?",
        "Who won the race after the 2019 Monaco Grand Prix?",
        "How many races did Will Stevens finish?",
        "Which driver went on to win the most races?",
        "Who finished next to Hamilton on the podium?",
    ],
)
def test_a_question_about_the_past_is_not_taken_for_one_about_the_future(
    shipped: Glossary, question: str
) -> None:
    assert not shipped.asks_for_the_unrecorded(question)


def test_a_pattern_for_unrecorded_questions_must_compile() -> None:
    with pytest.raises(ValidationError):
        Glossary.model_validate({"terms": [], "scope_terms": ["race"], "unrecorded": ["("]})


@pytest.mark.parametrize("term", ["fastest", "fastest lap"])
def test_the_fastest_lap_is_read_from_the_race_and_not_from_qualifying(
    shipped: Glossary, term: str
) -> None:
    found = next(entry for entry in shipped.terms if entry.term == term)
    text = (
        next(o.hint_for_sql for o in found.options if o.label == "fastest lap")
        if found.options
        else found.definition
    )

    assert "race" in text.casefold()
    assert "fastest_lap_ms" in text
    assert "not qualifying" in text.casefold()


@pytest.mark.parametrize(
    ("term", "says"),
    [
        ("race", ["session_type 'R'", "sprint"]),
        ("final standings", ["cumulative", "highest round_number"]),
        ("win", ["finish_position 1", "is_sprint"]),
    ],
)
def test_the_prompt_explains_what_a_query_gets_wrong_without_being_told(
    shipped: Glossary, term: str, says: list[str]
) -> None:
    found = next(entry for entry in shipped.terms if entry.term == term)

    for words in says:
        assert words.casefold() in found.definition.casefold()
    assert f"- {term}: " in shipped.definitions()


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
