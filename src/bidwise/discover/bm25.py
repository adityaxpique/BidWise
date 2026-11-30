"""A small Okapi BM25 index (no vector database). Used for notices and document chunks."""

from __future__ import annotations

import math
import re
from collections import Counter

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "has",
        "have",
        "in",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "were",
        "will",
        "with",
        "which",
        "we",
        "our",
        "you",
        "your",
        "all",
        "any",
        "can",
        "may",
        "must",
        "shall",
        "not",
        "no",
        "per",
        "such",
        "these",
        "those",
        "into",
        "over",
        "under",
        "than",
        "then",
        "there",
        "their",
        "they",
        "them",
        "other",
        "also",
        "been",
        "being",
        "each",
        "more",
        "most",
    ]
)
TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    tokens = TOKEN_RE.findall(text.lower())
    return [_stem(t) for t in tokens if t not in STOPWORDS and len(t) > 1]


def _stem(token: str) -> str:
    """Very light plural folding so 'services'/'service' and 'supplies'/'supply' meet."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75) -> None:
        self.k1, self.b = k1, b
        self.docs = [tokenize(d) for d in docs]
        self.tf = [Counter(d) for d in self.docs]
        self.n = len(docs)
        self.avgdl = (sum(len(d) for d in self.docs) / self.n) if self.n else 0.0
        df: Counter[str] = Counter()
        for d in self.docs:
            df.update(set(d))
        self.idf = {t: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def score(self, query: str, i: int) -> float:
        tf, dl = self.tf[i], len(self.docs[i])
        s = 0.0
        for term in set(tokenize(query)):
            f = tf.get(term, 0)
            if not f:
                continue
            denom = f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
            s += self.idf.get(term, 0.0) * f * (self.k1 + 1) / denom
        return s

    def scores(self, query: str) -> list[float]:
        return [self.score(query, i) for i in range(self.n)]

    def matched_terms(self, query: str, i: int) -> list[str]:
        return sorted(t for t in set(tokenize(query)) if self.tf[i].get(t))

    def top(self, query: str, k: int = 10) -> list[tuple[int, float]]:
        ranked = sorted(enumerate(self.scores(query)), key=lambda t: -t[1])
        return [(i, s) for i, s in ranked[:k] if s > 0]
