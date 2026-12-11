import hashlib
import io
import os
import zipfile
from collections.abc import Mapping
from pathlib import Path

import pytest

from vane_replayer.app.fetch import ChecksumMismatchError, fetch_dump, latest_dump_dir
from vane_replayer.domain.listing import DumpRelease, parse_listing


def make_zip(files: Mapping[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


def listing(sha256: str, url: str = "https://example.test/delayed.zip") -> dict[str, object]:
    return {
        "latest_dumps": {},
        "delayed_dumps": {
            "csv": {"dump_type": "csv", "file_hash": sha256, "download_url": url, "file_size": 1},
            "sql": {"dump_type": "sql", "file_hash": "x", "download_url": "u", "file_size": 1},
        },
        "delay_days": 14,
    }


class FakeHttp:
    def __init__(self, archive: bytes, sha256: str | None = None) -> None:
        self.archive = archive
        self.sha256 = sha256 or hashlib.sha256(archive).hexdigest()
        self.requests: list[str] = []

    def get_json(self, url: str) -> Mapping[str, object]:
        self.requests.append(url)
        return listing(self.sha256)

    def download(self, url: str, destination: Path) -> None:
        self.requests.append(url)
        destination.write_bytes(self.archive)


ARCHIVE = make_zip({"formula_one_round.csv": "id\n1\n", "formula_one_lap.csv": "id\n"})


def test_parse_listing_reads_the_delayed_csv_dump() -> None:
    release = parse_listing(listing("abc"))

    assert release == DumpRelease(url="https://example.test/delayed.zip", sha256="abc")


@pytest.mark.parametrize("payload", [{}, {"delayed_dumps": {}}, {"delayed_dumps": {"csv": {}}}])
def test_parse_listing_rejects_unexpected_shapes(payload: Mapping[str, object]) -> None:
    with pytest.raises(ValueError, match="listing"):
        parse_listing(payload)


def test_fetch_extracts_into_a_directory_named_by_the_hash(tmp_path: Path) -> None:
    http = FakeHttp(ARCHIVE)

    target = fetch_dump(http, tmp_path)

    assert target == tmp_path / "jolpica" / hashlib.sha256(ARCHIVE).hexdigest()
    assert sorted(path.name for path in target.iterdir()) == [
        "formula_one_lap.csv",
        "formula_one_round.csv",
    ]
    assert (target / "formula_one_round.csv").read_text() == "id\n1\n"


def test_fetch_leaves_no_temporary_files_behind(tmp_path: Path) -> None:
    fetch_dump(FakeHttp(ARCHIVE), tmp_path)

    assert [path.name for path in (tmp_path / "jolpica").iterdir()] == [
        hashlib.sha256(ARCHIVE).hexdigest()
    ]


def test_fetch_is_a_no_op_when_the_hash_directory_exists(tmp_path: Path) -> None:
    http = FakeHttp(ARCHIVE)
    first = fetch_dump(http, tmp_path)
    http.requests.clear()

    second = fetch_dump(http, tmp_path)

    assert second == first
    assert http.requests == ["https://api.jolpi.ca/data/dumps/download/"]


def test_fetch_rejects_a_download_that_does_not_match_the_listing(tmp_path: Path) -> None:
    http = FakeHttp(ARCHIVE, sha256="0" * 64)

    with pytest.raises(ChecksumMismatchError, match=r"expected 0{64}"):
        fetch_dump(http, tmp_path)

    assert list((tmp_path / "jolpica").iterdir()) == []


def test_failed_download_leaves_nothing_behind(tmp_path: Path) -> None:
    class Failing(FakeHttp):
        def download(self, url: str, destination: Path) -> None:
            destination.write_bytes(b"partial")
            raise ConnectionError(url)

    with pytest.raises(ConnectionError):
        fetch_dump(Failing(ARCHIVE), tmp_path)

    assert list((tmp_path / "jolpica").iterdir()) == []


def test_extraction_flattens_paths_and_skips_other_files(tmp_path: Path) -> None:
    archive = make_zip(
        {
            "../../evil.csv": "x",
            "nested/formula_one_driver.csv": "id\n",
            "README.txt": "ignored",
            "empty/": "",
        }
    )

    target = fetch_dump(FakeHttp(archive), tmp_path)

    assert sorted(path.name for path in target.iterdir()) == ["evil.csv", "formula_one_driver.csv"]
    assert not (tmp_path / "evil.csv").exists()


def test_latest_dump_dir_is_the_most_recently_fetched(tmp_path: Path) -> None:
    older = tmp_path / "jolpica" / "a"
    newer = tmp_path / "jolpica" / "b"
    older.mkdir(parents=True)
    newer.mkdir()
    (tmp_path / "jolpica" / ".tmp-x").mkdir()
    os.utime(older, (1, 1))
    os.utime(newer, (2, 2))

    assert latest_dump_dir(tmp_path) == newer


def test_latest_dump_dir_without_a_fetch_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="make data"):
        latest_dump_dir(tmp_path)


def test_an_archive_that_unpacks_too_large_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("vane_replayer.app.fetch._MAX_UNPACKED_BYTES", 3)

    with pytest.raises(ValueError, match="allowed size"):
        fetch_dump(FakeHttp(ARCHIVE), tmp_path)

    assert list((tmp_path / "jolpica").iterdir()) == []
