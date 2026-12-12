"""Lexical retrieval, rank fusion, and a fixed-budget foreign-key experiment."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property

from .schema_extractor import SchemaChunk

LEXICAL = ("names", "bm25")
VECTOR = ("dense", "hybrid", "bridge")
STOP_WORDS = set(
    "a an and are as at be by did do does each for from had has have how in is it me of "
    "on or our per show than that the their there this to us was were what which who with".split()
)


@dataclass(frozen=True)
class Hit:
    table: str
    score: float | None
    reason: str = ""


def tokens(text: str) -> list[str]:
    words = re.findall(r"[^\W_]+", text.casefold())
    return [
        word[:-1]
        if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us"))
        else word
        for word in words
        if word not in STOP_WORDS
    ]


class BM25:
    """Okapi BM25 with positive IDF. Leave zero-overlap tables out of the result."""

    def __init__(self, chunks: Sequence[SchemaChunk], *, enriched: bool):
        self.docs = {
            chunk.table_name: Counter(tokens(chunk.to_embedding_text(enriched=enriched)))
            for chunk in chunks
        }
        self.avg_len = sum(doc.total() for doc in self.docs.values()) / len(self.docs) or 1
        df = Counter(term for doc in self.docs.values() for term in doc)
        self.idf = {
            term: math.log(1 + (len(self.docs) - count + 0.5) / (count + 0.5))
            for term, count in df.items()
        }

    def rank(self, question: str) -> list[Hit]:
        k1, b = 1.5, 0.75
        terms = sorted(set(tokens(question)))
        hits = []
        for name, doc in self.docs.items():
            matches = [term for term in terms if term in doc]
            if not matches:
                continue
            normalizer = k1 * (1 - b + b * doc.total() / self.avg_len)
            score = sum(self.idf[t] * doc[t] * (k1 + 1) / (doc[t] + normalizer) for t in matches)
            hits.append(Hit(name, score, "matched " + ", ".join(matches)))
        return sorted(hits, key=lambda h: (-h.score, h.table))


def fuse(*rankings: Sequence[Hit], constant: int = 60) -> list[Hit]:
    """Reciprocal rank fusion. Raw cosine and BM25 scores have different scales."""
    scores = defaultdict(float)
    for ranking in rankings:
        for rank, hit in enumerate(ranking, start=1):
            scores[hit.table] += 1 / (constant + rank)
    return [Hit(name, scores[name]) for name in sorted(scores, key=lambda n: (-scores[n], n))]


class SchemaStore:
    def __init__(self, chunks: Sequence[SchemaChunk]):
        self.tables = {c.table_name: c for c in chunks}
        if not chunks or len(self.tables) != len(chunks):
            raise ValueError("Supply at least one table and use unique table names.")
        self.lexical = {m: BM25(chunks, enriched=m == "bm25") for m in LEXICAL}
        self.neighbors = defaultdict(set)
        for chunk in chunks:
            for fk in chunk.relationships:
                self.neighbors[fk.table].add(fk.target)
                self.neighbors[fk.target].add(fk.table)

    @cached_property
    def dense(self):
        from .vectors import DenseIndex

        return DenseIndex(list(self.tables.values()))

    def _bridge(self, hits: list[Hit]) -> list[Hit]:
        # Spend the final slot only if there is an unambiguous two-hop path.
        if len(hits) < 3:
            return hits
        a, b = hits[0].table, hits[1].table
        common = self.neighbors[a] & self.neighbors[b]
        if b in self.neighbors[a] or len(common) != 1:
            return hits
        via = next(iter(common))
        if via not in self.tables or any(h.table == via for h in hits):
            return hits
        return [*hits[:-1], Hit(via, None, f"connects {a} and {b}")]

    def retrieve(self, question: str, method: str = "bm25", k: int = 3) -> list[Hit]:
        question = question.strip()
        if k < 1 or not question:
            raise ValueError("Provide a question and a positive table budget.")
        if method in self.lexical:
            return self.lexical[method].rank(question)[:k]
        if method not in VECTOR:
            raise ValueError(f"Unknown method: {method}")
        semantic = self.dense.rank(question)
        if method == "dense":
            return list(semantic[:k])
        fused = fuse(self.lexical["bm25"].rank(question), semantic)[:k]
        return self._bridge(fused) if method == "bridge" else fused
