"""
schema_extractor.py

Extracts structured metadata from uploaded files (CSV/Excel) or a live
database connection. Output is a list of SchemaChunk objects — these are
the units that get embedded and stored in Qdrant.

Why this matters for RAG:
  Naive RAG stores raw column names. That fails when the user asks
  "what were sales last quarter?" and the column is called "rev_q_amt".
  We store column name + type + sample values + inferred description so
  the retriever can match natural language to the right schema.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd


# ── Data models ──────────────────────────────────────────────────────────────

@dataclass
class ColumnMeta:
    name: str
    dtype: str                      # "INTEGER", "VARCHAR", "DOUBLE", etc.
    sample_values: list[Any]        # up to 5 distinct non-null values
    null_pct: float                 # 0.0–1.0
    is_numeric: bool
    is_likely_id: bool              # heuristic: ends in _id, _key, _code

    def to_text(self) -> str:
        """Human-readable representation for embedding."""
        samples = ", ".join(str(v) for v in self.sample_values[:5])
        return (
            f"column: {self.name} | type: {self.dtype} | "
            f"samples: [{samples}] | null_pct: {self.null_pct:.0%}"
        )


@dataclass
class SchemaChunk:
    """
    One chunk = one table. Stored as a single vector in Qdrant.
    The payload carries all metadata for filtering and display.
    """
    source_name: str                # filename or DB name
    table_name: str
    row_count: int
    columns: list[ColumnMeta]
    relationships: list[str] = field(default_factory=list)  # e.g. ["orders.customer_id → customers.id"]

    def to_embedding_text(self) -> str:
        """
        What we actually embed. Structured to maximise retrieval quality:
        table context first, then every column's natural-language description.
        """
        col_lines = "\n".join(f"  - {c.to_text()}" for c in self.columns)
        rel_lines = "\n".join(f"  - {r}" for r in self.relationships) or "  none detected"
        return (
            f"Table: {self.table_name} (source: {self.source_name}, {self.row_count} rows)\n"
            f"Columns:\n{col_lines}\n"
            f"Relationships:\n{rel_lines}"
        )

    def to_payload(self) -> dict:
        """Stored as Qdrant point payload — returned alongside vector search results."""
        return {
            "source_name": self.source_name,
            "table_name": self.table_name,
            "row_count": self.row_count,
            "columns": [
                {
                    "name": c.name,
                    "dtype": c.dtype,
                    "sample_values": [str(v) for v in c.sample_values],
                    "null_pct": round(c.null_pct, 3),
                    "is_numeric": c.is_numeric,
                    "is_likely_id": c.is_likely_id,
                }
                for c in self.columns
            ],
            "relationships": self.relationships,
            "embedding_text": self.to_embedding_text(),
        }


# ── Extractor ─────────────────────────────────────────────────────────────────

class SchemaExtractor:
    """
    Extracts SchemaChunks from:
      - CSV files  → loaded into an in-process DuckDB
      - Excel files → each sheet becomes a table in DuckDB
      - SQLite / Postgres → introspected directly via DuckDB's attach

    All paths go through DuckDB so SQL generation downstream is consistent.
    """

    def __init__(self):
        # In-process DuckDB — no server needed, zero cost
        self.conn = duckdb.connect(":memory:")
        self._loaded_tables: list[str] = []

    # ── Public API ────────────────────────────────────────────────────────────

    def from_file(self, path: str | Path) -> list[SchemaChunk]:
        """Load a CSV or Excel file and return schema chunks."""
        path = Path(path)
        suffix = path.suffix.lower()

        if suffix == ".csv":
            return self._load_csv(path)
        elif suffix in (".xlsx", ".xls"):
            return self._load_excel(path)
        else:
            raise ValueError(f"Unsupported file type: {suffix}. Use .csv or .xlsx")

    def from_sqlite(self, db_path: str | Path) -> list[SchemaChunk]:
        """Attach a SQLite database and extract all tables."""
        db_path = Path(db_path)
        self.conn.execute(f"ATTACH '{db_path}' AS src_db (TYPE sqlite)")
        tables = self.conn.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'src_db'"
        ).fetchall()
        chunks = []
        for (table_name,) in tables:
            chunks.append(self._extract_table(f"src_db.{table_name}", table_name, str(db_path.name)))
        return chunks

    def from_postgres(self, conn_str: str, tables: list[str] | None = None) -> list[SchemaChunk]:
        """
        Attach a Postgres DB via DuckDB's postgres_scan.
        conn_str: "host=... dbname=... user=... password=..."
        tables: explicit list, or None to introspect all public tables.
        """
        self.conn.execute("INSTALL postgres; LOAD postgres;")
        self.conn.execute(f"ATTACH '{conn_str}' AS pg (TYPE postgres)")

        if tables is None:
            result = self.conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_catalog = 'pg'"
            ).fetchall()
            tables = [row[0] for row in result]

        return [
            self._extract_table(f"pg.{t}", t, "postgres")
            for t in tables
        ]

    def get_all_tables(self) -> list[str]:
        """Returns list of table names loaded into DuckDB — used by SQL generator."""
        return self._loaded_tables.copy()

    # ── Internal helpers ──────────────────────────────────────────────────────

    def _load_csv(self, path: Path) -> list[SchemaChunk]:
        table_name = path.stem.lower().replace(" ", "_").replace("-", "_")
        self.conn.execute(
            f"CREATE OR REPLACE TABLE {table_name} AS "
            f"SELECT * FROM read_csv_auto('{path}', header=True)"
        )
        self._loaded_tables.append(table_name)
        return [self._extract_table(table_name, table_name, path.name)]

    def _load_excel(self, path: Path) -> list[SchemaChunk]:
        xl = pd.ExcelFile(path)
        chunks = []
        for sheet in xl.sheet_names:
            df = xl.parse(sheet)
            table_name = sheet.lower().replace(" ", "_").replace("-", "_")
            self.conn.execute(f"CREATE OR REPLACE TABLE {table_name} AS SELECT * FROM df")
            self._loaded_tables.append(table_name)
            chunks.append(self._extract_table(table_name, table_name, f"{path.name}:{sheet}"))
        return chunks

    def _extract_table(self, qualified_name: str, display_name: str, source: str) -> SchemaChunk:
        """Core extraction — runs profiling queries on a single table."""

        row_count = self.conn.execute(f"SELECT COUNT(*) FROM {qualified_name}").fetchone()[0]

        # Column types from DuckDB information schema
        col_info = self.conn.execute(
            f"DESCRIBE {qualified_name}"
        ).fetchdf()  # columns: column_name, column_type, null, key, default, extra

        columns: list[ColumnMeta] = []
        for _, row in col_info.iterrows():
            col_name = row["column_name"]
            dtype = row["column_type"]

            # Sample values — distinct, non-null, capped at 5
            sample_df = self.conn.execute(
                f'SELECT DISTINCT "{col_name}" FROM {qualified_name} '
                f'WHERE "{col_name}" IS NOT NULL LIMIT 5'
            ).fetchdf()
            sample_vals = sample_df.iloc[:, 0].tolist()

            # Null percentage
            null_count = self.conn.execute(
                f'SELECT COUNT(*) FROM {qualified_name} WHERE "{col_name}" IS NULL'
            ).fetchone()[0]
            null_pct = null_count / row_count if row_count > 0 else 0.0

            is_numeric = any(t in dtype.upper() for t in ("INT", "FLOAT", "DOUBLE", "DECIMAL", "NUMERIC", "BIGINT"))
            is_likely_id = any(col_name.lower().endswith(sfx) for sfx in ("_id", "_key", "_code", "id", "key"))

            columns.append(ColumnMeta(
                name=col_name,
                dtype=dtype,
                sample_values=sample_vals,
                null_pct=null_pct,
                is_numeric=is_numeric,
                is_likely_id=is_likely_id,
            ))

        return SchemaChunk(
            source_name=source,
            table_name=display_name,
            row_count=row_count,
            columns=columns,
        )
