import json
from pathlib import Path

import duckdb
import pytest

from vane_runner.adapters.atomic import atomic_write_text
from vane_runner.adapters.duckdb_publisher import DuckDbPublisher
from vane_runner.domain.errors import PublishError
from vane_runner.snapshots import resolve_current
from vane_runner.testing import make_work_database

pytestmark = pytest.mark.integration

RUN = "20261210T100000000000Z-aaaaaa"
WRITE_POINTER = "vane_runner.adapters.duckdb_publisher.atomic_write_text"


class Setup:
    def __init__(self, root: Path) -> None:
        self.snapshots = root / "snapshots"
        self.snapshots.mkdir()
        self.work_db = root / "work.duckdb"
        self.manifest = root / "manifest.json"

    def publisher(self) -> DuckDbPublisher:
        return DuckDbPublisher(self.snapshots, self.work_db, self.manifest, "gold")


@pytest.fixture
def setup(tmp_path: Path) -> Setup:
    result = Setup(tmp_path)
    make_work_database(result.work_db, result.manifest)
    return result


def tables(database: Path) -> list[tuple[str, str, str]]:
    with duckdb.connect(str(database), read_only=True) as connection:
        return connection.execute(
            "SELECT table_schema, table_name, table_type FROM information_schema.tables"
            " ORDER BY ALL"
        ).fetchall()


def test_publish_writes_database_manifest_and_pointer(setup: Setup) -> None:
    path = setup.publisher().publish(RUN)

    ref = resolve_current(setup.snapshots)
    assert path == ref.database_path
    assert ref.run_id == RUN
    assert json.loads(ref.manifest_path.read_text()) == json.loads(setup.manifest.read_text())


def test_snapshot_holds_exactly_the_gold_models_as_tables_in_main(setup: Setup) -> None:
    path = setup.publisher().publish(RUN)

    assert tables(path) == [
        ("main", "dim_a", "BASE TABLE"),
        ("main", "mart_b", "BASE TABLE"),
    ]


def test_snapshot_rows_equal_the_working_rows(setup: Setup) -> None:
    path = setup.publisher().publish(RUN)

    with duckdb.connect(str(path), read_only=True) as connection:
        assert connection.execute("SELECT id, name FROM dim_a ORDER BY id").fetchall() == [
            (0, "n0"),
            (1, "n1"),
            (2, "n2"),
        ]
        assert connection.execute("SELECT n FROM mart_b").fetchall() == [(3,)]


def test_gold_views_are_published_as_tables(setup: Setup) -> None:
    make_work_database(setup.work_db, setup.manifest, gold_view=True)

    path = setup.publisher().publish(RUN)

    assert ("main", "v_c", "BASE TABLE") in tables(path)
    with duckdb.connect(str(path), read_only=True) as connection:
        assert connection.execute("SELECT count(*) FROM v_c").fetchone() == (3,)


def test_nothing_but_the_published_files_is_left_in_the_directory(setup: Setup) -> None:
    setup.publisher().publish(RUN)

    assert sorted(p.name for p in setup.snapshots.iterdir()) == [
        "CURRENT",
        f"gold-{RUN}.duckdb",
        f"manifest-{RUN}.json",
    ]


def test_a_model_missing_from_the_working_database_fails_without_publishing(setup: Setup) -> None:
    with duckdb.connect(str(setup.work_db)) as connection:
        connection.execute("DROP TABLE gold.mart_b")

    with pytest.raises(PublishError, match="mart_b"):
        setup.publisher().publish(RUN)

    assert list(setup.snapshots.iterdir()) == []


def test_a_failed_publish_leaves_the_current_snapshot_alone(setup: Setup) -> None:
    setup.publisher().publish(RUN)
    with duckdb.connect(str(setup.work_db)) as connection:
        connection.execute("DROP TABLE gold.dim_a")

    with pytest.raises(PublishError):
        setup.publisher().publish("20261210T110000000000Z-bbbbbb")

    assert resolve_current(setup.snapshots).run_id == RUN
    assert len(list(setup.snapshots.iterdir())) == 3


def test_a_manifest_without_gold_models_fails(setup: Setup) -> None:
    setup.manifest.write_text(json.dumps({"nodes": {}}))

    with pytest.raises(PublishError, match="no models"):
        setup.publisher().publish(RUN)


@pytest.mark.parametrize("content", ["{not json", ""])
def test_an_unreadable_manifest_fails(setup: Setup, content: str) -> None:
    setup.manifest.write_text(content)

    with pytest.raises(PublishError, match="manifest"):
        setup.publisher().publish(RUN)


def test_a_missing_manifest_fails(setup: Setup) -> None:
    setup.manifest.unlink()

    with pytest.raises(PublishError, match="manifest"):
        setup.publisher().publish(RUN)


def test_a_missing_working_database_fails(setup: Setup) -> None:
    setup.work_db.unlink()

    with pytest.raises(PublishError):
        setup.publisher().publish(RUN)

    assert list(setup.snapshots.iterdir()) == []


def test_publishing_the_same_run_twice_fails(setup: Setup) -> None:
    setup.publisher().publish(RUN)

    with pytest.raises(PublishError, match="already"):
        setup.publisher().publish(RUN)


def test_the_pointer_is_replaced_only_after_the_files_exist(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: list[tuple[bool, bool]] = []
    real = atomic_write_text

    def spy(path: Path, text: str) -> None:
        ref_db = setup.snapshots / f"gold-{text}.duckdb"
        ref_manifest = setup.snapshots / f"manifest-{text}.json"
        seen.append((ref_db.is_file(), ref_manifest.is_file()))
        real(path, text)

    monkeypatch.setattr(WRITE_POINTER, spy)

    setup.publisher().publish(RUN)

    assert seen == [(True, True)]


def test_a_failing_pointer_write_removes_the_new_files(
    setup: Setup, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(_path: Path, _text: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(WRITE_POINTER, refuse)

    with pytest.raises(PublishError, match="disk full"):
        setup.publisher().publish(RUN)

    assert list(setup.snapshots.iterdir()) == []
