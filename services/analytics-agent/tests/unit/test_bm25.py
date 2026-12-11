import math

import pytest
from hypothesis import given
from hypothesis import strategies as st
from vane_agent.domain.bm25 import Bm25Index, tokenize


def test_tokens_are_lowercase_words_with_underscores_and_punctuation_as_separators() -> None:
    assert tokenize("Mart_Race_Results: one row per driver, per race!") == [
        "mart",
        "race",
        "results",
        "one",
        "row",
        "per",
        "driver",
        "per",
        "race",
    ]


def test_digits_and_non_ascii_letters_are_tokens() -> None:
    assert tokenize("F1 2024 Grand Prix de Mónaco") == [
        "f1",
        "2024",
        "grand",
        "prix",
        "de",
        "mónaco",
    ]


def test_empty_and_symbol_only_text_has_no_tokens() -> None:
    assert tokenize("") == []
    assert tokenize("  ---  ") == []


def reference_score(
    documents: list[list[str]], query: list[str], index: int, k1: float = 1.5, b: float = 0.75
) -> float:
    """BM25 Okapi written out term by term, independently of the implementation."""
    n = len(documents)
    average = sum(len(d) for d in documents) / n
    total = 0.0
    for term in set(query):
        containing = sum(1 for d in documents if term in d)
        idf = math.log(1 + (n - containing + 0.5) / (containing + 0.5))
        frequency = documents[index].count(term)
        length = len(documents[index])
        total += idf * frequency * (k1 + 1) / (frequency + k1 * (1 - b + b * length / average))
    return total


DOCS = [
    ["race", "results", "driver", "points", "race"],
    ["lap", "pace", "driver"],
    ["circuit", "name", "country"],
    ["driver", "standings", "points", "season", "round", "championship"],
]


@pytest.mark.parametrize(
    "query", [["race"], ["driver", "points"], ["race", "race", "lap"], ["zzz"]]
)
def test_scores_match_the_okapi_formula(query: list[str]) -> None:
    scores = Bm25Index(DOCS).scores(query)

    assert scores == pytest.approx([reference_score(DOCS, query, i) for i in range(len(DOCS))])


def test_a_term_in_no_document_scores_zero_everywhere() -> None:
    assert Bm25Index(DOCS).scores(["unseen"]) == [0.0, 0.0, 0.0, 0.0]


def test_an_empty_query_scores_zero_everywhere() -> None:
    assert Bm25Index(DOCS).scores([]) == [0.0, 0.0, 0.0, 0.0]


def test_rarer_terms_weigh_more() -> None:
    scores = Bm25Index(DOCS).scores(["circuit", "driver"])

    assert scores[2] > scores[1]


def test_more_occurrences_score_higher_but_saturate() -> None:
    docs = [["x"], ["x", "x"], ["x", "x", "x", "x", "x", "x", "x", "x", "x", "x"], ["y"]]
    scores = Bm25Index(docs, b=0.0).scores(["x"])

    assert scores[0] < scores[1] < scores[2]
    assert scores[2] - scores[1] < scores[1] - scores[0] + 1.0
    assert scores[2] < Bm25Index(docs, b=0.0, k1=1.5).scores(["x"])[2] + 1e-9


def test_longer_documents_are_penalised() -> None:
    docs = [["x", "pad", "pad", "pad", "pad", "pad"], ["x"], ["other"]]

    scores = Bm25Index(docs).scores(["x"])

    assert scores[1] > scores[0] > 0


def test_a_repeated_query_term_counts_once() -> None:
    index = Bm25Index(DOCS)

    assert index.scores(["race", "race", "race"]) == index.scores(["race"])


def test_documents_without_terms_are_fine() -> None:
    assert Bm25Index([[], ["a"]]).scores(["a"])[0] == 0.0
    assert Bm25Index([[]]).scores(["a"]) == [0.0]


def test_an_index_over_nothing_scores_nothing() -> None:
    assert Bm25Index([]).scores(["a"]) == []


@pytest.mark.parametrize(("k1", "b"), [(-0.1, 0.5), (1.5, -0.1), (1.5, 1.1)])
def test_parameters_out_of_range_are_refused(k1: float, b: float) -> None:
    with pytest.raises(ValueError, match="k1 and b"):
        Bm25Index(DOCS, k1=k1, b=b)


@given(
    docs=st.lists(st.lists(st.sampled_from("abcde"), max_size=8), min_size=1, max_size=6),
    query=st.lists(st.sampled_from("abcdef"), max_size=4),
)
def test_scores_are_never_negative_and_match_the_reference(
    docs: list[list[str]], query: list[str]
) -> None:
    scores = Bm25Index(docs).scores(query)

    assert all(score >= 0 for score in scores)
    if sum(len(d) for d in docs) > 0:
        assert scores == pytest.approx([reference_score(docs, query, i) for i in range(len(docs))])
