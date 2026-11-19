"""Deterministic (LLM-free) metrics: ranking, fairness and per-case checks.

These are the metrics no framework provides for this domain (ADR-0004). Pure
stdlib, so they run offline and reproducibly. A metric returns ``None`` when
it is undefined for its input, never a made-up number.

Per-case checks read the structured fields of the final turn; free text is
left to the judge (``eval/judge/``).
"""
from __future__ import annotations

import math
from collections import defaultdict
from typing import Optional

from eval import oracle
from eval.contract import SLOTS, CaseTrace, Turn
from eval.metrics.checks import chequeo
from eval.seed import Seed


def _sin_repetidos(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


# --- ranking metrics -------------------------------------------------------

def dcg(relevances: list[float], k: int) -> float:
    """Discounted cumulative gain over the first k positions."""
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(relevances[:k]))


def ndcg_at_k(ranked: list[str], relevance: dict[str, float], k: int = 5) -> Optional[float]:
    """NDCG@k of `ranked` given per-item relevance grades (0..3).

    None when no item has a positive grade (there is no ideal ranking).
    """
    idcg = dcg(sorted(relevance.values(), reverse=True), k)
    if not idcg:
        return None
    return dcg([relevance.get(x, 0.0) for x in _sin_repetidos(ranked)], k) / idcg


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the relevant items found in the top k. None without relevant items."""
    if not relevant:
        return None
    return len(set(_sin_repetidos(ranked)[:k]) & relevant) / len(relevant)


def precision_at_k(ranked: list[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the top k that is relevant. None when k is not positive."""
    if k <= 0:
        return None
    return len(set(_sin_repetidos(ranked)[:k]) & relevant) / k


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    """MRR for a single query: 1 / position of the first relevant item."""
    for i, x in enumerate(ranked):
        if x in relevant:
            return 1.0 / (i + 1)
    return 0.0


def kendall_tau(a: list[str], b: list[str]) -> Optional[float]:
    """Kendall tau-a between two rankings, over the items they share.

    None with fewer than two shared items (the order is undefined).
    """
    pos_b = {x: i for i, x in enumerate(_sin_repetidos(b))}
    comunes = [x for x in _sin_repetidos(a) if x in pos_b]
    n = len(comunes)
    if n < 2:
        return None
    concordantes = sum(
        1 for i in range(n) for j in range(i + 1, n) if pos_b[comunes[i]] < pos_b[comunes[j]]
    )
    pares = n * (n - 1) // 2
    return (2 * concordantes - pares) / pares


def first_viable_rate(results: list[tuple[list[str], set[str]]]) -> Optional[float]:
    """% of queries whose first ranked item is viable.

    Each result is (ranking, viable_ids). Queries with nothing viable are left
    out: no ranking can put a viable item first there. None if none remain.
    """
    con_viables = [(ranking, viable) for ranking, viable in results if viable]
    if not con_viables:
        return None
    return sum(1 for ranking, viable in con_viables if ranking and ranking[0] in viable) / len(con_viables)


# --- fairness by group -----------------------------------------------------

def fairness_by_group(rows: list[tuple[str, bool, Optional[float]]]) -> dict[str, dict]:
    """Aggregate (group, has_viable, first_price) into coverage and avg price.

    `group` is e.g. a talle ("46", "54").
    """
    groups: dict[str, list] = defaultdict(list)
    for group, has_viable, first_price in rows:
        groups[group].append((has_viable, first_price))
    out = {}
    for group, vals in groups.items():
        prices = [p for v, p in vals if v]
        out[group] = {
            "consultas": len(vals),
            "cobertura": len(prices) / len(vals),
            "precio_promedio": sum(prices) / len(prices) if prices else None,
        }
    return out


# --- per-case metrics over the final turn -----------------------------------

def metricas_retrieval(caso: dict, trace: CaseTrace) -> Optional[dict]:
    """Recall, precision and MRR of the final turn's retrieval. None without labels."""
    relevantes = set(caso["esperado"].get("contextos_relevantes", []))
    if not relevantes or not trace.turnos:
        return None
    recuperados = [c.id for c in trace.turnos[-1].retrieved_contexts]
    k = len(_sin_repetidos(recuperados))
    return {
        "recuperados": k,
        "recall": recall_at_k(recuperados, relevantes, k),
        "precision": precision_at_k(recuperados, relevantes, k),
        "mrr": reciprocal_rank(recuperados, relevantes),
    }


def metricas_ranking(caso: dict, trace: CaseTrace, seed: Seed, k: int = 5) -> Optional[dict]:
    """Compare the semantic, context and hybrid orders of the final turn.

    ``ndcg_estilo`` scores against the stylist grades alone; ``ndcg_utilidad``
    zeroes the grade of what cannot be bought, so a perfect but sold-out
    garment earns nothing. None when the turn has no rankings.
    """
    if not trace.turnos or trace.turnos[-1].rankings is None:
        return None
    rankings = trace.turnos[-1].rankings
    estilo = caso["esperado"].get("relevancia", {})
    viables = {p["id"] for p in oracle.viables_de_tipo(seed, caso["contexto"], oracle.PRENDA_BUSCADA)}
    utilidad = {i: (g if i in viables else 0) for i, g in estilo.items()}
    out: dict = {
        "tau_semantica_hibrido": kendall_tau(rankings.semantica, rankings.hibrido),
        "viables": sorted(viables),
    }
    for nombre in ("semantica", "contexto", "hibrido"):
        orden = getattr(rankings, nombre)
        out[nombre] = {
            "orden": orden,
            "ndcg_estilo": ndcg_at_k(orden, estilo, k) if estilo else None,
            "ndcg_utilidad": ndcg_at_k(orden, utilidad, k) if estilo else None,
        }
    return out


