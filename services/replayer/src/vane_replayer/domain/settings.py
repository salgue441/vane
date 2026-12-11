"""Replayer settings."""

from typing import Annotated

from pydantic import Field

from vane_config.domain.settings import Settings
from vane_replayer.domain.chaos import ChaosSettings


class ReplayerSettings(Settings):
    """Settings for the replayer, loaded from ``config/replayer.yaml``.

    Everything is reloadable except ``live_season``, which is read once when
    the replayer starts. A replay pins one snapshot per event batch, so a
    reload takes effect on the next batch.

    Attributes:
        live_season: First season replayed live. Earlier seasons are
            backfilled as final state; later seasons are not loaded.
        speed: Simulated seconds per wall-clock second.
        max_idle_seconds: Cap on the wall-clock wait between two events.
        batch_size: Rows per bulk upsert during backfill.
        chaos: Faults injected into the live replay; all off by default.

    """

    live_season: int = 2024
    speed: Annotated[float, Field(gt=0)] = 600.0
    max_idle_seconds: Annotated[float, Field(ge=0)] = 5.0
    batch_size: Annotated[int, Field(gt=0)] = 1000
    chaos: ChaosSettings = Field(default_factory=ChaosSettings)
