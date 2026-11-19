"""Latency metrics: how long each pipeline stage and each turn takes.

Class 5, eje "usabilidad": latencia y trazabilidad. Stage durations are
self-reported by the agent (``Etapa``); the turn's wall clock is measured by
the harness (``Turn.duracion_medida_ms``), so the two can be told apart.
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Optional

# Below this many samples a p95 is just the maximum, so it is not reported.
MIN_MUESTRAS_P95 = 20


def _percentil(ordenados: list[float], q: float) -> float:
    idx = min(len(ordenados) - 1, math.ceil(q * len(ordenados)) - 1)
    return ordenados[max(idx, 0)]


def stats(vals: list[float]) -> Optional[dict]:
    """n / min / p50 / mean / p95 / max of durations (ms). None without samples.

    ``p95`` is None under MIN_MUESTRAS_P95 samples.
    """
    if not vals:
        return None
    s = sorted(vals)
    return {
        "n": len(s),
        "min": s[0],
        "p50": _percentil(s, 0.5),
        "mean": sum(s) / len(s),
        "p95": _percentil(s, 0.95) if len(s) >= MIN_MUESTRAS_P95 else None,
        "max": s[-1],
    }


def etapas_de(trace) -> list[tuple[str, float]]:
    """Flatten (stage_name, duration_ms) across all turns of a trace."""
    return [(e.nombre, e.duracion_ms) for t in trace.turnos for e in t.etapas]


def duracion_total(trace) -> float:
    """Self-reported duration of a trace (sum of turn durations), in ms."""
    return sum(t.duracion_total_ms for t in trace.turnos)


def duracion_medida(trace) -> Optional[float]:
    """Harness-measured duration of a trace, in ms. None if any turn was not measured."""
    medidas = [t.duracion_medida_ms for t in trace.turnos]
    if not medidas or any(m is None for m in medidas):
        return None
    return sum(medidas)


def etapas_agregadas(traces) -> dict[str, dict]:
    """Per-stage duration stats across many traces (one sample per turn that ran the stage)."""
    grupos: dict[str, list[float]] = defaultdict(list)
    for tr in traces:
        for nombre, dur in etapas_de(tr):
            grupos[nombre].append(dur)
    return {nombre: stats(vals) for nombre, vals in grupos.items()}


def turnos_agregados(traces) -> Optional[dict]:
    """Stats of the harness-measured duration of every turn."""
    return stats([t.duracion_medida_ms for tr in traces for t in tr.turnos if t.duracion_medida_ms is not None])


def tiempos_por_caso(traces) -> dict[str, dict]:
    """Per-case: total duration and time spent in each stage, summed over its turns (ms)."""
    out = {}
    for tr in traces:
        etapas: dict[str, float] = defaultdict(float)
        for nombre, dur in etapas_de(tr):
            etapas[nombre] += dur
        out[tr.caso_id] = {
            "total_ms": duracion_total(tr),
            "medido_ms": duracion_medida(tr),
            "etapas": dict(etapas),
        }
    return out
