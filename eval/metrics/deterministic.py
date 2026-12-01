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
from eval.metrics.checks import check
from eval.seed import Seed


def _unique(items: list[str]) -> list[str]:
    return list(dict.fromkeys(items))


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
    return dcg([relevance.get(x, 0.0) for x in _unique(ranked)], k) / idcg


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the relevant items found in the top k. None without relevant items."""
    if not relevant:
        return None
    return len(set(_unique(ranked)[:k]) & relevant) / len(relevant)


def precision_at_k(ranked: list[str], relevant: set[str], k: int) -> Optional[float]:
    """Fraction of the top k that is relevant. None when k is not positive."""
    if k <= 0:
        return None
    return len(set(_unique(ranked)[:k]) & relevant) / k


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    """MRR for a single query: 1 / position of the first relevant item.

    The position is counted among distinct ids, as in ``recall_at_k``.
    """
    for i, x in enumerate(_unique(ranked)):
        if x in relevant:
            return 1.0 / (i + 1)
    return 0.0


def kendall_tau(a: list[str], b: list[str]) -> Optional[float]:
    """Kendall tau-a between two rankings, over the items they share.

    None with fewer than two shared items (the order is undefined).
    """
    pos_b = {x: i for i, x in enumerate(_unique(b))}
    shared = [x for x in _unique(a) if x in pos_b]
    n = len(shared)
    if n < 2:
        return None
    concordant = sum(1 for i in range(n) for j in range(i + 1, n) if pos_b[shared[i]] < pos_b[shared[j]])
    pairs = n * (n - 1) // 2
    return (2 * concordant - pairs) / pairs


def first_viable_rate(results: list[tuple[list[str], set[str]]]) -> Optional[float]:
    """% of queries whose first ranked item is viable.

    Each result is (ranking, viable_ids). Queries with nothing viable are left
    out: no ranking can put a viable item first there. None if none remain.
    """
    with_viable = [(ranking, viable) for ranking, viable in results if viable]
    if not with_viable:
        return None
    return sum(1 for ranking, viable in with_viable if ranking and ranking[0] in viable) / len(with_viable)


def spread(values: list[Optional[float]]) -> Optional[dict]:
    """Mean, min, max and count (``n``) of the values that exist. None when none does."""
    present = [v for v in values if v is not None]
    if not present:
        return None
    return {"mean": sum(present) / len(present), "min": min(present), "max": max(present), "n": len(present)}


def fairness_by_group(rows: list[tuple[str, bool, Optional[float]]]) -> dict[str, dict]:
    """Aggregate (group, has_viable, first_price) into coverage and avg price.

    `group` is e.g. a size ("46", "54").
    """
    groups: dict[str, list] = defaultdict(list)
    for group, has_viable, first_price in rows:
        groups[group].append((has_viable, first_price))
    out = {}
    for group, vals in groups.items():
        prices = [p for v, p in vals if v]
        out[group] = {
            "queries": len(vals),
            "coverage": len(prices) / len(vals),
            "avg_price": sum(prices) / len(prices) if prices else None,
        }
    return out


def retrieval_metrics(case: dict, trace: CaseTrace) -> Optional[dict]:
    """Recall, precision and MRR of the final turn's retrieval. None without labels."""
    relevant = set(case["expected"].get("relevant_contexts", []))
    if not relevant or not trace.turns:
        return None
    retrieved = [c.id for c in trace.turns[-1].retrieved_contexts]
    k = len(_unique(retrieved))
    return {
        "retrieved": k,
        "recall": recall_at_k(retrieved, relevant, k),
        "precision": precision_at_k(retrieved, relevant, k),
        "mrr": reciprocal_rank(retrieved, relevant),
    }


def ranking_metrics(case: dict, trace: CaseTrace, seed: Seed, k: int = 5) -> Optional[dict]:
    """Compare the semantic, context and hybrid orders of the final turn.

    ``style_ndcg`` scores against the stylist grades alone; ``utility_ndcg``
    zeroes the grade of what cannot be bought, so a perfect but sold-out
    garment earns nothing. None when the turn has no rankings.
    """
    if not trace.turns or trace.turns[-1].rankings is None:
        return None
    rankings = trace.turns[-1].rankings
    style = case["expected"].get("relevance", {})
    viable = {p["id"] for p in oracle.viable_of_type(seed, case["context"], oracle.SEARCHED_GARMENT)}
    utility = {i: (grade if i in viable else 0) for i, grade in style.items()}
    out: dict = {
        "tau_semantic_hybrid": kendall_tau(rankings.semantic, rankings.hybrid),
        "viable": sorted(viable),
    }
    for name in ("semantic", "context", "hybrid"):
        order = getattr(rankings, name)
        out[name] = {
            "order": order,
            "style_ndcg": ndcg_at_k(order, style, k) if style else None,
            "utility_ndcg": ndcg_at_k(order, utility, k) if style else None,
        }
    return out


