"""Gold labels, retrieval metrics, and checks that can run without downloading models."""

import pytest

from schema_rag.metrics import Case, Result, Summary, benchmark_cases, evaluate, validate_cases
from schema_rag.report import render_report
from schema_rag.retriever import LEXICAL, Hit, SchemaStore, fuse
from schema_rag.schema_extractor import load_schema


@pytest.fixture(scope="module")
def store():
    return SchemaStore(load_schema())


def test_reference_queries_and_clarifications():
    cases, ambiguous = benchmark_cases()
    assert len(cases) >= 30
    assert sum(len(c.tables) > 1 for c in cases) >= 15
    assert "013" in {c["id"] for c in ambiguous}
    assert {name for c in cases for name in c.tables} == {c.table_name for c in load_schema()}


def test_bad_labels_and_stale_answers_are_caught():
    record = dict(
        id="a",
        question="Order count?",
        tables=["orders"],
        sql="SELECT count(*) FROM orders",
        expected_rows=[[12]],
    )
    with pytest.raises(ValueError, match="table labels"):
        validate_cases([{**record, "tables": ["customers"]}])
    with pytest.raises(ValueError, match="expected_rows"):
        validate_cases([{**record, "expected_rows": [[11]]}])
    with pytest.raises(ValueError, match="one SELECT"):
        validate_cases([{**record, "sql": "SELECT 1; SELECT 2"}])
    with pytest.raises(ValueError, match="duplicate ID"):
        validate_cases([record, record])


def test_incomplete_join_is_not_success():
    case = Case("sample", "sales by region", frozenset({"orders", "customers"}), "")
    partial = Result(case, (Hit("returns", 1), Hit("orders", 0.5)))
    assert partial.missing == {"customers"}
    assert partial.recall == 0.5
    assert partial.reciprocal_rank == 0.5
    empty = Result(case, ())
    assert empty.recall == empty.reciprocal_rank == 0
    full = Result(case, (Hit("customers", 2), Hit("orders", 1)))
    summary = Summary.from_results([partial, empty, full])
    assert summary.complete == summary.joins_complete == 1
    assert summary.mrr == summary.recall == 0.5


def test_glossary_changes_retrieval(store):
    assert store.retrieve("total revenue", "names") == []
    assert store.retrieve("total revenue")[0].table == "orders"
    assert store.retrieve("current recurring revenue")[0].table == "subscriptions"
    assert store.retrieve("Tokyo weather forecast") == []


@pytest.mark.parametrize("question,k", [("   ", 1), ("orders", 0), ("customers", -1)])
def test_invalid_search(store, question, k):
    with pytest.raises(ValueError):
        store.retrieve(question, k=k)


def test_rank_fusion_does_not_compare_raw_scores():
    first = [Hit("a", 500), Hit("b", 10)]
    second = [Hit("b", 0.8), Hit("c", 0.7)]
    assert [h.table for h in fuse(first, second)] == ["b", "a", "c"]


def test_bridge_keeps_budget_and_only_replaces_when_needed(store):
    ranked = [Hit("payments", 3), Hit("customers", 2), Hit("inventory", 1)]
    assert [h.table for h in store._bridge(ranked)] == ["payments", "customers", "orders"]
    assert store._bridge(ranked[:2]) == ranked[:2]
    present = ranked[:2] + [Hit("orders", 1)]
    assert store._bridge(present) == present
    adjacent = [Hit("orders", 3), Hit("customers", 2), Hit("inventory", 1)]
    assert store._bridge(adjacent) == adjacent


def test_offline_benchmark_regression(store):
    cases, ambiguous = benchmark_cases()
    runs = evaluate(store, cases, LEXICAL, 3)
    summary = Summary.from_results(runs["bm25"])
    assert summary.complete / summary.count >= 0.80
    assert summary.joins_complete / summary.joins >= 0.70
    assert all(len(r.hits) <= 3 for group in runs.values() for r in group)
    report = render_report(runs, 3, len(store.tables), ambiguous)
    assert "Recall@3" in report and report.count("<details>") == len(cases)
    assert "Show me sales" in report


@pytest.mark.dense
def test_vector_methods_use_the_real_index(store):
    question = "Which customer segments experienced a failed card charge?"
    dense = store.retrieve(question, "dense", k=3)
    assert len(dense) == len({h.table for h in dense}) == 3
    assert dense == sorted(dense, key=lambda h: -h.score)
    assert {h.table for h in store.retrieve(question, "bridge")} == {
        "customers",
        "payments",
        "orders",
    }
    cases, _ = benchmark_cases()
    runs = evaluate(store, cases, ("dense", "hybrid", "bridge"), 3)
    assert all(len(r.hits) == 3 for group in runs.values() for r in group)
    assert Summary.from_results(runs["bridge"]).complete >= 25
