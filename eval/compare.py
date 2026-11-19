"""Cross-framework comparison: how much do the backends agree?

This is the meta-evaluation from ADR-0001. When the backends are implemented,
`agreement()` compares their scores per metric (e.g. correlation / mean abs
difference). It currently works with plain lists of floats.
"""
from __future__ import annotations

import math


def mean_abs_diff(a: list[float], b: list[float]) -> float:
    """Mean absolute difference between two score lists (same length)."""
    if not a or len(a) != len(b):
        return float("nan")
    return sum(abs(x - y) for x, y in zip(a, b)) / len(a)


def pearson(a: list[float], b: list[float]) -> float:
    """Pearson correlation between two score lists."""
    n = len(a)
    if n == 0 or n != len(b):
        return float("nan")
    ma = sum(a) / n
    mb = sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    da = math.sqrt(sum((x - ma) ** 2 for x in a))
    db = math.sqrt(sum((y - mb) ** 2 for y in b))
    if da == 0 or db == 0:
        return float("nan")
    return num / (da * db)


def compare_scores(scores: dict[str, dict[str, list[float]]]) -> dict:
    """For each metric, compare every pair of backends.

    `scores` is {metric: {backend: [score per case]}}.
    """
    out = {}
    for metric, by_backend in scores.items():
        backends = list(by_backend)
        pairs = []
        for i in range(len(backends)):
            for j in range(i + 1, len(backends)):
                a, b = backends[i], backends[j]
                pairs.append(
                    {
                        "par": f"{a} vs {b}",
                        "mad": mean_abs_diff(by_backend[a], by_backend[b]),
                        "pearson": pearson(by_backend[a], by_backend[b]),
                    }
                )
        out[metric] = pairs
    return out
