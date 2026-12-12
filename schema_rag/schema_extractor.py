"""Extract one searchable document per table, without sampling application rows."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import duckdb

DATA = Path(__file__).parent / "data"


@dataclass(frozen=True)
class ColumnMeta:
    name: str
    dtype: str
    description: str = ""


@dataclass(frozen=True)
class ForeignKey:
    table: str
    columns: tuple[str, ...]
    target: str
    target_columns: tuple[str, ...]

    def describe(self) -> str:
        return " AND ".join(
            f"{self.table}.{left} = {self.target}.{right}"
            for left, right in zip(self.columns, self.target_columns, strict=True)
        )


@dataclass(frozen=True)
class SchemaChunk:
    table_name: str
    columns: tuple[ColumnMeta, ...]
    description: str = ""
    relationships: tuple[ForeignKey, ...] = ()

    def to_embedding_text(self, *, enriched: bool = True) -> str:
        # Keep identifiers identical across the two lexical treatments.
        terms = [self.table_name, *(col.name for col in self.columns)]
        identifiers = " ".join(terms).replace("_", " ")
        if not enriched:
            return identifiers
        notes = [self.description, *(col.description for col in self.columns)]
        return " ".join([identifiers, *filter(None, notes)])


def demo_connection() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:", config={"enable_external_access": False})
    conn.execute((DATA / "store.sql").read_text(encoding="utf-8"))
    return conn


def extract_schema(conn: duckdb.DuckDBPyConnection) -> list[SchemaChunk]:
    """Only catalog metadata from base tables in the current database's main schema."""
    rows = conn.execute("""
        SELECT t.table_name, t.comment, c.column_name, c.data_type, c.comment
        FROM duckdb_tables() t
        JOIN duckdb_columns() c USING (database_name, schema_name, table_name)
        WHERE t.database_name = current_database() AND t.schema_name = 'main'
          AND NOT t.internal AND NOT t.temporary
        ORDER BY t.table_name, c.column_index
    """).fetchall()
    columns = defaultdict(list)
    descriptions = {}
    for table, note, name, dtype, detail in rows:
        columns[table].append(ColumnMeta(name, dtype, detail or ""))
        descriptions[table] = note or ""

    links = defaultdict(list)
    for table, local, target, remote in conn.execute("""
        SELECT table_name, constraint_column_names, referenced_table, referenced_column_names
        FROM duckdb_constraints()
        WHERE database_name = current_database() AND schema_name = 'main'
          AND constraint_type = 'FOREIGN KEY'
        ORDER BY table_name, constraint_index
    """).fetchall():
        if target in columns:
            links[table].append(ForeignKey(table, tuple(local), target, tuple(remote)))

    if not columns:
        raise ValueError("No base tables found in the main schema.")
    return [
        SchemaChunk(name, tuple(cols), descriptions[name], tuple(links[name]))
        for name, cols in columns.items()
    ]


def load_schema(db_path: Path | None = None) -> list[SchemaChunk]:
    if db_path is None:
        with demo_connection() as conn:
            return extract_schema(conn)

    if not db_path.is_file():
        raise ValueError(f"Expected a local DuckDB file: {db_path}")
    with duckdb.connect(
        str(db_path.resolve()), read_only=True, config={"enable_external_access": False}
    ) as conn:
        return extract_schema(conn)
