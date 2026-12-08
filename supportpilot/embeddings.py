"""Embedding backends.

- HashingEmbedder: offline, zero-dependency fallback (feature hashing of word
  unigrams + bigrams, sublinear TF, L2-normalised). Not semantic, but good
  enough for demos and fully deterministic for tests.
- SentenceTransformerEmbedder: real local semantic embeddings (pip install
  sentence-transformers).
- APIEmbedder: the provider's /embeddings endpoint (OpenAI, Ollama, Gemini...).
"""
from __future__ import annotations

import hashlib
import re

import numpy as np

from .config import Settings, settings as default_settings

_TOKEN = re.compile(r"[a-z0-9]+")
_STOP = set(
    "a an the and or of to in on for is are was were be been it this that with as by at from "
    "what which how why who when do does did can could should would will i you we they he she "
    "its their our your my me us them not no".split()
)


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class BaseEmbedder:
    dim: int
    name: str

    def embed(self, texts: list[str]) -> np.ndarray:
        raise NotImplementedError

    def embed_one(self, text: str) -> np.ndarray:
        return self.embed([text])[0]


class HashingEmbedder(BaseEmbedder):
    def __init__(self, dim: int = 1024):
        self.dim = dim
        self.name = f"hashing-{dim}"

    def _bucket(self, feature: str) -> tuple[int, float]:
        h = int(hashlib.md5(feature.encode()).hexdigest(), 16)
        return h % self.dim, 1.0 if (h >> 64) & 1 else -1.0  # signed hashing

    def embed(self, texts: list[str]) -> np.ndarray:
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for row, text in enumerate(texts):
            toks = tokenize(text)
            feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
            counts: dict[str, int] = {}
            for f in feats:
                counts[f] = counts.get(f, 0) + 1
            for f, c in counts.items():
                idx, sign = self._bucket(f)
                out[row, idx] += sign * (1 + np.log(c))
        norms = np.linalg.norm(out, axis=1, keepdims=True)
        return out / np.where(norms == 0, 1, norms)


class SentenceTransformerEmbedder(BaseEmbedder):
    def __init__(self, model_name: str):
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name)
        self.dim = self.model.get_sentence_embedding_dimension()
        self.name = model_name

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.asarray(self.model.encode(texts, normalize_embeddings=True), dtype=np.float32)


class APIEmbedder(BaseEmbedder):
    def __init__(self, cfg: Settings, batch_size: int = 64):
        from openai import OpenAI

        base_url, _ = cfg.resolved_llm()
        self.client = OpenAI(base_url=base_url, api_key=cfg.llm_api_key or "not-needed")
        self.name = cfg.resolved_embedding_model()
        if not self.name:
            raise ValueError(
                f"Provider '{cfg.llm_provider}' has no default embedding model. "
                "Set EMBEDDING_MODEL or use EMBEDDING_PROVIDER=local/st."
            )
        self.batch_size = batch_size
        self.dim = len(self.embed_one("dimension probe"))

    def embed(self, texts: list[str]) -> np.ndarray:
        vecs: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            resp = self.client.embeddings.create(model=self.name, input=texts[i : i + self.batch_size])
            vecs.extend(d.embedding for d in resp.data)
        arr = np.asarray(vecs, dtype=np.float32)
        return arr / np.linalg.norm(arr, axis=1, keepdims=True)


def get_embedder(cfg: Settings | None = None) -> BaseEmbedder:
    cfg = cfg or default_settings
    if cfg.embedding_provider == "st":
        return SentenceTransformerEmbedder(cfg.resolved_embedding_model())
    if cfg.embedding_provider == "api":
        return APIEmbedder(cfg)
    return HashingEmbedder()
