"""Plain Markdown output for the terminal and GitHub."""

from __future__ import annotations

from importlib.metadata import version

from .metrics import Result, Summary
from .retriever import VECTOR
from .vectors import MODEL, REVISION


def summary_table(runs: dict[str, list[Result]], k: int) -> str:
    lines = [
        f"| Method | Recall@{k} | MRR@{k} | All tables | All tables on joins | Mean tables sent |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for method, rows in runs.items():
        s = Summary.from_results(rows)
        lines.append(
            f"| {method} | {s.recall:.1%} | {s.mrr:.3f} | {s.complete}/{s.count} "
            f"| {s.joins_complete}/{s.joins} | {s.mean_tables:.2f} |"
        )
    return "\n".join(lines)


def render_report(
    runs: dict[str, list[Result]], k: int, table_count: int, ambiguous: list[dict]
) -> str:
    methods = list(runs)
    first = runs[methods[0]]
    lines = [
        f"# Schema retrieval at k = {k}",
        "",
        f"{len(first)} questions · {table_count} tables · DuckDB {version('duckdb')}",
        "",
        summary_table(runs, k),
        "",
        "Recall is averaged over questions. MRR measures the rank of the first relevant table. "
        "A complete result contains every table used by the reference SQL. "
        "The join column considers only questions that need multiple tables.",
        "",
        "The benchmark validates the reference queries against the fixture before scoring. "
        "It measures retrieval coverage. No model-generated SQL is run.",
        "",
    ]
    if any(m in VECTOR for m in methods):
        lines.extend(
            [
                f"Encoder: {MODEL} (`{REVISION}`). "
                f"FastEmbed {version('fastembed')} and Qdrant client {version('qdrant-client')}.",
                "",
            ]
        )
    if "hybrid" in runs and "bridge" in runs:
        lines.extend(["## Where a foreign-key bridge changed coverage", ""])
        changes = []
        for old, new in zip(runs["hybrid"], runs["bridge"], strict=True):
            if old.missing == new.missing:
                continue
            note = "recovered" if len(old.missing) > len(new.missing) else "lost"
            changes.append(
                f"- **{old.case.id}** {old.case.question} Replaced `{old.hits[-1].table}` "
                f"with `{new.hits[-1].table}` and {note} a required table."
            )
        lines.extend(changes or ["The two methods covered the same required tables."])
        lines.append("")
    lines.extend(
        [
            "## Per-question rankings",
            "",
            "Expand a question to inspect its ranked context and reference query. "
            "**Bold** tables are required by the SQL.",
            "",
        ]
    )
    for results in zip(*runs.values(), strict=True):
        case = results[0].case
        lines.extend(
            [
                "<details>",
                f"<summary>{case.id} · {case.question}</summary>",
                "",
                "| Method | Ranked tables | Missing |",
                "| :--- | :--- | :--- |",
            ]
        )
        for method, result in zip(methods, results, strict=True):
            names = [f"**{h.table}**" if h.table in case.tables else h.table for h in result.hits]
            lines.append(
                f"| {method} | {' → '.join(names) or '∅'} | {', '.join(sorted(result.missing)) or '—'} |"
            )
        lines.extend(["", "```sql", case.sql, "```", "", "</details>", ""])
    if ambiguous:
        lines.extend(["## Clarification cases excluded from scoring", ""])
        for row in ambiguous:
            lines.append(f"- **{row['id']}** “{row['question']}” → {row['clarify']}")
    return "\n".join(lines).rstrip() + "\n"