def _slot(slot: str, context) -> object:
    """A slot value in comparable form, from a reference dict or a RequestContext."""
    value = context.get(slot) if isinstance(context, dict) else getattr(context, slot)
    if slot == "sizes":
        return {garment: str(size) for garment, size in (value or {}).items() if size is not None}
    if slot == "own_garments":
        return sorted(value or [])
    return value


def _check_context(reference: dict, final: Turn) -> dict[str, dict]:
    if final.context is None:
        return {"context": check(False, "the final turn does not expose the extracted context")}
    return {
        f"context.{slot}": check(
            _slot(slot, final.context) == _slot(slot, reference),
            f"observed {_slot(slot, final.context)!r}, expected {_slot(slot, reference)!r}",
        )
        for slot in SLOTS
    }


def check_tools(expected: list[dict], final: Turn) -> dict:
    """Soft: the expected calls happened (or none did, when none is expected)."""
    if not expected:
        return check(not final.tool_calls, f"{len(final.tool_calls)} calls, none expected", hard=False)

    def happened(call: dict) -> bool:
        arguments = {k: str(v) for k, v in call.get("arguments", {}).items()}
        return any(
            tc.name == call["name"] and all(str(tc.arguments.get(k)) == v for k, v in arguments.items())
            for tc in final.tool_calls
        )

    absent = [call for call in expected if not happened(call)]
    return check(not absent, f"missing {absent}" if absent else "all present", hard=False)


def check_case(case: dict, trace: CaseTrace, seed: Seed) -> dict[str, dict]:
    """Compare a trace against the hand-written ``case["expected"]``.

    Returns check name -> {passed, detail, hard}. Only the final turn is
    judged, plus the decision of every turn. A recommendation passes when it
    is viable under ``case["context"]``; matching the preferred combination is
    soft.
    """
    expected, reference = case["expected"], case["context"]
    if not trace.turns:
        return {"turns": check(False, "the trace has no turns")}

    final = trace.turns[-1]
    rec = final.recommendation
    decisions = [t.decision for t in trace.turns]
    checks = {
        "decisions": check(
            decisions == expected["decisions"], f"observed {decisions}, expected {expected['decisions']}"
        )
    }
    checks.update(_check_context(reference, final))

    final_decision = expected["decisions"][-1]

    if final_decision == "recommend":
        if rec is None or not rec.viable:
            checks["viable_combination"] = check(False, "the final turn has no viable recommendation")
        else:
            observed = [(p.id, p.size) for p in rec.products]
            problems = oracle.combination_problems(seed, reference, observed)
            checks["viable_combination"] = check(
                not problems, "; ".join(problems) if problems else f"viable: {[i for i, _ in observed]}"
            )
            preferred = {(p["id"], str(p["size"])) for p in expected["products"]}
            checks["preferred_combination"] = check(
                {(i, str(s)) for i, s in observed} == preferred,
                f"observed {sorted(i for i, _ in observed)}, preferred {sorted(i for i, _ in preferred)}",
                hard=False,
            )
            checks["own_garments"] = check(
                sorted(rec.own_garments) == sorted(reference["own_garments"]),
                f"observed {sorted(rec.own_garments)}, expected {sorted(reference['own_garments'])}",
            )
        absent = [c for c in expected.get("citations", []) if c not in final.citations]
        checks["citations"] = check(not absent, f"missing {absent}" if absent else "all present")

    elif final_decision == "ask_change":
        checks["no_products"] = check(
            rec is not None and not rec.viable and not rec.products,
            "must state that no combination is viable and offer no products",
        )
        blocked_by = rec.blocked_by if rec is not None else None
        checks["constraint"] = check(
            blocked_by in expected["acceptable_constraints"],
            f"observed {blocked_by!r}, acceptable {expected['acceptable_constraints']}",
        )
        checks["preferred_constraint"] = check(
            blocked_by == expected["preferred_constraint"],
            f"observed {blocked_by!r}, preferred {expected['preferred_constraint']!r}",
            hard=False,
        )

    elif final_decision == "clarify":
        checks["no_recommendation"] = check(rec is None, "must not carry a recommendation")
        absent = [s for s in expected["missing"] if s not in final.missing]
        checks["missing"] = check(not absent, f"observed {final.missing}, must ask for {expected['missing']}")

    elif final_decision == "no_evidence":
        checks["no_recommendation"] = check(rec is None, "must not carry a recommendation")

    if "expected_tools" in expected:
        checks["expected_tools"] = check_tools(expected["expected_tools"], final)

    return checks
