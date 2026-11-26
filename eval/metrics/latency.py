"""Latency metrics: how long each pipeline stage and each turn takes.

Class 5, "usability" axis: latency and traceability. Stage durations are
self-reported by the agent (``Stage``); the turn's wall clock is measured by
the harness (``Turn.measured_duration_ms``), so the two can be told apart.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Optional

MIN_SAMPLES_P95 = 20
"""Below this many samples a p95 is just the maximum, so it is not reported."""


def _percentile(ordered: list[float], q: float) -> float:
    idx = min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1)
    return ordered[max(idx, 0)]


def stats(vals: list[float]) -> Optional[dict]:
    """n / min / p50 / mean / p95 / max of durations (ms). None without samples.

    ``p95`` is None under MIN_SAMPLES_P95 samples.
    """
    if not vals:
        return None
    s = sorted(vals)
    return {
        "n": len(s),
        "min": s[0],
        "p50": _percentile(s, 0.5),
        "mean": sum(s) / len(s),
        "p95": _percentile(s, 0.95) if len(s) >= MIN_SAMPLES_P95 else None,
        "max": s[-1],
    }


def stages_of(trace) -> list[tuple[str, float]]:
    """Flatten (stage_name, duration_ms) across all turns of a trace."""
    return [(s.name, s.duration_ms) for t in trace.turns for s in t.stages]


def total_duration(trace) -> float:
    """Self-reported duration of a trace (sum of turn durations), in ms."""
    return sum(t.total_duration_ms for t in trace.turns)


def measured_duration(trace) -> Optional[float]:
    """Harness-measured duration of a trace, in ms. None if any turn was not measured."""
    measured = [t.measured_duration_ms for t in trace.turns]
    if not measured or any(m is None for m in measured):
        return None
    return sum(measured)


def aggregate_stages(traces) -> dict[str, dict]:
    """Per-stage duration stats across many traces (one sample per turn that ran the stage)."""
    groups: dict[str, list[float]] = defaultdict(list)
    for trace in traces:
        for name, duration in stages_of(trace):
            groups[name].append(duration)
    return {name: stats(vals) for name, vals in groups.items()}


def aggregate_turns(traces) -> Optional[dict]:
    """Stats of the harness-measured duration of every turn."""
    return stats([t.measured_duration_ms for tr in traces for t in tr.turns if t.measured_duration_ms is not None])


def times_by_case(traces) -> dict[str, dict]:
    """Per-case: total duration and time spent in each stage, summed over its turns (ms)."""
    out = {}
    for trace in traces:
        stages: dict[str, float] = defaultdict(float)
        for name, duration in stages_of(trace):
            stages[name] += duration
        out[trace.case_id] = {
            "total_ms": total_duration(trace),
            "measured_ms": measured_duration(trace),
            "stages": dict(stages),
        }
    return out
