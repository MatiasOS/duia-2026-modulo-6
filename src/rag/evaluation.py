"""Retrieval metrics without an LLM judge (Class 5, slide 15) and the errors of the evidence check.

``evaluate_retrieval`` is section 7 of ``RAG_Chroma_Colab``: each query has one correct source,
and the metrics only ask where it shows up in the ranking.

* Recall@k - the fraction of the relevant sources that are among the first k.
* Precision@k - the fraction of the first k that is relevant.
* MRR (mean reciprocal rank) - the mean of ``1 / position`` of the first relevant source.
* nDCG@k - the ranking quality with graded relevance.
* viable@k - whether the first k hold anything the user could buy: what ``k`` has to protect.

The ranking metrics keep the definitions of ``eval/metrics/deterministic.py`` (a test compares
them), and are copied here so ``src/`` does not depend on the evaluation's internals. They
measure our own labeled queries (``sample_queries.py``, ``tuning_set.py``), not the benchmark
cases in ``eval/``.
"""
from __future__ import annotations

import math
from typing import Callable, Mapping, Optional, Sequence

from eval.contract import Context
from src.rag.evidence import has_evidence

Search = Callable[[str, int], Sequence[Context]]
"""(query, k) -> sources, closest first."""

FALSE_EVIDENCE_COST = 2.0
"""A false "with evidence" weighs twice a false "without": recommending from a guide that does not
cover the event is worse than asking what the event is like (docs/RAG.md)."""


def _unique(ids: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(ids))


def precision_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the top ``k`` that is relevant. ``None`` when ``k`` is not positive."""
    if k <= 0:
        return None
    return len(set(_unique(ranked)[:k]) & relevant) / k


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the relevant sources in the top ``k``. ``None`` without relevant sources."""
    if not relevant:
        return None
    return len(set(_unique(ranked)[:k]) & relevant) / len(relevant)


def reciprocal_rank(ranked: Sequence[str], relevant: set[str]) -> float:
    """``1 / position`` of the first relevant source, 0 when none appears."""
    return next((1.0 / position for position, i in enumerate(_unique(ranked), 1) if i in relevant), 0.0)


def _dcg(grades: Sequence[float]) -> float:
    return sum(grade / math.log2(position + 2) for position, grade in enumerate(grades))


def ndcg_at_k(ranked: Sequence[str], grades: Mapping[str, float], k: int) -> Optional[float]:
    """nDCG@k with graded relevance. ``None`` when no source has a positive grade."""
    ideal = _dcg(sorted(grades.values(), reverse=True)[:k])
    if not ideal:
        return None
    return _dcg([grades.get(i, 0.0) for i in _unique(ranked)[:k]]) / ideal


def viable_at_k(ranked: Sequence[str], viable: set[str], k: int) -> Optional[float]:
    """1 when the top ``k`` holds a viable product, 0 when not. ``None`` when nothing is viable."""
    if not viable:
        return None
    return 1.0 if set(_unique(ranked)[:k]) & viable else 0.0


def evidence_errors(
    scored: Sequence[tuple[Optional[float], bool]], threshold: float, false_cost: float = FALSE_EVIDENCE_COST
) -> dict:
    """The errors of the evidence check over ``(event score, is the event covered)`` pairs."""
    if not scored:
        raise ValueError("there are no events to evaluate")
    decided = [(has_evidence(score, threshold), covered) for score, covered in scored]
    false_evidence = sum(said and not covered for said, covered in decided)
    missed = sum(covered and not said for said, covered in decided)
    return {
        "events": len(decided),
        "false_evidence": false_evidence,
        "missed_evidence": missed,
        "accuracy": 1 - (false_evidence + missed) / len(decided),
        "cost": false_cost * false_evidence + missed,
    }


def evaluate_retrieval(search: Search, queries: Sequence[str], gold_ids: Sequence[str], k: int = 3) -> dict:
    """Recall@k and MRR of ``search`` over ``queries`` whose correct source is ``gold_ids[i]``."""
    if len(queries) != len(gold_ids):
        raise ValueError("queries and gold_ids must have the same length")
    if not queries:
        raise ValueError("there are no queries to evaluate")
    hits, reciprocal_ranks = 0, 0.0
    for query, gold in zip(queries, gold_ids):
        ids = [c.id for c in search(query, k)]
        if gold in ids:
            hits += 1
            reciprocal_ranks += 1.0 / (ids.index(gold) + 1)
    return {"recall@k": hits / len(queries), "mrr": reciprocal_ranks / len(queries)}
