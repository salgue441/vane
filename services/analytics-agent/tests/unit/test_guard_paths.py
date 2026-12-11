import pytest

from vane_agent.domain.guard_paths import looks_like_path


@pytest.mark.parametrize(
    "text",
    [
        "/etc/passwd",
        "/etc/hostname",
        "~/secrets",
        "./data.csv",
        "../up",
        "..\\up",
        "\\\\server\\share",
        "C:\\Windows\\win.ini",
        "c:/windows",
        "http://example.com/x",
        "https://example.com/x",
        "s3://bucket/key",
        "file:///etc/passwd",
        "gcs://b/k",
        "data/*.csv",
        "x.parquet",
        "X.PARQUET",
        "a/b.csv.gz",
        "dump.json",
        "stuff.duckdb",
        "stuff.db",
        "book.xlsx",
        "  /etc/passwd",
    ],
)
def test_things_that_name_files_or_urls_are_recognised(text: str) -> None:
    assert looks_like_path(text)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "hello",
        "dim_drivers",
        "Hamilton",
        "1:2",
        "a.b",
        "%Y/%m",
        "finished",
        "one row per driver",
        "50%",
        "R&D",
        "version 1.0",
    ],
)
def test_ordinary_text_is_not_mistaken_for_a_path(text: str) -> None:
    assert not looks_like_path(text)
