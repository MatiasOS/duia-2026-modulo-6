"""Latency / performance metrics: how long each pipeline stage takes.

Class 5, eje "usabilidad": latencia y trazabilidad. Each Turn carries a list
of timed stages (Etapa); these functions aggregate them so you can see where
time goes (retrieval vs stock vs generation) and compare cases.
"""
from __future__ import annotations

import math
from collections import defaultdict


def _p95(vals: list[float]) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, math.ceil(0.95 * len(s)) - 1)
    return s[idx]


def stats(vals: list[float]) -> dict:
    """min / mean / p95 / max of a list of durations (ms)."""
    if not vals:
        return {"n": 0, "min": 0.0, "mean": 0.0, "p95": 0.0, "max": 0.0}
    return {
        "n": len(vals),
        "min": min(vals),
        "mean": sum(vals) / len(vals),
        "p95": _p95(vals),
        "max": max(vals),
    }


def etapas_de(trace) -> list[tuple[str, float]]:
    """Flatten (stage_name, duration_ms) across all turns of a trace."""
    out = []
    for t in trace.turnos:
        for e in t.etapas:
            out.append((e.nombre, e.duracion_ms))
    return out


def duracion_total(trace) -> float:
    """Total duration of a trace (sum of turn durations), in ms."""
    return sum(t.duracion_total_ms for t in trace.turnos)


def etapas_agregadas(traces) -> dict[str, dict]:
    """Aggregate per-stage duration stats across many traces."""
    grupos: dict[str, list[float]] = defaultdict(list)
    for tr in traces:
        for nombre, dur in etapas_de(tr):
            grupos[nombre].append(dur)
    return {nombre: stats(vals) for nombre, vals in grupos.items()}


def tiempos_por_caso(traces) -> dict[str, dict]:
    """Per-case: total duration and per-stage duration (ms)."""
    out = {}
    for tr in traces:
        out[tr.caso_id] = {
            "total_ms": duracion_total(tr),
            "etapas": {nombre: dur for nombre, dur in etapas_de(tr)},
        }
    return out
