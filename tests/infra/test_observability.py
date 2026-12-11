"""The observability profile is wired to what the services actually export."""

import json
import re
from datetime import UTC, datetime
from typing import Any

import yaml
from prometheus_client import CollectorRegistry

from tests.compose_support import REPO
from vane_consumer.adapters.prometheus import PrometheusMetrics as ConsumerMetrics
from vane_runner.adapters.prometheus import PrometheusMetrics as RunnerMetrics

INFRA = REPO / "infra"
DASHBOARD = INFRA / "grafana" / "dashboards" / "vane.json"
_LIMIT = re.compile(r"^(\d+)([mg])$")
_METRIC = re.compile(r"\bvane_[a-z_]+")


def services() -> dict[str, Any]:
    document = yaml.safe_load((INFRA / "compose.yaml").read_text(encoding="utf-8"))
    found: dict[str, Any] = document["services"]
    return found


def megabytes(limit: str) -> int:
    match = _LIMIT.match(limit)
    assert match, limit
    return int(match[1]) * (1024 if match[2] == "g" else 1)


def exported() -> set[str]:
    """Every sample name the two services can expose."""
    consumer, runner = CollectorRegistry(), CollectorRegistry()
    metrics = ConsumerMetrics(consumer)
    metrics.validated("laps", 1)
    metrics.quarantined("laps", "unknown_field", 1)
    RunnerMetrics(runner, lambda: datetime.now(UTC)).cycle_finished("success", 1)
    return {
        sample.name
        for registry in (consumer, runner)
        for family in registry.collect()
        for sample in family.samples
    }


def test_prometheus_and_grafana_are_optional_and_limited_in_memory() -> None:
    for name in ("prometheus", "grafana"):
        service = services()[name]
        assert service["profiles"] == ["observability"]
        assert megabytes(service["mem_limit"]) <= 512


def test_the_whole_stack_stays_within_eight_gigabytes() -> None:
    assert sum(megabytes(s["mem_limit"]) for s in services().values()) <= 8 * 1024


def test_prometheus_scrapes_the_ports_the_services_listen_on() -> None:
    config = yaml.safe_load((INFRA / "prometheus" / "prometheus.yml").read_text(encoding="utf-8"))
    targets = {
        t for job in config["scrape_configs"] for c in job["static_configs"] for t in c["targets"]
    }

    assert targets == {
        f"{name}:{services()[name]['environment']['VANE_METRICS_PORT']}"
        for name in ("contract-consumer", "pipeline-runner")
    }


def test_the_dashboard_only_queries_metrics_that_exist() -> None:
    dashboard = json.loads(DASHBOARD.read_text(encoding="utf-8"))
    queries = [t["expr"] for panel in dashboard["panels"] for t in panel["targets"]]
    used = {name for query in queries for name in _METRIC.findall(query)}

    assert used
    assert used <= exported()
