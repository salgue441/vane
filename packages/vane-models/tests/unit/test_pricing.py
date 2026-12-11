from decimal import Decimal

import pytest

from vane_models.domain.chat import Usage
from vane_models.domain.pricing import Price, PriceTable


def _table() -> PriceTable:
    return PriceTable({"hosted/big": Price(Decimal("3"), Decimal("15"))})


def test_cost_is_per_million_tokens() -> None:
    cost = _table().cost("hosted", "big", Usage(2_000_000, 1_000_000))
    assert cost == Decimal("21")


def test_small_usage_is_exact() -> None:
    assert _table().cost("hosted", "big", Usage(1000, 500)) == Decimal("0.0105")


def test_unlisted_models_are_free() -> None:
    assert _table().cost("ollama", "local", Usage(10**9, 10**9)) == Decimal(0)


def test_price_must_be_non_negative() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        Price(Decimal("-1"), Decimal("0"))


def test_lookup_key_is_provider_slash_model() -> None:
    assert PriceTable({}).key("a", "b") == "a/b"


def test_a_quote_tells_an_unpriced_model_from_a_free_one() -> None:
    table = PriceTable({"ollama/free": Price(Decimal(0), Decimal(0))})

    assert table.quote("ollama", "free", Usage(10, 10)) == Decimal(0)
    assert table.quote("ollama", "unlisted", Usage(10, 10)) is None
