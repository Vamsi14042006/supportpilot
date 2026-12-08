"""Policy knowledge base: Qdrant vector DB + BM25 hybrid search + semantic answer cache.

* Qdrant runs embedded (local folder, no server) by default; set QDRANT_URL to use a
  Qdrant server/cloud cluster - same code.
* Hybrid search = Qdrant dense results + BM25 keyword results fused with Reciprocal
  Rank Fusion. Optional metadata filter by topic, optional cross-encoder re-ranker.
* SemanticCache = if a new policy question is semantically almost identical to one
  answered before, return the stored answer (no LLM call: saves cost and latency).
"""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from qdrant_client import QdrantClient, models

from .bm25 import BM25
from .chunking import chunk_document, iter_files, load_file
from .db import Database
from .embeddings import BaseEmbedder

TOPICS = {"returns_and_refunds": "returns", "shipping_and_delivery": "shipping",
          "cancellations": "cancellation", "payments": "payments", "warranty_and_support": "warranty"}


@dataclass
class Passage:
    text: str
    source: str
    topic: str
    score: float


class PolicyKnowledgeBase:
    def __init__(self, embedder: BaseEmbedder, location: str = ":memory:", url: str = "",
                 collection: str = "policies"):
        self.embedder = embedder
        self.collection = collection
        self._is_server = bool(url)
        if url:
            self.client = QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY"))
        elif location == ":memory:":
            self.client = QdrantClient(":memory:")
        else:
            Path(location).mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=location)
        self._passages: list[dict] = []
        self.bm25 = BM25()
        self._reranker = None
        if os.getenv("RERANKER_MODEL"):  # e.g. cross-encoder/ms-marco-MiniLM-L-6-v2 (CPU friendly)
            from sentence_transformers import CrossEncoder
            self._reranker = CrossEncoder(os.environ["RERANKER_MODEL"])
        self._ensure_collection()
        self._load_keyword_index()

    # ---------------- indexing ----------------
    def _ensure_collection(self) -> None:
        if self.client.collection_exists(self.collection):
            info = self.client.get_collection(self.collection)
            size = info.config.params.vectors.size
            if size == self.embedder.dim:
                return
            self.client.delete_collection(self.collection)  # embedder changed -> rebuild
        self.client.create_collection(self.collection, vectors_config=models.VectorParams(
            size=self.embedder.dim, distance=models.Distance.COSINE))
        if self._is_server:  # payload indexes only matter on a Qdrant server
            self.client.create_payload_index(self.collection, "topic", models.PayloadSchemaType.KEYWORD)

    def _load_keyword_index(self) -> None:
        points, offset = [], None
        while True:
            batch, offset = self.client.scroll(self.collection, limit=256, offset=offset, with_payload=True)
            points.extend(batch)
            if offset is None:
                break
        self._passages = [p.payload | {"point_id": str(p.id)} for p in points]
        self.bm25.fit([p["text"] for p in self._passages])

    def count(self) -> int:
        return self.client.count(self.collection).count

    def index_directory(self, directory: str | Path, chunk_size: int = 700, overlap: int = 100) -> int:
        self.client.delete_collection(self.collection)
        self._ensure_collection()
        points = []
        for f in iter_files([directory]):
            topic = TOPICS.get(f.stem, f.stem)
            for ch in chunk_document(load_file(f), f.name, chunk_size, overlap):
                points.append((ch, topic))
        if points:
            vectors = self.embedder.embed([c.text for c, _ in points])
            self.client.upsert(self.collection, points=[
                models.PointStruct(id=str(uuid.uuid5(uuid.NAMESPACE_URL, c.id)), vector=v.tolist(),
                                   payload={"text": c.text, "source": c.source, "topic": t,
                                            "chunk_index": c.chunk_index})
                for (c, t), v in zip(points, vectors)])
        self._load_keyword_index()
        return len(points)

    # ---------------- retrieval ----------------
    def search(self, query: str, k: int = 4, topic: str | None = None, rrf_k: int = 60) -> list[Passage]:
        if not self._passages:
            return []
        flt = models.Filter(must=[models.FieldCondition(key="topic", match=models.MatchValue(value=topic))]) \
            if topic else None
        dense = self.client.query_points(self.collection, query=self.embedder.embed_one(query).tolist(),
                                         limit=k * 4, query_filter=flt, with_payload=True).points
        fused: dict[str, dict] = {}
        for rank, p in enumerate(dense, 1):
            fused.setdefault(str(p.id), {"payload": p.payload, "score": 0.0})["score"] += 1 / (rrf_k + rank)
        kw = sorted(((s, i) for i, s in enumerate(self.bm25.scores(query)) if s > 0), reverse=True)
        kw = [(s, i) for s, i in kw if not topic or self._passages[i]["topic"] == topic][: k * 4]
        for rank, (_, i) in enumerate(kw, 1):
            pid = self._passages[i]["point_id"]
            fused.setdefault(pid, {"payload": self._passages[i], "score": 0.0})["score"] += 1 / (rrf_k + rank)
        ranked = sorted(fused.values(), key=lambda r: -r["score"])[: k * 3 if self._reranker else k]
        if self._reranker and ranked:
            scores = self._reranker.predict([(query, r["payload"]["text"]) for r in ranked])
            ranked = [r | {"score": float(s)} for r, s in sorted(zip(ranked, scores), key=lambda x: -x[1])][:k]
        return [Passage(r["payload"]["text"], r["payload"]["source"], r["payload"]["topic"], r["score"])
                for r in ranked]


class SemanticCache:
    """Caches only customer-independent answers (policy questions), never order-specific data."""

    def __init__(self, db: Database, embedder: BaseEmbedder, threshold: float = 0.92):
        self.db, self.embedder, self.threshold = db, embedder, threshold

    def lookup(self, question: str) -> tuple[str, float] | None:
        rows = self.db.query("SELECT id, answer, vector FROM answer_cache")
        if not rows:
            return None
        matrix = np.stack([np.frombuffer(r["vector"], dtype=np.float32) for r in rows])
        if matrix.shape[1] != self.embedder.dim:
            return None
        sims = matrix @ self.embedder.embed_one(question)
        best = int(np.argmax(sims))
        if sims[best] >= self.threshold:
            self.db.execute("UPDATE answer_cache SET hits = hits + 1 WHERE id=?", (rows[best]["id"],))
            return rows[best]["answer"], float(sims[best])
        return None

    def store(self, question: str, answer: str) -> None:
        vec = self.embedder.embed_one(question).astype(np.float32).tobytes()
        self.db.execute("INSERT INTO answer_cache (question, answer, vector) VALUES (?,?,?)",
                        (question, answer, vec))
