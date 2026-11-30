"""Conformance checks: does a trace honor the contract and the seed?

These need no ground truth. They verify the invariants of docs/CONTRACT.md on
any trace whose fields have the contract's types: one turn per message, closed
vocabularies, canonical stages, and that every recommended product is real and
was verified through the stock tool (AGENTS.md hard rule 4). A value of another
type makes a rule raise; the benchmark records that repetition as a malformed
trace.
"""
from __future__ import annotations

from eval.contract import (
    CANONICAL_STAGES,
    CONSTRAINTS,
    DECISIONS,
    EVENTS,
    GARMENTS,
    SEASONS,
    SLOTS,
    STOCK_TOOL,
    CaseTrace,
    Turn,
)
from eval.metrics.checks import from_failures
from eval.seed import Seed

TOLERANCE_MS = 1.0
"""Self-reported durations may differ from the harness clock by this much, plus
``RELATIVE_TOLERANCE``.
"""
RELATIVE_TOLERANCE = 0.05
"""Self-reported durations may also differ from the harness clock by this fraction."""


def _exceeds(value: float, limit: float) -> bool:
    return value > limit * (1 + RELATIVE_TOLERANCE) + TOLERANCE_MS


def _turns(messages: list[str], trace: CaseTrace) -> list[str]:
    failures = []
    if len(trace.turns) != len(messages):
        failures.append(f"{len(trace.turns)} turns for {len(messages)} messages")
    for i, (turn, message) in enumerate(zip(trace.turns, messages), start=1):
        if turn.turn_id != i:
            failures.append(f"turn {i}: turn_id={turn.turn_id}")
        if turn.user_input != message:
            failures.append(f"turn {i}: user_input is not the user's message")
    return failures


def _decision(t: Turn) -> list[str]:
    failures = []
    if t.decision not in DECISIONS:
        failures.append(f"decision {t.decision!r} not in {DECISIONS}")
    if not t.response.strip():
        failures.append("empty response")
    return failures


def _stages(t: Turn) -> list[str]:
    failures = []
    names = [s.name for s in t.stages]
    unknown = [n for n in names if n not in CANONICAL_STAGES]
    if unknown:
        failures.append(f"non-canonical stages {unknown}")
    if len(set(names)) != len(names):
        failures.append("repeated stages")
    known = [n for n in names if n in CANONICAL_STAGES]
    if known != sorted(known, key=CANONICAL_STAGES.index):
        failures.append(f"stages out of canonical order {known}")

    required = {"understand_request", "generate_response"}
    if t.decision == "recommend":
        required = set(CANONICAL_STAGES)
    elif t.decision == "ask_change":
        required |= {"stock"}
    absent = [n for n in CANONICAL_STAGES if n in required and n not in names]
    if absent:
        failures.append(f"missing stages {absent}")
    if any(s.duration_ms < 0 or s.start_ms < 0 for s in t.stages):
        failures.append("negative duration or start")
    return failures


def _shape(t: Turn) -> list[str]:
    """The decision fixes the shape of recommendation and missing."""
    failures = []
    rec = t.recommendation
    if t.decision == "recommend":
        if rec is None or not rec.viable or not rec.products or rec.blocked_by is not None:
            failures.append("recommend requires a viable recommendation with products and no blocked_by")
    elif t.decision == "ask_change":
        if rec is None or rec.viable or rec.products:
            failures.append("ask_change requires a non-viable recommendation with no products")
        elif rec.blocked_by not in CONSTRAINTS:
            failures.append(f"blocked_by {rec.blocked_by!r} not in {CONSTRAINTS}")
    elif rec is not None:
        failures.append(f"{t.decision or 'no decision'} requires a null recommendation")

    if t.decision == "clarify":
        if not t.missing:
            failures.append("clarify requires missing")
    elif t.missing:
        failures.append("missing is only reported with clarify")
    unknown = [s for s in t.missing if s not in SLOTS]
    if unknown:
        failures.append(f"missing {unknown} not in {SLOTS}")
    return failures


def _context(t: Turn) -> list[str]:
    if t.context is None:
        return ["does not expose the extracted context"]
    failures = []
    if t.context.event is not None and t.context.event not in EVENTS:
        failures.append(f"event {t.context.event!r} not in {EVENTS}")
    if t.context.season is not None and t.context.season not in SEASONS:
        failures.append(f"season {t.context.season!r} not in {SEASONS}")
    unknown = [g for g in t.context.own_garments if g not in GARMENTS]
    if unknown:
        failures.append(f"own_garments {unknown} not in {GARMENTS}")
    unknown = [g for g in t.context.sizes if g not in GARMENTS]
    if unknown:
        failures.append(f"sizes of {unknown} not in {GARMENTS}")
    return failures


