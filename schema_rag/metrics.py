"""
metrics.py

Four evaluation metrics for the BI co-pilot. These run on every git push
via pytest. The goal is to catch regressions before they reach users.

Metrics:
  1. sql_execution_rate   — does the generated SQL actually run without error?
  2. result_accuracy      — does the returned number/answer match the golden answer?
  3. citation_recall      — did the agent cite the correct columns/tables?
  4. hallucination_rate   — did the agent assert facts not present in the query result?

Why LLM-as-judge for metrics 3 and 4:
  String matching breaks on paraphrasing ("revenue" vs "total sales").
  We use Claude as the judge because it's the most reliable at faithfulness
  scoring — we spend our Anthropic credits here, not on user queries.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

import duckdb


# ── Result types ──────────────────────────────────────────────────────────────

@dataclass
class EvalResult:
    question: str
    sql_executed: bool
    result_accurate: bool | None        # None if SQL failed (can't measure)
    citation_recall: float              # 0.0–1.0
    hallucination_detected: bool
    sql_generated: str
    answer_generated: str
    notes: str = ""

    def passed(self) -> bool:
        """A case passes if SQL runs, answer is accurate, and no hallucination."""
        return (
            self.sql_executed
            and (self.result_accurate is True)
            and not self.hallucination_detected
        )

    def to_dict(self) -> dict:
        return {
            "question": self.question,
            "sql_executed": self.sql_executed,
            "result_accurate": self.result_accurate,
            "citation_recall": round(self.citation_recall, 3),
            "hallucination_detected": self.hallucination_detected,
            "passed": self.passed(),
            "notes": self.notes,
        }


@dataclass
class EvalSummary:
    total: int
    passed: int
    sql_execution_rate: float
    result_accuracy_rate: float
    avg_citation_recall: float
    hallucination_rate: float

    def __str__(self) -> str:
        return (
            f"Eval summary ({self.passed}/{self.total} passed)\n"
            f"  SQL execution rate:    {self.sql_execution_rate:.1%}\n"
            f"  Result accuracy rate:  {self.result_accuracy_rate:.1%}\n"
            f"  Avg citation recall:   {self.avg_citation_recall:.1%}\n"
            f"  Hallucination rate:    {self.hallucination_rate:.1%}"
        )


# ── Metric 1: SQL execution ───────────────────────────────────────────────────

def check_sql_execution(sql: str, conn: duckdb.DuckDBPyConnection) -> tuple[bool, str]:
    """
    Tries to execute the SQL. Returns (success, error_message).
    Uses EXPLAIN first (no data scan) then actual execute for SELECT.
    """
    try:
        conn.execute(f"EXPLAIN {sql}")
        conn.execute(sql)
        return True, ""
    except Exception as e:
        return False, str(e)


# ── Metric 2: Result accuracy ─────────────────────────────────────────────────

def check_result_accuracy(
    actual_result: Any,
    golden_answer: Any,
    tolerance: float = 0.02,
) -> bool:
    """
    Compares the agent's answer to the golden answer.

    For numeric answers: within `tolerance` relative error (default 2%).
    For string answers: exact match after lowercasing and stripping whitespace.
    For list answers: set equality (order doesn't matter).

    golden_answer format in golden_dataset.json:
      { "type": "numeric", "value": 142500.0 }
      { "type": "string",  "value": "north region" }
      { "type": "list",    "value": ["q1", "q2", "q3"] }
    """
    ga_type = golden_answer.get("type")
    ga_val = golden_answer.get("value")

    if ga_type == "numeric":
        try:
            actual_num = float(str(actual_result).replace(",", "").replace("$", ""))
            return abs(actual_num - ga_val) / (abs(ga_val) + 1e-9) <= tolerance
        except (ValueError, TypeError):
            return False

    elif ga_type == "string":
        return str(actual_result).strip().lower() == str(ga_val).strip().lower()

    elif ga_type == "list":
        actual_list = [str(x).strip().lower() for x in (actual_result if isinstance(actual_result, list) else [actual_result])]
        golden_list = [str(x).strip().lower() for x in ga_val]
        return set(actual_list) == set(golden_list)

    return False


# ── Metric 3: Citation recall ─────────────────────────────────────────────────

def check_citation_recall(
    citations_returned: list[str],
    golden_citations: list[str],
) -> float:
    """
    What fraction of the expected tables/columns were cited?

    citations_returned: e.g. ["orders.amount", "orders.created_at", "customers.region"]
    golden_citations:   e.g. ["orders.amount", "customers.region"]

    Returns recall (not precision) — we care that required citations are present,
    not that extra citations are absent.
    """
    if not golden_citations:
        return 1.0  # nothing required, nothing missed

    golden_set = {c.strip().lower() for c in golden_citations}
    returned_set = {c.strip().lower() for c in citations_returned}

    hits = golden_set & returned_set
    return len(hits) / len(golden_set)


# ── Metric 4: Hallucination detection (LLM-as-judge) ─────────────────────────

def check_hallucination(
    question: str,
    sql_result_json: str,
    agent_answer: str,
    anthropic_client: Any,           # anthropic.Anthropic instance
) -> tuple[bool, str]:
    """
    Asks Claude to judge whether the agent's answer contains claims that
    cannot be supported by the SQL result.

    Returns (hallucination_detected: bool, explanation: str).

    This is the one place we spend Anthropic credits — it's worth it because
    hallucinated numbers in a BI tool are the most damaging failure mode.
    """

    prompt = f"""You are evaluating a business intelligence assistant's answer for factual accuracy.

QUESTION ASKED:
{question}

SQL QUERY RESULT (the only ground truth the agent had access to):
{sql_result_json}

AGENT'S ANSWER:
{agent_answer}

Your task: determine if the agent's answer contains any specific factual claims
(numbers, percentages, rankings, comparisons, dates) that CANNOT be verified
from the SQL query result above.

Respond with valid JSON only:
{{
  "hallucination_detected": true | false,
  "explanation": "brief explanation of what was or was not supported"
}}

Rules:
- Minor paraphrasing of column names is fine ("revenue" for "total_amount")
- Rounding to 2 decimal places is fine
- If the answer says "I don't have enough data" when result is empty, that's fine
- Flag anything that introduces specific numbers not in the result"""

    response = anthropic_client.messages.create(
        model="claude-sonnet-4-20250514",
        max_tokens=256,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = response.content[0].text.strip()

    # Strip markdown fences if present
    raw = re.sub(r"^```json\s*|```$", "", raw, flags=re.MULTILINE).strip()

    try:
        parsed = json.loads(raw)
        return parsed["hallucination_detected"], parsed.get("explanation", "")
    except (json.JSONDecodeError, KeyError):
        # If judge response is malformed, be conservative and flag it
        return True, f"Judge response could not be parsed: {raw[:100]}"
