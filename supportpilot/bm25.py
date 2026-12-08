"""Okapi BM25 keyword retrieval, implemented from scratch.

score(D, Q) = sum_{q in Q} IDF(q) * f(q,D) * (k1 + 1) / (f(q,D) + k1 * (1 - b + b * |D| / avgdl))

Keyword search complements vector search: it is strong on exact terms
(names, IDs, error codes) where embeddings are often weak.
"""
from __future__ import annotations

import math
from collections import Counter

from .embeddings import tokenize


class BM25:
    def __init__(self, k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.doc_freqs: list[Counter] = []
        self.doc_lens: list[int] = []
        self.df: Counter = Counter()
        self.avgdl = 0.0

    def fit(self, texts: list[str]) -> "BM25":
        self.doc_freqs, self.doc_lens, self.df = [], [], Counter()
        for text in texts:
            tf = Counter(tokenize(text))
            self.doc_freqs.append(tf)
            self.doc_lens.append(sum(tf.values()))
            self.df.update(tf.keys())
        self.avgdl = (sum(self.doc_lens) / len(self.doc_lens)) if self.doc_lens else 0.0
        return self

    def idf(self, term: str) -> float:
        n, df = len(self.doc_freqs), self.df.get(term, 0)
        return math.log(1 + (n - df + 0.5) / (df + 0.5))

    def scores(self, query: str) -> list[float]:
        q_terms = tokenize(query)
        out = []
        for tf, dl in zip(self.doc_freqs, self.doc_lens):
            s = 0.0
            for term in q_terms:
                f = tf.get(term, 0)
                if f:
                    denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                    s += self.idf(term) * f * (self.k1 + 1) / denom
            out.append(s)
        return out