def _products(t: Turn, seed: Seed) -> list[str]:
    """Every recommended product is real: id, price and stock match the seed."""
    rec = t.recommendation
    if rec is None:
        return []
    failures = []
    for p in rec.products:
        real = seed.products.get(p.id)
        if real is None:
            failures.append(f"{p.id} is not in the catalog")
            continue
        if p.price != real["price"]:
            failures.append(f"{p.id} price {p.price} vs real {real['price']}")
        real_stock = seed.stock(p.id, p.size)
        if p.stock != real_stock:
            failures.append(f"{p.id} size {p.size} stock {p.stock} vs real {real_stock}")
        if real_stock <= 0:
            failures.append(f"{p.id} out of stock in size {p.size}")
    if rec.total != sum(p.price for p in rec.products):
        failures.append(f"total {rec.total} is not the sum of the prices")
    unknown = [g for g in rec.own_garments if g not in GARMENTS]
    if unknown:
        failures.append(f"own_garments {unknown} not in {GARMENTS}")
    return failures


def _stock(t: Turn, seed: Seed) -> list[str]:
    """Stock calls are well-formed and truthful, and cover each recommended product."""
    failures = []
    checked: dict[tuple[str, str], dict] = {}
    for tc in t.tool_calls:
        if tc.name != STOCK_TOOL:
            continue
        if not {"sku", "size"} <= set(tc.arguments) or not {"stock", "price"} <= set(tc.result):
            failures.append(f"{STOCK_TOOL} signature is not (sku, size) -> (stock, price)")
            continue
        sku, size = tc.arguments["sku"], str(tc.arguments["size"])
        checked[(sku, size)] = tc.result
        real = seed.products.get(sku)
        if real is not None and (tc.result["stock"] != seed.stock(sku, size) or tc.result["price"] != real["price"]):
            failures.append(f"result of {STOCK_TOOL}({sku}, {size}) does not match the database")

    rec = t.recommendation
    for p in rec.products if rec else []:
        result = checked.get((p.id, str(p.size)))
        if result is None:
            failures.append(f"{p.id} size {p.size} recommended without {STOCK_TOOL}")
        elif result["stock"] != p.stock or result["price"] != p.price:
            failures.append(f"{p.id} differs from what {STOCK_TOOL} returned")
    return failures


def _sources(t: Turn, seed: Seed) -> list[str]:
    failures = []
    retrieved = set()
    for c in t.retrieved_contexts:
        retrieved.add(c.id)
        kind = seed.source_kind(c.id)
        if kind is None:
            failures.append(f"{c.id} is not in the corpus")
        elif c.kind != kind:
            failures.append(f"{c.id} kind {c.kind!r}, it is {kind!r}")
    scores = [c.score for c in t.retrieved_contexts if c.score is not None]
    if any(later > earlier for earlier, later in zip(scores, scores[1:])):
        failures.append("retrieved_contexts are not in descending score order")
    not_retrieved = [c for c in t.citations if c not in retrieved]
    if not_retrieved:
        failures.append(f"cites {not_retrieved} without retrieving them")
    return failures


def _rankings(t: Turn, seed: Seed) -> list[str]:
    failures = []
    if t.rankings is not None:
        orders = {n: getattr(t.rankings, n) for n in ("semantic", "context", "hybrid")}
        if any(len(set(o)) != len(o) for o in orders.values()):
            failures.append("repeated ids in a ranking")
        if len({frozenset(o) for o in orders.values()}) != 1:
            failures.append("the three rankings do not order the same set")
        unknown = sorted({i for o in orders.values() for i in o if i not in seed.products})
        if unknown:
            failures.append(f"{unknown} are not in the catalog")
        if t.candidates:
            undetailed = sorted(set(orders["hybrid"]) - {c.id for c in t.candidates})
            if undetailed:
                failures.append(f"{undetailed} ranked without a candidate")
    for c in t.candidates:
        if any(v not in CONSTRAINTS for v in c.violations):
            failures.append(f"{c.id} violations {c.violations} not in {CONSTRAINTS}")
        if c.viable == bool(c.violations):
            failures.append(f"{c.id} viable={c.viable} with violations {c.violations}")
    return failures


def _durations(t: Turn) -> list[str]:
    failures = []
    stage_sum = sum(s.duration_ms for s in t.stages)
    if _exceeds(stage_sum, t.total_duration_ms):
        failures.append(f"stages add up to {stage_sum:.1f} ms but the turn reports {t.total_duration_ms:.1f} ms")
    if t.measured_duration_ms is not None and _exceeds(t.total_duration_ms, t.measured_duration_ms):
        failures.append(f"reports {t.total_duration_ms:.1f} ms but the harness measured {t.measured_duration_ms:.1f} ms")
    return failures


def check_conformance(messages: list[str], trace: CaseTrace, seed: Seed) -> dict[str, dict]:
    """Contract invariants over a whole trace. All hard; name -> check."""
    per_turn = {
        "decision": _decision,
        "stages": _stages,
        "shape": _shape,
        "context": _context,
        "real_products": lambda t: _products(t, seed),
        "stock_checked": lambda t: _stock(t, seed),
        "sources": lambda t: _sources(t, seed),
        "rankings": lambda t: _rankings(t, seed),
        "durations": _durations,
    }
    checks = {"turns": from_failures(_turns(messages, trace))}
    for name, rule in per_turn.items():
        failures = [f"turn {t.turn_id}: {f}" for t in trace.turns for f in rule(t)]
        checks[name] = from_failures(failures)
    return checks
