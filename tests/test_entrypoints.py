"""Exercise the CLI, metadata boundary, and optional SQL-drafting adapter."""

import json
from unittest.mock import patch

import duckdb
import pytest

from schema_rag.cli import main
from schema_rag.generation import build_prompt, draft_sql
from schema_rag.schema_extractor import load_schema


def test_custom_database_reads_metadata_only(tmp_path, capsys):
    path = tmp_path / "tiny.duckdb"
    with duckdb.connect(str(path)) as conn:
        conn.execute("""
            CREATE TABLE "trip ledger" (ride_id INTEGER, driver VARCHAR);
            INSERT INTO "trip ledger" VALUES (1, 'hidden-row-value');
            COMMENT ON TABLE "trip ledger" IS 'All journeys, by driver';
            CREATE VIEW trip_view AS SELECT * FROM "trip ledger";
        """)
    main(["ask", "journeys", "--db", str(path), "--prompt"])
    text = capsys.readouterr().out
    assert "trip ledger" in text and "driver" in text
    assert "hidden-row-value" not in text and "trip_view" not in text
    assert "customers" not in text


def test_missing_path_does_not_create_a_database(tmp_path):
    path = tmp_path / "missing.duckdb"
    with pytest.raises(ValueError, match="local DuckDB file"):
        load_schema(path)
    assert not path.exists()


def test_joins_in_prompt_are_scoped_to_retrieved_tables():
    tables = {t.table_name: t for t in load_schema()}
    prompt = build_prompt("average order value", [tables["orders"]])
    assert "customers.customer_id" not in prompt
    both = build_prompt("sales by region", [tables["orders"], tables["customers"]])
    assert "orders.customer_id = customers.customer_id" in both
    assert "subscriptions" not in both
    with pytest.raises(ValueError, match="No matching schema"):
        build_prompt("forecast", [])


def test_ollama_request_is_local_and_output_is_only_displayed(capsys):
    with patch("schema_rag.generation.HTTPConnection") as http:
        reply = http.return_value.getresponse.return_value
        reply.status = 200
        reply.read.return_value = b'{"response": "SELECT sum(amount) FROM orders"}'
        main(["ask", "total revenue", "-k", "1", "--ollama", "local-model"])
        http.assert_called_once_with("127.0.0.1", 11434, timeout=90)
        method, path, body, _ = http.return_value.request.call_args.args
        assert (method, path) == ("POST", "/api/generate")
        payload = json.loads(body)
        assert payload["model"] == "local-model"
        assert "orders" in payload["prompt"] and "customers" not in payload["prompt"]
        assert capsys.readouterr().out.strip() == "SELECT sum(amount) FROM orders"
        http.return_value.close.assert_called_once()


def test_ollama_connection_failure_is_actionable():
    with patch("schema_rag.generation.HTTPConnection") as http:
        http.return_value.request.side_effect = ConnectionRefusedError()
        with pytest.raises(RuntimeError, match="127.0.0.1"):
            draft_sql("prompt", "test")


def test_no_hits_never_triggers_generation(capsys):
    with patch("schema_rag.generation.HTTPConnection") as http, pytest.raises(SystemExit):
        main(["ask", "Tokyo weather forecast", "--ollama", "test"])
    assert "No matching schema" in capsys.readouterr().err
    http.assert_not_called()


def test_benchmark_cli(tmp_path, capsys):
    target = tmp_path / "report.md"
    main(["bench", "-k", "2", "--report", str(target)])
    assert "Recall@2" in capsys.readouterr().out
    assert "## Per-question rankings" in target.read_text(encoding="utf-8")
