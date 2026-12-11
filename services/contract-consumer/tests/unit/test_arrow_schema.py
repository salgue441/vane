import pyarrow as pa
import pytest

from vane_consumer.adapters.arrow_schema import arrow_type, bronze_schema
from vane_consumer.domain.fields import FieldKind
from vane_contracts.catalog import default_registry
from vane_contracts.domain.registry import ContractRegistry

UTC_US = pa.timestamp("us", tz="UTC")


@pytest.mark.parametrize(
    ("kind", "expected"),
    [
        (FieldKind.UUID, pa.string()),
        (FieldKind.DATETIME, UTC_US),
        (FieldKind.DATE, pa.date32()),
        (FieldKind.DECIMAL, pa.decimal128(7, 2)),
        (FieldKind.STRING, pa.string()),
        (FieldKind.BOOL, pa.bool_()),
        (FieldKind.INT, pa.int64()),
    ],
)
def test_each_field_kind_has_one_arrow_type(kind: FieldKind, expected: pa.DataType) -> None:
    assert arrow_type(kind) == expected


def test_every_field_kind_is_mapped() -> None:
    for kind in FieldKind:
        assert isinstance(arrow_type(kind), pa.DataType)


@pytest.fixture(scope="module")
def registry() -> ContractRegistry:
    return default_registry()


def test_the_session_entries_schema_follows_the_contract(registry: ContractRegistry) -> None:
    schema = bronze_schema(registry.model("session_entries"))
    assert schema.field("id").type == pa.string()
    assert schema.field("created_at").type == UTC_US
    assert schema.field("points").type == pa.decimal128(7, 2)
    assert schema.field("status").type == pa.string()
    assert schema.field("is_final").type == pa.bool_()
    assert schema.field("position").type == pa.int64()


def test_the_drivers_schema_has_a_date32_birth_date(registry: ContractRegistry) -> None:
    assert bronze_schema(registry.model("drivers")).field("date_of_birth").type == pa.date32()


def test_nullability_follows_the_contract(registry: ContractRegistry) -> None:
    schema = bronze_schema(registry.model("session_entries"))
    assert not schema.field("id").nullable
    assert not schema.field("is_final").nullable
    assert schema.field("points").nullable
    assert schema.field("position").nullable


def test_metadata_columns_follow_the_contract_fields(registry: ContractRegistry) -> None:
    schema = bronze_schema(registry.model("circuits"))
    assert schema.names == [
        "id",
        "source_ref",
        "created_at",
        "updated_at",
        "reference",
        "name",
        "locality",
        "country",
        "country_code",
        "_op",
        "_lsn",
        "_source_ts_ms",
        "_contract_version",
        "_ingested_at",
    ]
    assert schema.field("_op").type == pa.string()
    assert schema.field("_lsn").type == pa.int64()
    assert schema.field("_source_ts_ms").type == pa.int64()
    assert schema.field("_contract_version").type == pa.int32()
    assert schema.field("_ingested_at").type == UTC_US
    assert not schema.field("_op").nullable


def test_every_stream_has_a_schema(registry: ContractRegistry) -> None:
    for stream in registry.streams():
        assert bronze_schema(registry.model(stream)).names[-5:][0] == "_op"
