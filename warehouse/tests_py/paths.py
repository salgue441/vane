"""Locations the warehouse tests share."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WAREHOUSE_DIR = REPO_ROOT / "warehouse"
FIXTURE_DIR = REPO_ROOT / "services" / "replayer" / "tests" / "fixtures" / "weekend"
