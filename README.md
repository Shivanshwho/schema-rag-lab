# Schema RAG Lab

**Which tables should a language model see before it writes SQL?**

> Which customer segments experienced a failed card charge?

The hybrid retriever finds `payments`, `customers` and `support_tickets`. The first two sound right, but neither has the key needed to reach the other. With a three-table limit, the foreign-key experiment trades `support_tickets` for `orders`. Now the model can follow both joins.

```sql
SELECT DISTINCT c.segment
FROM payments p
JOIN orders o ON p.order_id = o.order_id
JOIN customers c ON o.customer_id = c.customer_id
WHERE p.status = 'failed' AND p.method = 'card';
```

That reference query returns `smb` in the bundled store. [Inspect the fixture](schema_rag/data/store.sql) · [Read the experiment report](reports/benchmark.md)

## Results at a three-table limit

The benchmark uses a synthetic DuckDB store with 12 tables and 30 scored questions. Fifteen require joins. A result counts as complete only if it includes every table used in the reference query.

| Retrieval method | Complete | Complete on joins | Mean table recall | MRR |
| :--- | ---: | ---: | ---: | ---: |
| `names` · BM25 on identifiers | 18/30 | 9/15 | 67.2% | 0.717 |
| `bm25` · identifiers and business descriptions | 27/30 | 12/15 | 96.1% | **0.944** |
| `dense` · BGE-small, cosine similarity in Qdrant | 23/30 | 9/15 | 88.3% | 0.839 |
| `hybrid` · reciprocal rank fusion | 27/30 | 12/15 | 96.1% | 0.911 |
| `bridge` · hybrid with a foreign-key check | **28/30** | **13/15** | **97.2%** | 0.911 |

The biggest gain came from explaining the columns in business terms. For instance, the store books gross revenue in `orders.amount`, while recurring revenue comes from `subscriptions.monthly_fee`. Both tables look relevant to a query about revenue.

The bridge corrected two join failures and introduced one. For the return-rate question, `returns` and `order_items` can join directly on `order_id`. Inserting their shared parent `orders` evicted `products`, losing the category column. The other miss was a question about accounts that **never bought anything**. It needed `orders` to establish absence.

These are retrieval results on a small, hand-authored development set. The schema comments were refined on this fixture. The scores measure which tables reach the prompt, so a complete result can still yield incorrect SQL.

## Try it locally

Python 3.11+ is required. The default experiment uses DuckDB and runs offline after installation.

```bash
git clone https://github.com/Shivanshwho/schema-rag-lab.git
cd schema-rag-lab
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
schema-rag ask "What is the average order value per customer segment?" -k 2
schema-rag bench
```

The first command after installation prints the matching terms, available columns and join key.

```text
1. customers [4.2089] · matched customer, segment
   customer_id, name, region, segment, joined_at
2. orders [3.5531] · matched customer, order, value
   order_id, customer_id, amount, created_at, channel
   orders.customer_id = customers.customer_id
```

### Reproduce all five methods

```bash
python -m pip install -e '.[dense]'
schema-rag bench --dense -k 3 --report runs/benchmark.md
schema-rag ask "Which customer segments experienced a failed card charge?" --method bridge
```

The first vector run downloads a [pinned BGE-small ONNX model](https://huggingface.co/Qdrant/bge-small-en-v1.5-onnx-Q/tree/aa8f8b060edb00e03bfdd08813a2949946c8ba55) into `.cache/hub`. Set `SCHEMA_RAG_CACHE` for a shared cache or `HF_HUB_OFFLINE=1` after download. Embeddings run on the CPU. Qdrant runs in memory and the index is rebuilt for each command. Rankings can vary slightly by platform.

### Inspect the RAG prompt or draft SQL

```bash
schema-rag ask "Revenue by customer region" --prompt
schema-rag ask "Revenue by customer region" --ollama qwen2.5-coder:7b
schema-rag ask "Orders by month" --db local/store.duckdb --prompt
```

`--prompt` prints the user question, retrieved table definitions, descriptions and join keys. `--ollama` requires a model already installed in a local Ollama server at `127.0.0.1:11434`. Review the draft before using it. The CLI prints model output without executing it.

Use `--db` with a trusted local DuckDB file. The extractor reads base-table metadata from the `main` schema in read-only mode. It samples zero rows. Schema comments enter the prompt, so keep sensitive content out of them. The benchmark always uses its own fixture.

## How the experiment works

1. [Extract](schema_rag/schema_extractor.py) one document per table. Index table and column names, then add catalog comments for every method except `names`.
2. [Rank](schema_rag/retriever.py) lexical matches with BM25 or [dense vectors](schema_rag/vectors.py) with cosine similarity. Hybrid sums `1 / (60 + rank)` for each list where a table appears. Lexical methods can return fewer than *k* matches.
3. With `bridge`, if the top two hits have no direct foreign key and share exactly one missing neighbor, replace the final hit with that neighbor. This requires at least three slots.
4. [Validate and score](schema_rag/metrics.py) against the [question set](schema_rag/data/golden_dataset.json). DuckDB checks the labels and executes each reference query against expected rows. Retrieval only receives the question and schema. Case 013, “Show me sales”, is reserved for clarification and excluded from the score.

Mean recall gives each question equal weight. MRR averages the reciprocal rank of the first relevant table, assigning zero to misses. The [full report](reports/benchmark.md) includes ranked candidates, missing tables and the reference SQL for every scored question.

## Run a new experiment

```bash
python -m pip install -e '.[dev,dense]'
python -m pytest
python -m pytest -m dense
schema-rag bench --dense -k 2 --report runs/k2.md
schema-rag bench --dense -k 4 --report runs/k4.md
```

The default tests cover the offline methods, metadata handling, prompt construction and a mocked Ollama adapter. The dense test uses the real encoder and Qdrant. Add a question with its required tables, ordered expected rows and reference SELECT to the JSON fixture, then rerun the benchmark. Keep experimental runs in `runs/` and promote reviewed results into `reports/`.

A next experiment is to recognize shared join keys before spending a slot on a parent table. Case 010 is the regression to watch, alongside 024 and 025 where the parent really is needed.
