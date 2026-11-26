"""Retrieval metrics without an LLM judge: Recall@k and MRR.

Section 7 of ``RAG_Chroma_Colab``: each query has one correct source, and the
metrics only ask where it shows up in the ranking.

* Recall@k - the fraction of queries whose correct source is among the first k.
* MRR (mean reciprocal rank) - the mean of ``1 / position`` of the correct source
  (it rewards the correct source appearing first).

These measure our own labeled queries (``sample_queries.py``). They are not the
evaluation's metrics: those run over the benchmark cases in ``eval/``.
"""
from __future__ import annotations

from typing import Callable, Sequence

from eval.contract import Context

Search = Callable[[str, int], Sequence[Context]]
"""(query, k) -> sources, closest first."""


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
