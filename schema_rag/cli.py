"""Command-line entry points for one question or a reproducible experiment."""

from __future__ import annotations

import argparse
from pathlib import Path

import duckdb

from .generation import build_prompt, draft_sql
from .metrics import benchmark_cases, evaluate
from .report import render_report, summary_table
from .retriever import LEXICAL, VECTOR, SchemaStore
from .schema_extractor import load_schema


def positive(value: str) -> int:
    k = int(value)
    if k < 1:
        raise argparse.ArgumentTypeError("k must be at least one")
    return k


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(prog="schema-rag", description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    ask = commands.add_parser("ask", help="Rank tables for a natural-language question.")
    ask.add_argument("question")
    ask.add_argument("--method", choices=LEXICAL + VECTOR, default="bm25")
    ask.add_argument("--db", type=Path, help="Read metadata from a trusted local DuckDB file.")
    output = ask.add_mutually_exclusive_group()
    output.add_argument("--prompt", action="store_true", help="Print only the grounded SQL prompt.")
    output.add_argument("--ollama", metavar="MODEL", help="Draft SQL with a local Ollama model.")
    bench = commands.add_parser("bench", help="Compare retrieval methods on the bundled store.")
    bench.add_argument("--dense", action="store_true", help="Also run dense, hybrid and bridge.")
    bench.add_argument(
        "--report", type=Path, help="Write a Markdown report with per-question traces."
    )
    for cmd in (ask, bench):
        cmd.add_argument("-k", "--k", type=positive, default=3, help="Maximum tables per prompt.")
    return cli


def ask(args: argparse.Namespace) -> None:
    store = SchemaStore(load_schema(args.db))
    hits = store.retrieve(args.question, args.method, args.k)
    tables = [store.tables[h.table] for h in hits]
    if args.prompt or args.ollama:
        prompt = build_prompt(args.question, tables)
        print(draft_sql(prompt, args.ollama) if args.ollama else prompt)
        return
    if not hits:
        print("No matching tables. Try a different method or rephrase the question.")
        return
    names = {h.table for h in hits}
    for rank, (hit, table) in enumerate(zip(hits, tables, strict=True), start=1):
        score = f"{hit.score:.4f}" if hit.score is not None else "FK"
        why = f" · {hit.reason}" if hit.reason else ""
        print(f"{rank}. {hit.table} [{score}]{why}")
        print("   " + ", ".join(c.name for c in table.columns))
        for key in table.relationships:
            if key.target in names:
                print(f"   {key.describe()}")


def bench(args: argparse.Namespace) -> None:
    cases, ambiguous = benchmark_cases()
    store = SchemaStore(load_schema())
    methods = LEXICAL + VECTOR if args.dense else LEXICAL
    runs = evaluate(store, cases, methods, args.k)
    print(summary_table(runs, args.k))
    print(f"Validated {len(cases)} reference queries.")
    if ambiguous:
        noun = "question" if len(ambiguous) == 1 else "questions"
        print(f"Excluded {len(ambiguous)} ambiguous {noun} from scoring.")
    if args.report:
        if args.report.suffix.lower() != ".md":
            raise ValueError("Use a .md filename for the report.")
        report = render_report(runs, args.k, len(store.tables), ambiguous)
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(report, encoding="utf-8")
        print(f"Wrote {args.report}")


def main(argv: list[str] | None = None) -> None:
    cli = parser()
    args = cli.parse_args(argv)
    try:
        (ask if args.command == "ask" else bench)(args)
    except (ValueError, RuntimeError, OSError, duckdb.Error) as exc:
        cli.error(str(exc))
