"""Runner settings."""

from typing import Annotated

from pydantic import Field

from vane_config.domain.settings import Settings

type DbtVar = str | int | float | bool


class RunnerSettings(Settings):
    """Settings for the pipeline runner, loaded from ``config/pipeline-runner.yaml``.

    ``interval_seconds`` and ``keep_snapshots`` are reloadable; each cycle
    pins one snapshot. ``gold_schema`` and ``dbt_vars`` shape the adapters
    built at start-up and need a restart.

    Attributes:
        interval_seconds: Time between the starts of two cycles. A cycle that
            overruns is followed immediately by the next one.
        keep_snapshots: Number of newest published snapshots to retain.
        gold_schema: dbt schema whose models are published.
        dbt_vars: Variables passed to every ``dbt build`` as ``--vars``.

    """

    interval_seconds: Annotated[int, Field(gt=0)] = 60
    keep_snapshots: Annotated[int, Field(gt=0)] = 5
    gold_schema: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")] = "gold"
    dbt_vars: dict[str, DbtVar] = Field(default_factory=dict)
