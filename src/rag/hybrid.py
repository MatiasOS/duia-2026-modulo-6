"""Hybrid search: BM25 over words and the vector search, fused by rank (Class 2, slide 52).

Used to measure it (experiment E5); the application searches with vectors only. BM25 is
written here, a few lines, so the experiment adds no dependency.

A hit keeps its cosine similarity as ``score``: the contract defines ``Context.score`` as the
similarity with the query (invariant 8). Fusion can therefore decide *which* sources enter,
not how the turn orders them.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from typing import Mapping, Optional, Sequence

from src.infra.corpus_index import SearchHit
from src.rag.variants import VectorIndex

RANK_CONSTANT = 60
"""The constant of reciprocal rank fusion: how much the first places stand out."""


def tokens(text: str) -> list[str]:
    """Lowercase words without accents, number or gender ("negras" and "negro" match)."""
    plain = "".join(c for c in unicodedata.normalize("NFD", text.lower()) if unicodedata.category(c) != "Mn")
    words = []
    for word in re.findall(r"\w+", plain):
        if len(word) > 4 and word.endswith("es"):
            word = word[:-2]
        elif len(word) > 3 and word.endswith("s"):
            word = word[:-1]
        if len(word) > 3 and word.endswith(("a", "o")):
            word = word[:-1]
        words.append(word)
    return words


class BM25:
    def __init__(self, documents: Mapping[str, str], saturation: float = 1.5, length_weight: float = 0.75) -> None:
        self.saturation, self.length_weight = saturation, length_weight
        self.counts = {key: Counter(tokens(text)) for key, text in documents.items()}
        self.lengths = {key: sum(c.values()) for key, c in self.counts.items()}
        self.average = sum(self.lengths.values()) / max(len(self.lengths), 1)
        found = Counter(word for c in self.counts.values() for word in c)
        self.rarity = {w: math.log(1 + (len(self.counts) - n + 0.5) / (n + 0.5)) for w, n in found.items()}

    def scores(self, query: str) -> dict[str, float]:
        """Document -> score, only for the documents that share a word with the query."""
        words = set(tokens(query))
        result = {}
        for key, counts in self.counts.items():
            penalty = self.saturation * (1 - self.length_weight + self.length_weight * self.lengths[key] / self.average)
            score = sum(
                self.rarity[w] * counts[w] * (self.saturation + 1) / (counts[w] + penalty) for w in words if w in counts
            )
            if score > 0:
                result[key] = score
        return result


def fuse(rankings: Sequence[tuple[Sequence[str], float]], constant: int = RANK_CONSTANT) -> list[str]:
    """Weighted reciprocal rank fusion of ``(ids closest first, weight)`` rankings.

    The order of the first ranking breaks ties.
    """
    fused: dict[str, float] = {}
    for ids, weight in rankings:
        for position, key in enumerate(ids, 1):
            fused[key] = fused.get(key, 0.0) + weight / (constant + position)
    return sorted(fused, key=lambda key: -fused[key])


class HybridIndex:
    """``VectorIndex`` with a lexical ranking fused in, with weight ``lexical_weight`` (0 to 1)."""

    def __init__(self, vectors: VectorIndex, texts: Mapping[str, str], lexical_weight: float) -> None:
        self.vectors = vectors
        self.lexical = BM25(texts)
        self.lexical_weight = lexical_weight

    def count(self) -> int:
        return self.vectors.count()

    def search(self, query: str, k: int = 5, kind: Optional[str] = None,
               product_type: Optional[str] = None) -> list[SearchHit]:
        """The ``k`` first sources of the fused ranking, each with its cosine similarity."""
        closest = self.vectors.search(query, self.count(), kind=kind, product_type=product_type)
        by_id = {hit.id: hit for hit in closest}
        scores = self.lexical.scores(query)
        worded = sorted((key for key in by_id if key in scores), key=lambda key: -scores[key])
        order = fuse([(list(by_id), 1 - self.lexical_weight), (worded, self.lexical_weight)])
        return [by_id[key] for key in order[:k]]
