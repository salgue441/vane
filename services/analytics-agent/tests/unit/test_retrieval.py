import math
from collections.abc import Sequence

import pytest

from vane_agent.domain.catalog import Catalog, ColumnInfo, TableInfo
from vane_agent.domain.retrieval import RRF_K, RetrievalHit, SchemaIndex, SchemaIndexCache
from vane_models.adapters.hashing_embedder import HashingEmbedder
from vane_models.domain.embedding import Embedding


class LookupEmbedder:
    """Embeds a text as the vector of the first key it contains; counts its calls."""

    dimension = 3

    def __init__(self, vectors: dict[str, Embedding]) -> None:
        self._vectors = vectors
        self.calls: list[list[str]] = []

    def embed(self, texts: Sequence[str]) -> list[Embedding]:
        self.calls.append(list(texts))
        return [
            next((vector for key, vector in self._vectors.items() if key in text), (0.0, 0.0, 0.0))
            for text in texts
        ]


def table(name: str, description: str, columns: Sequence[tuple[str, str]] = ()) -> TableInfo:
    return TableInfo(
        name,
        description,
        "",
        (),
        tuple(ColumnInfo(column, "", text) for column, text in columns),
    )


def catalog_of(*tables: TableInfo) -> Catalog:
    return Catalog({t.name: t for t in tables})


def names(hits: list[RetrievalHit]) -> list[str]:
    return [hit.table for hit in hits]


@pytest.fixture(scope="module")
def index(catalog: Catalog) -> SchemaIndex:
    return SchemaIndex.build(catalog, HashingEmbedder())


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("championship standings points after each round", "mart_driver_standings"),
        ("lap pace lap time in milliseconds", "mart_lap_pace"),
        ("circuit name of the grand prix", "dim_races"),
        ("nationality of the drivers", "dim_drivers"),
        ("final classification finishing position and status", "mart_race_results"),
    ],
)
def test_the_table_the_question_is_about_is_among_the_top_two(
    index: SchemaIndex, question: str, expected: str
) -> None:
    """The hashing embedder is a weak signal, so only the lexical match has to carry it."""
    assert expected in names(index.search(question, 2))


def test_at_most_k_hits_come_back_best_first_with_positive_scores(index: SchemaIndex) -> None:
    hits = index.search("drivers points race", 3)

    assert len(hits) == 3
    assert [hit.score for hit in hits] == sorted((hit.score for hit in hits), reverse=True)
    assert all(hit.score > 0 for hit in hits)


def test_asking_for_more_than_there_are_returns_every_table(index: SchemaIndex) -> None:
    assert len(index.search("race", 50)) == 5


@pytest.mark.parametrize("k", [0, -1])
def test_a_non_positive_k_is_refused(index: SchemaIndex, k: int) -> None:
    with pytest.raises(ValueError, match="positive"):
        index.search("race", k)


@pytest.mark.parametrize("question", ["", "   ", "?!", "\n"])
def test_a_question_without_words_finds_nothing(index: SchemaIndex, question: str) -> None:
    assert index.search(question, 3) == []


def test_a_catalog_without_tables_finds_nothing() -> None:
    assert SchemaIndex.build(Catalog({}), HashingEmbedder()).search("race", 3) == []


def test_searching_twice_gives_the_same_answer(index: SchemaIndex) -> None:
    assert index.search("who won the most races", 4) == index.search("who won the most races", 4)


def test_the_order_tables_were_catalogued_in_does_not_matter(catalog: Catalog) -> None:
    reversed_catalog = Catalog(dict(reversed(list(catalog.tables.items()))))
    embedder = HashingEmbedder()

    first = SchemaIndex.build(catalog, embedder).search("fastest laps by driver", 5)
    second = SchemaIndex.build(reversed_catalog, embedder).search("fastest laps by driver", 5)

    assert first == second


def test_ties_are_broken_by_table_name() -> None:
    twins = catalog_of(table("b_table", "same words"), table("a_table", "same words"))

    hits = SchemaIndex.build(twins, HashingEmbedder()).search("same words", 2)

    assert names(hits) == ["a_table", "b_table"]


def test_the_two_rankings_are_fused_by_reciprocal_rank() -> None:
    tables = catalog_of(
        table("alpha", "needle needle needle"),
        table("beta", "needle haystack"),
        table("gamma", "haystack haystack haystack haystack"),
    )
    embedder = LookupEmbedder(
        {
            "alpha": (0.0, 0.0, 1.0),
            "beta": (0.0, 1.0, 0.0),
            "gamma": (1.0, 0.0, 0.0),
            "needle": (1.0, 0.0, 0.0),
        }
    )

    hits = SchemaIndex.build(tables, embedder).search("needle", 3)

    # BM25 ranks alpha first and beta second; gamma has no match and is not ranked.
    # The question vector (1, 0, 0) is closest to gamma; alpha and beta tie at zero and
    # are ordered by name.
    assert names(hits) == ["alpha", "beta", "gamma"]
    assert [hit.score for hit in hits] == pytest.approx(
        [
            1 / (RRF_K + 1) + 1 / (RRF_K + 2),
            1 / (RRF_K + 2) + 1 / (RRF_K + 3),
            1 / (RRF_K + 1),
        ]
    )


