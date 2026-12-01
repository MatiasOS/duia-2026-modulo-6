"""Cross-framework comparison: how much do two judge backends agree?

Optional meta-evaluation (ADR-0001, scoped by ADR-0006). With a handful of
cases a correlation says nothing, so agreement is reported as the mean
absolute difference and Pearson only appears from MIN_CASES_FOR_CORRELATION on.
"""
from __future__ import annotations

import math
from typing import Optional

MIN_CASES_FOR_CORRELATION = 10


def mean_abs_diff(a: list[float], b: list[float]) -> Optional[float]:
    """Mean absolute difference between two score lists. None if they do not pair up."""
    if not a or len(a) != len(b):
        return None
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def pearson(a: list[float], b: list[float]) -> Optional[float]:
    """Pearson correlation. None when undefined: unpaired lists or a constant one."""
    n = len(a)
    if n < 2 or n != len(b):
        return None
    ma, mb = sum(a) / n, sum(b) / n
    da = math.sqrt(sum((x - ma) ** 2 for x in a))
    db = math.sqrt(sum((y - mb) ** 2 for y in b))
    if da == 0 or db == 0:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (da * db)


def compare_scores(scores: dict[str, dict[str, list[Optional[float]]]]) -> dict:
    """For each metric, compare every pair of backends over the cases both scored.

    `scores` is {metric: {backend: [score per case, None for n/a]}}, the lists in the same case
    order. A case is dropped from a pair when either side is None; `n` counts the cases kept,
    `mad` is None when none is, and Pearson appears from MIN_CASES_FOR_CORRELATION.
    """
    out = {}
    for metric, by_backend in scores.items():
        backends = list(by_backend)
        pairs = []
        for i in range(len(backends)):
            for j in range(i + 1, len(backends)):
                kept = [(x, y) for x, y in zip(by_backend[backends[i]], by_backend[backends[j]]) if x is not None and y is not None]
                a, b = [x for x, _ in kept], [y for _, y in kept]
                pairs.append(
                    {
                        "pair": f"{backends[i]} vs {backends[j]}",
                        "n": len(kept),
                        "mad": mean_abs_diff(a, b),
                        "pearson": pearson(a, b) if len(kept) >= MIN_CASES_FOR_CORRELATION else None,
                    }
                )
        out[metric] = pairs
    return out
