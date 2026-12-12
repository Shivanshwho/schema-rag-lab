"""
retriever.py

Embeds SchemaChunks into Qdrant and retrieves the most relevant tables/columns
for a given natural language question.

Design decisions:
  - We embed the full `embedding_text` (table + all columns + samples).
    This gives the vector enough signal to match "what were sales last month"
    to a table called `transactions` with a column `amount` and samples like [142.5, 89.0].

  - We use Cohere embed-v4 on the free tier (1K req/mo personal use).
    Fallback: if no Cohere key, we use a local sentence-transformers model.

  - Retrieval returns top-k SchemaChunks with their full payloads.
    The Planner agent uses these to build the query plan.

  - We store one vector per TABLE (not per column). This keeps the index
    small and avoids splitting context the planner needs together.
"""

from __future__ import annotations

import os
import uuid
from typing import Any

from dotenv import load_dotenv
from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    PointStruct,
    VectorParams,
)

from app.ingestion.schema_extractor import SchemaChunk

load_dotenv()

COLLECTION_NAME = "bi_schema"
VECTOR_DIM = 1024       # Cohere embed-v4 dimension
TOP_K_DEFAULT = 4       # how many tables to retrieve per query


# ── Embedding helper ──────────────────────────────────────────────────────────

def _embed(texts: list[str]) -> list[list[float]]:
    """
    Embed a list of texts. Uses Cohere if key is set, otherwise falls back
    to a local sentence-transformers model (slower but free with no limits).
    """
    cohere_key = os.getenv("COHERE_API_KEY")

    if cohere_key:
        import cohere
        co = cohere.ClientV2(cohere_key)
        response = co.embed(
            texts=texts,
            model="embed-v4.0",
            input_type="search_document",
            embedding_types=["float"],
        )
        return response.embeddings.float

    else:
        # Local fallback — good for dev, no API key needed
        # pip install sentence-transformers
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("BAAI/bge-small-en-v1.5")
        vecs = model.encode(texts, normalize_embeddings=True)
        return vecs.tolist()


def _embed_query(text: str) -> list[float]:
    """Single query embedding — input_type differs from document embedding."""
    cohere_key = os.getenv("COHERE_API_KEY")

    if cohere_key:
        import cohere
        co = cohere.ClientV2(cohere_key)
        response = co.embed(
            texts=[text],
            model="embed-v4.0",
            input_type="search_query",
            embedding_types=["float"],
        )
        return response.embeddings.float[0]
    else:
        from sentence_transformers import SentenceTransformer
        model = SentenceTransformer("BAAI/bge-small-en-v1.5")
        vec = model.encode([text], normalize_embeddings=True)
        return vec[0].tolist()


# ── Qdrant client ─────────────────────────────────────────────────────────────

def _get_qdrant() -> QdrantClient:
    """
    Returns a Qdrant client.
    - QDRANT_URL + QDRANT_API_KEY → Qdrant cloud free tier
    - Neither set → local in-memory (good for testing)
    """
    url = os.getenv("QDRANT_URL")
    api_key = os.getenv("QDRANT_API_KEY")

    if url:
        return QdrantClient(url=url, api_key=api_key)
    else:
        # In-memory — resets on restart, useful during dev
        return QdrantClient(":memory:")


# ── SchemaStore ───────────────────────────────────────────────────────────────

class SchemaStore:
    """
    Manages the Qdrant collection for schema embeddings.

    Usage:
        store = SchemaStore()
        store.upsert(chunks)               # after file upload / DB connect
        results = store.retrieve("what were total sales by region last quarter?")
    """

    def __init__(self):
        self.client = _get_qdrant()
        self._ensure_collection()

    def _ensure_collection(self):
        """Create collection if it doesn't exist yet."""
        existing = [c.name for c in self.client.get_collections().collections]
        if COLLECTION_NAME not in existing:
            self.client.create_collection(
                collection_name=COLLECTION_NAME,
                vectors_config=VectorParams(
                    size=VECTOR_DIM,
                    distance=Distance.COSINE,
                ),
            )

    def upsert(self, chunks: list[SchemaChunk]) -> int:
        """
        Embed and store schema chunks. Idempotent — upserting the same
        table twice updates the existing vector (keyed on table_name).
        Returns number of chunks stored.
        """
        if not chunks:
            return 0

        texts = [c.to_embedding_text() for c in chunks]
        vectors = _embed(texts)

        points = [
            PointStruct(
                # Deterministic ID so re-uploading the same file updates, not duplicates
                id=str(uuid.uuid5(uuid.NAMESPACE_DNS, f"{c.source_name}:{c.table_name}")),
                vector=vec,
                payload=c.to_payload(),
            )
            for c, vec in zip(chunks, vectors)
        ]

        self.client.upsert(collection_name=COLLECTION_NAME, points=points)
        return len(points)

    def retrieve(
        self,
        question: str,
        top_k: int = TOP_K_DEFAULT,
        score_threshold: float = 0.35,
    ) -> list[dict[str, Any]]:
        """
        Retrieve the most relevant schema chunks for a natural language question.

        Returns a list of payload dicts, sorted by relevance score (highest first).
        Each dict has: source_name, table_name, columns, relationships, score.

        score_threshold: chunks below this cosine similarity are dropped.
        0.35 is conservative — tune upward if you're getting noisy retrieval.
        """
        query_vec = _embed_query(question)

        results = self.client.search(
            collection_name=COLLECTION_NAME,
            query_vector=query_vec,
            limit=top_k,
            score_threshold=score_threshold,
            with_payload=True,
        )

        return [
            {**hit.payload, "relevance_score": round(hit.score, 4)}
            for hit in results
        ]

    def clear(self):
        """Wipe all schema embeddings — useful when user uploads a new dataset."""
        self.client.delete_collection(COLLECTION_NAME)
        self._ensure_collection()

    def count(self) -> int:
        """Number of schema chunks stored."""
        return self.client.count(collection_name=COLLECTION_NAME).count