def test_a_table_only_the_embedder_finds_is_still_returned() -> None:
    tables = catalog_of(table("alpha", "apples"), table("beta", "oranges"))
    embedder = LookupEmbedder(
        {"apples": (1.0, 0.0, 0.0), "oranges": (0.0, 1.0, 0.0), "fruit": (0.0, 1.0, 0.0)}
    )
    index = SchemaIndex.build(tables, embedder)

    hits = index.search("fruit", 1)

    assert names(hits) == ["beta"]
    assert hits[0].score == pytest.approx(1 / (RRF_K + 1))


def test_cosine_ignores_the_length_of_vectors() -> None:
    tables = catalog_of(table("alpha", "apples"), table("beta", "oranges"))
    embedder = LookupEmbedder(
        {"apples": (10.0, 0.0, 0.0), "oranges": (0.0, 0.1, 0.0), "q": (0.0, 5.0, 0.0)}
    )

    hits = SchemaIndex.build(tables, embedder).search("q", 2)

    assert names(hits) == ["beta", "alpha"]


def test_the_embedder_is_called_once_for_the_tables_and_once_per_question() -> None:
    tables = catalog_of(table("alpha", "apples"), table("beta", "oranges"))
    embedder = LookupEmbedder({})

    index = SchemaIndex.build(tables, embedder)
    index.search("one", 1)
    index.search("two", 1)

    assert [len(call) for call in embedder.calls] == [2, 1, 1]


def test_a_zero_vector_never_divides_by_zero() -> None:
    tables = catalog_of(table("alpha", "apples"))
    index = SchemaIndex.build(tables, LookupEmbedder({}))

    hits = index.search("anything", 1)

    assert [hit.table for hit in hits] == ["alpha"]
    assert not math.isnan(hits[0].score)


def test_column_names_and_descriptions_are_searchable() -> None:
    tables = catalog_of(
        table("alpha", "first", [("wingspan", "Width of the aircraft")]),
        table("beta", "second", [("tyres", "Rubber compound")]),
    )

    hits = SchemaIndex.build(tables, HashingEmbedder()).search("wingspan", 1)

    assert names(hits) == ["alpha"]


def test_a_sentence_with_the_table_name_in_it_finds_the_table() -> None:
    tables = catalog_of(table("mart_pit_stops", "Stops"), table("dim_teams", "Constructors"))

    assert names(SchemaIndex.build(tables, HashingEmbedder()).search("pit stops", 1)) == [
        "mart_pit_stops"
    ]


def test_the_cache_builds_once_per_run_id() -> None:
    builds: list[str] = []

    def factory() -> Catalog:
        builds.append("built")
        return catalog_of(table("alpha", "apples"))

    cache = SchemaIndexCache()
    embedder = HashingEmbedder()

    first = cache.get("run-1", factory, embedder)
    second = cache.get("run-1", factory, embedder)

    assert first is second
    assert builds == ["built"]


def test_a_new_run_id_rebuilds_the_index() -> None:
    cache = SchemaIndexCache()
    embedder = HashingEmbedder()

    first = cache.get("run-1", lambda: catalog_of(table("alpha", "apples")), embedder)
    second = cache.get("run-2", lambda: catalog_of(table("beta", "oranges")), embedder)

    assert first is not second
    assert names(second.search("oranges", 1)) == ["beta"]


def test_going_back_to_an_older_run_id_rebuilds_rather_than_serving_a_stale_index() -> None:
    cache = SchemaIndexCache()
    embedder = HashingEmbedder()
    cache.get("run-1", lambda: catalog_of(table("alpha", "apples")), embedder)
    cache.get("run-2", lambda: catalog_of(table("beta", "oranges")), embedder)

    again = cache.get("run-1", lambda: catalog_of(table("alpha", "apples")), embedder)

    assert names(again.search("apples", 1)) == ["alpha"]


def test_a_different_embedder_key_or_an_invalidation_rebuilds() -> None:
    cache = SchemaIndexCache()
    embedder = HashingEmbedder()
    factory = lambda: catalog_of(table("alpha", "apples"))  # noqa: E731 - a one-line test double

    first = cache.get("run-1", factory, embedder, embedder_key="model-a")
    keyed = cache.get("run-1", factory, embedder, embedder_key="model-b")
    cache.invalidate()
    after = cache.get("run-1", factory, embedder, embedder_key="model-b")

    assert first is not keyed
    assert keyed is not after
