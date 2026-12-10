import dataclasses

from vane_replayer.domain.rows import ROW_TYPES
from vane_replayer.domain.tables import TABLE_COLUMNS, Table


def test_every_table_has_a_row_type_and_a_column_allow_list() -> None:
    assert set(ROW_TYPES) == set(Table) == set(TABLE_COLUMNS)


def test_allow_listed_columns_are_exactly_the_row_fields() -> None:
    for table, row_type in ROW_TYPES.items():
        fields = tuple(field.name for field in dataclasses.fields(row_type))
        assert TABLE_COLUMNS[table] == fields, table


def test_every_table_starts_with_the_common_key_columns() -> None:
    for columns in TABLE_COLUMNS.values():
        assert columns[:2] == ("id", "source_ref")


def test_conflict_target_is_never_updated() -> None:
    from vane_replayer.domain.tables import updatable_columns

    for table, columns in TABLE_COLUMNS.items():
        assert "id" not in updatable_columns(table)
        assert set(updatable_columns(table)) == set(columns) - {"id"}
