"""Reference implementation of the deterministic (LLM-free) metrics.

These are the metrics that no framework provides for this domain (see
ADR-0004). Pure stdlib, so they run offline and reproducibly.

The user owns this file: review, extend and tune it. It is intentionally the
starting point, not the final word.
"""
from __future__ import annotations

import math
from collections import defaultdict


# --- ranking metrics -------------------------------------------------------

def dcg(relevances: list[float], k: int) -> float:
    """Discounted cumulative gain over the first k positions."""
    return sum(rel / math.log2(i + 2) for i, rel in enumerate(relevances[:k]))


def ndcg_at_k(ranked: list[str], relevance: dict[str, float], k: int = 5) -> float:
    """NDCG@k of `ranked` given per-item relevance grades.

    `relevance` maps item id -> grade (e.g. stylist label 0..3).
    """
    ranked_rel = [relevance.get(x, 0.0) for x in ranked]
    ideal_rel = sorted(relevance.values(), reverse=True)
    idcg = dcg(ideal_rel, k)
    return dcg(ranked_rel, k) / idcg if idcg else 0.0


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    if not relevant:
        return 0.0
    hits = [x for x in ranked[:k] if x in relevant]
    return len(hits) / len(relevant)


def precision_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    if k <= 0:
        return 0.0
    hits = [x for x in ranked[:k] if x in relevant]
    return len(hits) / k


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    """MRR for a single query: 1 / position of the first relevant item."""
    for i, x in enumerate(ranked):
        if x in relevant:
            return 1.0 / (i + 1)
    return 0.0


def kendall_tau(a: list[str], b: list[str]) -> float:
    """Order similarity between two rankings of the same items (tau-a)."""
    pos = {x: i for i, x in enumerate(b)}
    n = len(a)
    concordant = discordant = 0
    for i in range(n):
        for j in range(i + 1, n):
            if pos.get(a[i], -1) < pos.get(a[j], -1):
                concordant += 1
            else:
                discordant += 1
    total = concordant + discordant
    return (concordant - discordant) / total if total else 0.0


def first_viable_rate(results: list[tuple[list[str], list[str]]]) -> float:
    """% of queries where the first ranked item is viable.

    Each result is (ranking, viable_ids) for one query.
    """
    if not results:
        return 0.0
    hits = [1 for ranking, viable in results if ranking and ranking[0] in viable]
    return sum(hits) / len(results)


# --- fairness by group -----------------------------------------------------

def fairness_by_group(rows: list[tuple[str, bool, float]]) -> dict[str, dict]:
    """Aggregate (group, has_viable, first_price) into coverage and avg price.

    `group` is e.g. a talle bucket ("46-52", "54", "56+").
    """
    groups: dict[str, list] = defaultdict(list)
    for group, has_viable, first_price in rows:
        groups[group].append((has_viable, first_price))
    out = {}
    for group, vals in groups.items():
        n = len(vals)
        coverage = sum(1 for v, _ in vals if v) / n if n else 0.0
        prices = [p for v, p in vals if v]
        avg_price = sum(prices) / len(prices) if prices else None
        out[group] = {"consultas": n, "cobertura": coverage, "precio_promedio": avg_price}
    return out


# --- per-case deterministic checks ----------------------------------------

def check_case(caso: dict, trace) -> dict:
    """Compare the agent's trace against the hand-written `caso.esperado`.

    Returns a dict of check name -> {paso: bool, detalle: str}.
    """
    esperado = caso.get("esperado", {})
    checks: dict[str, dict] = {}

    last_rec = None
    for t in reversed(trace.turnos):
        if t.recommendation is not None:
            last_rec = t.recommendation
            break
    last_turn = trace.turnos[-1] if trace.turnos else None

    tipo = esperado.get("tipo")

    if tipo == "recomendacion":
        # products: ids, talles, stock, prices, total
        exp_prods = esperado.get("productos", [])
        if last_rec is None:
            checks["productos"] = {"paso": False, "detalle": "no hubo recomendación"}
            checks["total"] = {"paso": False, "detalle": "no hubo recomendación"}
        else:
            obs = {(p.id, str(p.talle)): p for p in last_rec.productos}
            exp = {(p["id"], str(p["talle"])): p for p in exp_prods}
            ok_ids = set(obs) == set(exp)
            detalle = f"esperado {sorted(exp)}, observado {sorted(obs)}"
            checks["productos"] = {"paso": ok_ids, "detalle": detalle}
            for (pid, ptalle), e in exp.items():
                o = obs.get((pid, ptalle))
                if o is not None:
                    checks[f"{pid}.stock"] = {
                        "paso": o.stock == e["stock"],
                        "detalle": f"stock {o.stock} vs {e['stock']}",
                    }
                    checks[f"{pid}.precio"] = {
                        "paso": o.precio == e["precio"],
                        "detalle": f"precio {o.precio} vs {e['precio']}",
                    }
            checks["total"] = {
                "paso": last_rec.total == esperado.get("total"),
                "detalle": f"total {last_rec.total} vs {esperado.get('total')}",
            }
        # citations present in the final response
        exp_citas = esperado.get("citas", [])
        if last_turn:
            faltan = [c for c in exp_citas if c not in last_turn.response]
            checks["citas"] = {
                "paso": not faltan,
                "detalle": f"faltan {faltan}" if faltan else "todas presentes",
            }
        else:
            checks["citas"] = {"paso": False, "detalle": "sin respuesta"}

    elif tipo == "pregunta":
        pregunta = esperado.get("pregunta_esperada", "")
        checks["pregunta"] = {
            "paso": bool(last_turn and pregunta.lower() in last_turn.response.lower()),
            "detalle": f"se esperaba que pida '{pregunta}'",
        }
        checks["no_recomienda"] = {
            "paso": last_rec is None,
            "detalle": "no debe recomendar aún",
        }

    elif tipo == "sin_evidencia":
        checks["indica_falta_evidencia"] = {
            "paso": bool(last_turn and "evidencia" in last_turn.response.lower()
                         or (last_turn and "no encontré" in last_turn.response.lower())),
            "detalle": "debe indicar que no hay evidencia suficiente",
        }

    elif tipo == "sin_combinacion_viable":
        restriccion = esperado.get("restriccion", "")
        checks["restriccion"] = {
            "paso": bool(last_turn and restriccion.lower() in last_turn.response.lower()),
            "detalle": f"debe identificar la restricción '{restriccion}'",
        }
        checks["pregunta_cambio"] = {
            "paso": bool(last_turn and "?" in last_turn.response),
            "detalle": "debe preguntar qué cambio acepta",
        }

    return checks
