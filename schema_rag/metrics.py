"""Evaluate retrieved context against executable reference SQL."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from statistics import mean

from .retriever import Hit, SchemaStore
from .schema_extractor import DATA, demo_connection


@dataclass(frozen=True)
class Case:
    id: str
    question: str
    tables: frozenset[str]
    sql: str


def normalize(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return value


def benchmark_cases() -> tuple[list[Case], list[dict]]:
    """Validate trusted fixtures in a fresh, in-memory store. Never run generated SQL."""
    records = json.loads((DATA / "golden_dataset.json").read_text(encoding="utf-8"))
    return validate_cases(records)


def validate_cases(records: list[dict]) -> tuple[list[Case], list[dict]]:
    cases, ambiguous = [], []
    ids = set()
    with demo_connection() as conn:
        for record in records:
            key = record["id"]
            if key in ids or not record["question"].strip():
                raise ValueError(f"{key}: duplicate ID or missing question")
            ids.add(key)
            if "clarify" in record:
                if "sql" in record or not record["clarify"].strip():
                    raise ValueError(f"{key}: invalid clarification case")
                ambiguous.append(record)
                continue

            sql = record["sql"]
            statements = conn.extract_statements(sql)
            if len(statements) != 1 or statements[0].type.name != "SELECT":
                raise ValueError(f"{key}: expected one SELECT")
            tables = frozenset(record["tables"])
            if not tables or tables != conn.get_table_names(sql):
                raise ValueError(f"{key}: table labels disagree with the reference SQL")
            rows = [[normalize(v) for v in row] for row in conn.execute(sql).fetchall()]
            if rows != record["expected_rows"]:
                raise ValueError(f"{key}: reference query produced {rows!r}, check expected_rows")
            cases.append(Case(key, record["question"], tables, sql))
    if not cases:
        raise ValueError("The benchmark needs at least one scored question.")
    return cases, ambiguous


@dataclass(frozen=True)
class Result:
    case: Case
    hits: tuple[Hit, ...]

    @property
    def missing(self) -> frozenset[str]:
        return self.case.tables.difference(h.table for h in self.hits)

    @property
    def recall(self) -> float:
        return 1 - len(self.missing) / len(self.case.tables)

    @property
    def reciprocal_rank(self) -> float:
        for i, hit in enumerate(self.hits, 1):
            if hit.table in self.case.tables:
                return 1 / i
        return 0.0


@dataclass(frozen=True)
class Summary:
    recall: float
    mrr: float
    complete: int
    count: int
    joins_complete: int
    joins: int
    mean_tables: float

    @classmethod
    def from_results(cls, rows: list[Result]) -> Summary:
        joins = [r for r in rows if len(r.case.tables) > 1]
        return cls(
            mean(r.recall for r in rows),
            mean(r.reciprocal_rank for r in rows),
            sum(not r.missing for r in rows),
            len(rows),
            sum(not r.missing for r in joins),
            len(joins),
            mean(len(r.hits) for r in rows),
        )


def evaluate(
    store: SchemaStore, cases: list[Case], methods: tuple[str, ...], k: int
) -> dict[str, list[Result]]:
    # The index only consumes schema metadata. No labels or reference SQL enter retrieval.
    return {
        method: [Result(case, tuple(store.retrieve(case.question, method, k))) for case in cases]
        for method in methods
    }
