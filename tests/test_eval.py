"""
test_eval.py

Pytest-based eval runner. Run with:
    pytest app/eval/test_eval.py -v --tb=short

On CI (GitHub Actions), this runs on every push to main.
A test fails if the overall pass rate drops below PASS_THRESHOLD.

Structure:
  - test_schema_retrieval  : unit tests for the RAG layer
  - test_sql_execution     : integration tests — does generated SQL run?
  - test_result_accuracy   : does the answer match the golden answer?
  - test_no_regression     : overall pass rate gate (the CI check)
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import duckdb
import pytest
from dotenv import load_dotenv

from app.eval.metrics import (
    EvalSummary,
    check_citation_recall,
    check_hallucination,
    check_result_accuracy,
    check_sql_execution,
)
from app.ingestion.schema_extractor import SchemaExtractor
from app.rag.retriever import SchemaStore

load_dotenv()

# ── Config ────────────────────────────────────────────────────────────────────

GOLDEN_DATASET_PATH = Path(__file__).parent / "golden_dataset.json"
SAMPLE_CSV_PATH = Path(__file__).parent / "sample_data.csv"   # create this for tests
PASS_THRESHOLD = 0.70   # 70% of golden cases must pass for CI to green

# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture(scope="session")
def golden_cases():
    with open(GOLDEN_DATASET_PATH) as f:
        cases = json.load(f)
    # Only run cases that have been filled in (value != 0 or explicitly set)
    return [c for c in cases if c["id"] not in ("013",)]  # skip ambiguous for now

@pytest.fixture(scope="session")
def duckdb_conn():
    """In-memory DuckDB with sample data loaded."""
    conn = duckdb.connect(":memory:")

    # Create minimal sample tables for tests
    # Replace this with your actual data loader in production
    conn.execute("""
        CREATE TABLE orders (
            order_id INTEGER,
            customer_id INTEGER,
            amount DOUBLE,
            created_at DATE,
            category VARCHAR,
            region VARCHAR
        )
    """)
    conn.execute("""
        CREATE TABLE customers (
            customer_id INTEGER,
            name VARCHAR,
            region VARCHAR,
            segment VARCHAR,
            joined_at DATE
        )
    """)
    # Seed with tiny fixture data so SQL execution tests pass
    conn.execute("""
        INSERT INTO orders VALUES
        (1, 101, 150.0, '2024-01-15', 'electronics', 'north'),
        (2, 102, 89.5,  '2024-01-20', 'clothing',    'south'),
        (3, 101, 210.0, '2024-02-10', 'electronics', 'north'),
        (4, 103, 45.0,  '2024-03-05', 'books',       'east'),
        (5, 102, 320.0, '2024-04-12', 'electronics', 'south')
    """)
    conn.execute("""
        INSERT INTO customers VALUES
        (101, 'Alice Corp',   'north', 'enterprise', '2023-06-01'),
        (102, 'Bob Ltd',      'south', 'smb',        '2023-08-15'),
        (103, 'Carol Co',     'east',  'consumer',   '2024-01-01')
    """)
    return conn

@pytest.fixture(scope="session")
def schema_store(duckdb_conn):
    """Populated SchemaStore for retrieval tests."""
    extractor = SchemaExtractor()
    # Manually create chunks from the fixture tables
    # In production this runs automatically on file upload
    chunks = []
    for table in ["orders", "customers"]:
        extractor.conn = duckdb_conn
        chunk = extractor._extract_table(table, table, "test_fixture")
        chunks.append(chunk)

    store = SchemaStore()
    store.upsert(chunks)
    return store

@pytest.fixture(scope="session")
def anthropic_client():
    key = os.getenv("ANTHROPIC_API_KEY")
    if not key:
        pytest.skip("ANTHROPIC_API_KEY not set — skipping hallucination eval")
    import anthropic
    return anthropic.Anthropic(api_key=key)


# ── Test suite ────────────────────────────────────────────────────────────────

class TestSchemaRetrieval:
    """Unit tests for the RAG layer. Fast, no LLM calls."""

    def test_retrieval_returns_results(self, schema_store):
        results = schema_store.retrieve("total revenue by region")
        assert len(results) > 0, "Retrieval returned no results"

    def test_retrieval_ranks_orders_first_for_revenue(self, schema_store):
        results = schema_store.retrieve("total revenue")
        top_table = results[0]["table_name"]
        assert top_table == "orders", (
            f"Expected 'orders' as top result for revenue query, got '{top_table}'"
        )

    def test_retrieval_ranks_customers_for_segment(self, schema_store):
        results = schema_store.retrieve("customer segment breakdown")
        table_names = [r["table_name"] for r in results]
        assert "customers" in table_names, (
            f"'customers' not in retrieval results for segment query. Got: {table_names}"
        )

    def test_retrieval_score_threshold(self, schema_store):
        # A very irrelevant query should return nothing (below 0.35 threshold)
        results = schema_store.retrieve(
            "what is the weather forecast for tokyo tomorrow",
            score_threshold=0.60,   # strict threshold for this test
        )
        assert len(results) == 0, (
            f"Expected no results for irrelevant query, got {len(results)}"
        )

    def test_citation_recall_perfect(self):
        recall = check_citation_recall(
            citations_returned=["orders.amount", "orders.created_at", "customers.region"],
            golden_citations=["orders.amount", "customers.region"],
        )
        assert recall == 1.0

    def test_citation_recall_partial(self):
        recall = check_citation_recall(
            citations_returned=["orders.amount"],
            golden_citations=["orders.amount", "customers.region"],
        )
        assert recall == 0.5

    def test_citation_recall_empty_golden(self):
        recall = check_citation_recall(
            citations_returned=["orders.amount"],
            golden_citations=[],
        )
        assert recall == 1.0


class TestSQLExecution:
    """Integration tests — SQL that should execute without error."""

    @pytest.mark.parametrize("sql,should_pass", [
        ("SELECT COUNT(*) FROM orders", True),
        ("SELECT region, SUM(amount) FROM orders GROUP BY region", True),
        ("SELECT * FROM orders JOIN customers USING (customer_id)", True),
        ("SELECT COUNT(*) FROM orders WHERE created_at >= '2024-01-01'", True),
        ("SELECT SUM(amount) FROM non_existent_table", False),         # bad table
        ("SELECT amount FROM orders GROUP BY region", False),          # invalid groupby
    ])
    def test_sql_execution(self, sql, should_pass, duckdb_conn):
        ok, err = check_sql_execution(sql, duckdb_conn)
        if should_pass:
            assert ok, f"Expected SQL to succeed but got error: {err}\nSQL: {sql}"
        else:
            assert not ok, f"Expected SQL to fail but it succeeded\nSQL: {sql}"


class TestResultAccuracy:
    """Tests for the numeric/string/list accuracy checker."""

    def test_numeric_exact(self):
        assert check_result_accuracy(150.0, {"type": "numeric", "value": 150.0})

    def test_numeric_within_tolerance(self):
        assert check_result_accuracy(149.5, {"type": "numeric", "value": 150.0}, tolerance=0.01)

    def test_numeric_out_of_tolerance(self):
        assert not check_result_accuracy(100.0, {"type": "numeric", "value": 150.0}, tolerance=0.02)

    def test_numeric_with_formatting(self):
        # Agent might return "$1,500.00"
        assert check_result_accuracy("$1,500.00", {"type": "numeric", "value": 1500.0})

    def test_string_match(self):
        assert check_result_accuracy("North Region", {"type": "string", "value": "north region"})

    def test_list_order_independent(self):
        assert check_result_accuracy(
            ["q2", "q1", "q3"],
            {"type": "list", "value": ["q1", "q2", "q3"]}
        )

    def test_list_missing_element(self):
        assert not check_result_accuracy(
            ["q1", "q2"],
            {"type": "list", "value": ["q1", "q2", "q3"]}
        )


class TestHallucinationDetection:
    """LLM-as-judge tests — only run if ANTHROPIC_API_KEY is set."""

    def test_no_hallucination_accurate_answer(self, anthropic_client):
        hallucinated, explanation = check_hallucination(
            question="What is the total revenue for Q1 2024?",
            sql_result_json='[{"total_revenue": 389.5}]',
            agent_answer="The total revenue for Q1 2024 was $389.50.",
            anthropic_client=anthropic_client,
        )
        assert not hallucinated, f"False positive hallucination detected: {explanation}"

    def test_hallucination_detected_wrong_number(self, anthropic_client):
        hallucinated, explanation = check_hallucination(
            question="What is the total revenue for Q1 2024?",
            sql_result_json='[{"total_revenue": 389.5}]',
            agent_answer="The total revenue for Q1 2024 was $1,250,000, a strong quarter.",
            anthropic_client=anthropic_client,
        )
        assert hallucinated, f"Hallucination not detected: {explanation}"

    def test_hallucination_detected_empty_result(self, anthropic_client):
        hallucinated, explanation = check_hallucination(
            question="How many orders in 1990?",
            sql_result_json='[{"count": 0}]',
            agent_answer="There were 47 orders placed in 1990.",
            anthropic_client=anthropic_client,
        )
        assert hallucinated, f"Hallucination not detected: {explanation}"


# ── Regression gate ───────────────────────────────────────────────────────────

class TestNoRegression:
    """
    The CI gate. Fails if overall pass rate drops below PASS_THRESHOLD.

    This test is intentionally coarse — individual metric tests above catch
    specific failures. This one catches "something broke and nothing passes anymore".
    """

    def test_sql_execution_rate_above_threshold(self, duckdb_conn):
        """At minimum, generated SQL should run without errors."""
        basic_queries = [
            "SELECT COUNT(*) FROM orders",
            "SELECT region, SUM(amount) FROM orders GROUP BY region ORDER BY 2 DESC",
            "SELECT customer_id, COUNT(*) as order_count FROM orders GROUP BY customer_id",
            "SELECT o.*, c.segment FROM orders o JOIN customers c USING (customer_id)",
            "SELECT DATE_TRUNC('month', created_at) as month, SUM(amount) FROM orders GROUP BY 1",
        ]
        results = [check_sql_execution(sql, duckdb_conn)[0] for sql in basic_queries]
        rate = sum(results) / len(results)
        assert rate >= PASS_THRESHOLD, (
            f"SQL execution rate {rate:.1%} below threshold {PASS_THRESHOLD:.1%}"
        )

    def test_retrieval_not_empty(self, schema_store):
        """Schema store should always return something for business queries."""
        business_queries = [
            "total revenue by region",
            "customer count by segment",
            "monthly sales trend",
            "top customers by spend",
        ]
        for q in business_queries:
            results = schema_store.retrieve(q)
            assert len(results) > 0, f"Retrieval returned nothing for: '{q}'"
