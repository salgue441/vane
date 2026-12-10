"""The object store accepts boto3 path-style access and is readable by DuckDB httpfs."""

from pathlib import Path
from typing import TYPE_CHECKING

import boto3
import duckdb
import pytest
from botocore.config import Config

from tests.integration.conftest import Stack

if TYPE_CHECKING:
    from mypy_boto3_s3 import S3Client

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def s3(stack: Stack) -> "S3Client":
    return boto3.client(
        "s3",
        endpoint_url=stack.s3_endpoint,
        aws_access_key_id=stack.env["VANE_S3_ACCESS_KEY"],
        aws_secret_access_key=stack.env["VANE_S3_SECRET_KEY"],
        region_name="us-east-1",
        config=Config(s3={"addressing_style": "path"}, signature_version="s3v4"),
    )


@pytest.fixture(scope="module")
def duck(stack: Stack) -> duckdb.DuckDBPyConnection:
    con = duckdb.connect()
    con.execute("install httpfs")
    con.execute("load httpfs")
    con.execute(
        "create secret (type s3, key_id ?, secret ?, endpoint ?, url_style 'path',"
        " use_ssl false, region 'us-east-1')",
        [
            stack.env["VANE_S3_ACCESS_KEY"],
            stack.env["VANE_S3_SECRET_KEY"],
            stack.s3_endpoint.removeprefix("http://"),
        ],
    )
    return con


def test_bucket_is_created_by_the_stack(stack: Stack, s3: "S3Client") -> None:
    names = [b["Name"] for b in s3.list_buckets()["Buckets"]]
    assert stack.bucket in names


def test_put_get_and_list_with_path_style_addressing(stack: Stack, s3: "S3Client") -> None:
    s3.put_object(Bucket=stack.bucket, Key="probe/a.txt", Body=b"hello")
    body = s3.get_object(Bucket=stack.bucket, Key="probe/a.txt")["Body"].read()
    listed = s3.list_objects_v2(Bucket=stack.bucket, Prefix="probe/")["Contents"]
    assert body == b"hello"
    assert [o["Key"] for o in listed] == ["probe/a.txt"]


def test_duckdb_reads_hive_partitioned_parquet(
    stack: Stack, s3: "S3Client", duck: duckdb.DuckDBPyConnection, tmp_path: Path
) -> None:
    for day in ("2026-01-01", "2026-01-02"):
        local = tmp_path / f"{day}.parquet"
        duck.execute(f"copy (select 1 as id, 'x' as v) to '{local}' (format parquet)")
        s3.put_object(
            Bucket=stack.bucket, Key=f"circuits/dt={day}/0-0.parquet", Body=local.read_bytes()
        )

    rows = duck.execute(
        f"select dt::varchar, count(*) from read_parquet("
        f"'s3://{stack.bucket}/circuits/*/*.parquet', hive_partitioning=true)"
        " group by 1 order by 1"
    ).fetchall()

    assert rows == [("2026-01-01", 1), ("2026-01-02", 1)]


def test_empty_prefix_needs_allow_empty_and_has_no_real_columns(
    stack: Stack, duck: duckdb.DuckDBPyConnection
) -> None:
    pattern = f"s3://{stack.bucket}/never-written/*/*.parquet"
    with pytest.raises(duckdb.IOException, match="No files found"):
        duck.execute(f"select * from read_parquet('{pattern}', hive_partitioning=true)")

    relation = duck.execute(
        f"select * from read_parquet('{pattern}', hive_partitioning=true, allow_empty=true)"
    )
    assert relation.fetchall() == []
    # DuckDB cannot know the schema, so it exposes one placeholder column only.
    assert [col[0] for col in relation.description] == ["empty"]
