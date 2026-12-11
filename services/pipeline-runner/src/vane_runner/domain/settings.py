"""Runner settings."""

from typing import Annotated

from pydantic import Field

from vane_config.domain.settings import Settings

type DbtVar = str | int | float | bool


class AnomalySettings(Settings):
    """How data quality is scored. Reloadable.

    Attributes:
        dlq_bucket_seconds: Width of one interval of the dead-letter series.
        dlq_window_buckets: Intervals in the series.
        dlq_zscore_threshold: Robust z-score above which an interval with more
            dead letters than usual is a spike.
        lap_score_threshold: Isolation Forest score above which a lap is
            anomalous; zero is the forest's own boundary.
        lap_sessions: Most recent race sessions whose laps are scored.

    """

    dlq_bucket_seconds: Annotated[int, Field(gt=0)] = 60
    dlq_window_buckets: Annotated[int, Field(ge=3, le=1440)] = 60
    dlq_zscore_threshold: Annotated[float, Field(gt=0)] = 3.5
    lap_score_threshold: float = 0.1
    lap_sessions: Annotated[int, Field(gt=0)] = 20


class DetectorSettings(Settings):
    """Which anomaly detector scores one signal.

    Attributes:
        provider: A detector registered in ``vane_models``.
        options: Options of that provider.

    """

    provider: Annotated[str, Field(min_length=1)]
    options: dict[str, object] = Field(default_factory=dict)


class DetectorsSettings(Settings):
    """The detector of each data-quality score.

    Attributes:
        dlq_rate: Scores the dead-letter series.
        laps: Scores the laps of a session.

    """

    dlq_rate: DetectorSettings = DetectorSettings(provider="robust_zscore")
    laps: DetectorSettings = DetectorSettings(
        provider="isolation_forest", options={"random_state": 0}
    )


class RunnerSettings(Settings):
    """Settings for the pipeline runner, loaded from ``config/pipeline-runner.yaml``.

    ``interval_seconds``, ``keep_snapshots`` and ``anomaly`` are reloadable;
    each cycle pins one snapshot. ``gold_schema``, ``dbt_vars`` and ``detectors``
    shape the adapters built at start-up and need a restart.

    Attributes:
        interval_seconds: Time between the starts of two cycles. A cycle that
            overruns is followed immediately by the next one.
        keep_snapshots: Number of newest published snapshots to retain.
        gold_schema: dbt schema whose models are published.
        dbt_vars: Variables passed to every ``dbt build`` as ``--vars``.
        anomaly: Thresholds and windows of the data-quality scores.
        detectors: Which detector computes each score.

    """

    interval_seconds: Annotated[int, Field(gt=0)] = 60
    keep_snapshots: Annotated[int, Field(gt=0)] = 5
    gold_schema: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")] = "gold"
    dbt_vars: dict[str, DbtVar] = Field(default_factory=dict)
    anomaly: AnomalySettings = Field(default_factory=AnomalySettings)
    detectors: DetectorsSettings = Field(default_factory=DetectorsSettings)
