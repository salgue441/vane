"""Fetch the Jolpica CSV dump into the local data directory."""

import hashlib
import shutil
import uuid
import zipfile
from pathlib import Path, PurePosixPath

from vane_replayer.domain.listing import LISTING_URL, parse_listing
from vane_replayer.ports.http import HttpClient

_CHUNK = 1 << 20
_MAX_UNPACKED_BYTES = 2 << 30


class ChecksumMismatchError(Exception):
    """The downloaded archive does not match the hash in the listing."""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


def _extract_csv_files(archive: Path, destination: Path) -> None:
    """Unpack the CSV files flat into ``destination``.

    Directory components are dropped, so a hostile archive cannot write
    outside it, and anything that is not a CSV file is ignored.
    """
    with zipfile.ZipFile(archive) as bundle:
        members = [m for m in bundle.infolist() if PurePosixPath(m.filename).suffix == ".csv"]
        if sum(m.file_size for m in members) > _MAX_UNPACKED_BYTES:
            raise ValueError("archive unpacks to more than the allowed size")
        for member in members:
            name = PurePosixPath(member.filename).name
            with bundle.open(member) as source, (destination / name).open("wb") as out:
                shutil.copyfileobj(source, out)


def fetch_dump(http: HttpClient, data_dir: Path) -> Path:
    """Download the delayed CSV dump, verify it and unpack it.

    The dump lands in ``<data_dir>/jolpica/<sha256>/``. If that directory
    exists nothing is downloaded. Otherwise the archive is downloaded and
    unpacked into a temporary directory next to it, verified against the
    listing's hash, and moved into place with a rename, so the target is
    either absent or complete.

    Args:
        http: Client used for the listing and the download.
        data_dir: Root of the local data cache.

    Returns:
        The directory holding the CSV files.

    Raises:
        ChecksumMismatchError: the archive's hash differs from the listing's.

    """
    release = parse_listing(http.get_json(LISTING_URL))
    root = data_dir / "jolpica"
    target = root / release.sha256
    if target.is_dir():
        return target
    staging = root / f".{release.sha256}.{uuid.uuid4().hex}"
    staging.mkdir(parents=True)
    try:
        archive = staging / "dump.zip"
        http.download(release.url, archive)
        actual = _sha256(archive)
        if actual != release.sha256:
            raise ChecksumMismatchError(f"expected {release.sha256}, got {actual}")
        unpacked = staging / "csv"
        unpacked.mkdir()
        _extract_csv_files(archive, unpacked)
        unpacked.rename(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
    return target


def latest_dump_dir(data_dir: Path) -> Path:
    """Return the most recently fetched dump directory.

    Raises:
        FileNotFoundError: no dump has been fetched yet.

    """
    root = data_dir / "jolpica"
    fetched = (
        [p for p in root.iterdir() if p.is_dir() and not p.name.startswith(".")]
        if root.is_dir()
        else []
    )
    if not fetched:
        raise FileNotFoundError(f"no dump under {root}; run `make data` first")
    return max(fetched, key=lambda path: path.stat().st_mtime)