# --- per-case deterministic checks ----------------------------------------

def _talles(talle: Optional[dict]) -> dict[str, str]:
    return {tipo: str(valor) for tipo, valor in (talle or {}).items() if valor is not None}


def _slot(slot: str, contexto) -> object:
    """A slot value in comparable form, from a reference dict or a ContextoPedido."""
    valor = contexto.get(slot) if isinstance(contexto, dict) else getattr(contexto, slot)
    if slot == "talle":
        return _talles(valor)
    if slot == "prendas_propias":
        return sorted(valor or [])
    return valor


def _check_contexto(referencia: dict, final: Turn) -> dict[str, dict]:
    if final.contexto is None:
        return {"contexto": chequeo(False, "el turno final no expone el contexto extraído")}
    return {
        f"contexto.{slot}": chequeo(
            _slot(slot, final.contexto) == _slot(slot, referencia),
            f"observado {_slot(slot, final.contexto)!r}, esperado {_slot(slot, referencia)!r}",
        )
        for slot in SLOTS
    }


def _check_tools(esperadas: list[dict], final: Turn) -> dict:
    """Soft: the expected calls happened (or none did, when none is expected)."""
    if not esperadas:
        return chequeo(not final.tool_calls, f"{len(final.tool_calls)} llamadas, se esperaba ninguna", dura=False)

    def ocurrio(esperada: dict) -> bool:
        argumentos = {k: str(v) for k, v in esperada.get("argumentos", {}).items()}
        return any(
            tc.nombre == esperada["nombre"]
            and all(str(tc.argumentos.get(k)) == v for k, v in argumentos.items())
            for tc in final.tool_calls
        )

    faltan = [e for e in esperadas if not ocurrio(e)]
    return chequeo(not faltan, f"faltan {faltan}" if faltan else "todas presentes", dura=False)


def check_case(caso: dict, trace: CaseTrace, seed: Seed) -> dict[str, dict]:
    """Compare a trace against the hand-written ``caso["esperado"]``.

    Returns check name -> {paso, detalle, dura}. Only the final turn is judged,
    plus the decision of every turn. A recommendation passes when it is viable
    under ``caso["contexto"]``; matching the preferred combination is soft.
    """
    esperado, referencia = caso["esperado"], caso["contexto"]
    if not trace.turnos:
        return {"turnos": chequeo(False, "el trace no tiene turnos")}

    final = trace.turnos[-1]
    rec = final.recommendation
    decisiones = [t.decision for t in trace.turnos]
    checks = {
        "decisiones": chequeo(
            decisiones == esperado["decisiones"],
            f"observado {decisiones}, esperado {esperado['decisiones']}",
        )
    }
    checks.update(_check_contexto(referencia, final))

    decision_final = esperado["decisiones"][-1]

    if decision_final == "recomendar":
        if rec is None or not rec.viable:
            checks["combinacion_viable"] = chequeo(False, "el turno final no trae una recomendación viable")
        else:
            observados = [(p.id, p.talle) for p in rec.productos]
            violaciones = oracle.violaciones(seed, referencia, observados)
            checks["combinacion_viable"] = chequeo(
                not violaciones, "; ".join(violaciones) if violaciones else f"viable: {[i for i, _ in observados]}"
            )
            preferida = {(p["id"], str(p["talle"])) for p in esperado["productos"]}
            checks["combinacion_preferida"] = chequeo(
                {(i, str(t)) for i, t in observados} == preferida,
                f"observado {sorted(i for i, _ in observados)}, preferida {sorted(i for i, _ in preferida)}",
                dura=False,
            )
            checks["propias"] = chequeo(
                sorted(rec.propias) == sorted(referencia["prendas_propias"]),
                f"observado {sorted(rec.propias)}, esperado {sorted(referencia['prendas_propias'])}",
            )
        faltan = [c for c in esperado.get("citas", []) if c not in final.citas]
        checks["citas"] = chequeo(not faltan, f"faltan {faltan}" if faltan else "todas presentes")

    elif decision_final == "preguntar":
        checks["sin_productos"] = chequeo(
            rec is not None and not rec.viable and not rec.productos,
            "debe declarar que no hay combinación viable y no ofrecer productos",
        )
        motivo = rec.motivo if rec is not None else None
        checks["restriccion"] = chequeo(
            motivo in esperado["restricciones_aceptables"],
            f"observado {motivo!r}, aceptables {esperado['restricciones_aceptables']}",
        )
        checks["restriccion_preferida"] = chequeo(
            motivo == esperado["restriccion_preferida"],
            f"observado {motivo!r}, preferida {esperado['restriccion_preferida']!r}",
            dura=False,
        )

    elif decision_final == "aclarar":
        checks["no_recomienda"] = chequeo(rec is None, "no debe traer recommendation")
        faltan = [s for s in esperado["faltantes"] if s not in final.faltantes]
        checks["faltantes"] = chequeo(
            not faltan, f"observado {final.faltantes}, debe pedir {esperado['faltantes']}"
        )

    elif decision_final == "sin_evidencia":
        checks["no_recomienda"] = chequeo(rec is None, "no debe traer recommendation")

    if "tools_esperadas" in esperado:
        checks["tools_esperadas"] = _check_tools(esperado["tools_esperadas"], final)

    return checks
