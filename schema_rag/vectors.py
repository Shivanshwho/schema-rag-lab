"""Optional local dense retrieval. Only model files are downloaded."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

from .retriever import Hit
from .schema_extractor import SchemaChunk

MODEL = "BAAI/bge-small-en-v1.5"
REPOSITORY = "Qdrant/bge-small-en-v1.5-onnx-Q"
REVISION = "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
FILES = (
    "config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.txt",
    "model_optimized.onnx",
)


def load_encoder():
    from fastembed import TextEmbedding
    from huggingface_hub import hf_hub_download

    cache = os.getenv("SCHEMA_RAG_CACHE", ".cache/hub")
    for filename in FILES:
        path = hf_hub_download(
            REPOSITORY, filename, revision=REVISION, cache_dir=cache, token=False
        )
    return TextEmbedding(
        model_name=MODEL,
        specific_model_path=str(Path(path).parent),
        local_files_only=True,
        threads=2,
        providers=["CPUExecutionProvider"],
    )


class DenseIndex:
    def __init__(self, chunks: list[SchemaChunk]):
        try:
            from qdrant_client import QdrantClient, models

            self.encoder = load_encoder()
        except ImportError as exc:
            raise RuntimeError(
                "Install the vector dependencies with pip install -e '.[dense]'"
            ) from exc

        texts = [chunk.to_embedding_text() for chunk in chunks]
        vectors = list(self.encoder.passage_embed(texts, batch_size=1))
        self.client = QdrantClient(":memory:")
        self.client.create_collection(
            collection_name="schema",
            vectors_config=models.VectorParams(
                size=len(vectors[0]), distance=models.Distance.COSINE
            ),
        )
        self.client.upsert(
            collection_name="schema",
            points=[
                models.PointStruct(
                    id=i, vector=vector.tolist(), payload={"table": chunk.table_name}
                )
                for i, (chunk, vector) in enumerate(zip(chunks, vectors, strict=True))
            ],
        )
        self.count = len(chunks)
        # Cache inside this index so repeated methods see exactly the same ranking.
        self.rank = lru_cache(maxsize=256)(self._rank)

    def _rank(self, question: str) -> tuple[Hit, ...]:
        query = next(self.encoder.query_embed(question))
        results = self.client.query_points(
            collection_name="schema", query=query.tolist(), limit=self.count, with_payload=True
        )
        hits = [Hit(point.payload["table"], point.score) for point in results.points]
        return tuple(sorted(hits, key=lambda h: (-h.score, h.table)))
