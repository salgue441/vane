import threading
from decimal import Decimal

from vane_models.app.usage import CostingRecorder, InMemoryUsageRecorder, UsageTotals
from vane_models.domain.chat import Usage
from vane_models.domain.pricing import Price, PriceTable
from vane_models.domain.usage import UsageEvent
from vane_models.ports.usage import UsageRecorder


def _event(**kwargs: object) -> UsageEvent:
    base: dict[str, object] = {
        "provider": "hosted",
        "model": "big",
        "usage": Usage(1000, 500),
        "latency_ms": 20.0,
    }
    return UsageEvent(**(base | kwargs))  # type: ignore[arg-type]


def test_accumulates_calls_tokens_errors_and_latency() -> None:
    recorder = InMemoryUsageRecorder()
    assert isinstance(recorder, UsageRecorder)
    recorder.record(_event())
    recorder.record(_event(usage=Usage(0, 0), latency_ms=5.0, error="ProviderUnavailableError"))
    assert recorder.totals() == UsageTotals(
        calls=2,
        errors=1,
        input_tokens=1000,
        output_tokens=500,
        latency_ms=25.0,
        cost=Decimal(0),
    )
    assert [e.error for e in recorder.events()] == [None, "ProviderUnavailableError"]


def test_drain_returns_totals_and_resets() -> None:
    recorder = InMemoryUsageRecorder()
    recorder.record(_event())
    assert recorder.drain().calls == 1
    assert recorder.totals() == UsageTotals()
    assert recorder.events() == []


def test_costing_recorder_prices_events_and_forwards_them() -> None:
    inner = InMemoryUsageRecorder()
    prices = PriceTable({"hosted/big": Price(Decimal("3"), Decimal("15"))})
    recorder = CostingRecorder(inner, prices)
    recorder.record(_event())
    recorder.record(_event(provider="ollama", model="local"))
    assert [e.cost for e in inner.events()] == [Decimal("0.0105"), Decimal(0)]
    assert inner.totals().cost == Decimal("0.0105")


def test_recording_is_thread_safe() -> None:
    recorder = InMemoryUsageRecorder()

    def work() -> None:
        for _ in range(200):
            recorder.record(_event())

    threads = [threading.Thread(target=work) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert recorder.totals().calls == 1600
