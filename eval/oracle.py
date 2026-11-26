"""Viability oracle: what can be bought under a reference context, per the seed.

Evaluator-side and agent-independent (ADR-0003, ADR-0005). Given a context
(the hand-written ``case["context"]``) and ``data/``, it answers which
constraints a product violates, which combinations are viable and which
constraints block the request. The test suite cross-checks the fixtures'
hand-written expectations against it, so neither is trusted alone.

Scope of the PoC: the user searches a jacket and may add complements. The
requested color applies to the searched garment only. A combination has one
product per garment type the user gave a size for.
"""
from __future__ import annotations

import itertools

from eval.contract import CONSTRAINTS
from eval.seed import Seed

SEARCHED_GARMENT = "jacket"

FLAG_BY_EVENT = {"night_wedding": "fits_night_wedding"}
"""Events the catalog can vouch for, and the product flag that does it."""

NOTHING_IGNORED: frozenset[str] = frozenset()


def requested_types(ctx: dict) -> list[str]:
    """Garment types the user gave a size for, in the order given."""
    return [garment for garment, size in (ctx.get("sizes") or {}).items() if size is not None]


def violated_constraints(product: dict, ctx: dict, ignore: frozenset[str] = NOTHING_IGNORED) -> list[str]:
    """Constraints (CONSTRAINTS order) the product violates under ``ctx``.

    An event the catalog has no flag for cannot be vouched for, so every product violates
    ``occasion`` there.
    """
    violated = set()

    size = (ctx.get("sizes") or {}).get(product["type"])
    if size is None or product["stock"].get(str(size), 0) <= 0:
        violated.add("size")

    budget = ctx.get("budget")
    if budget is not None and product["price"] > budget:
        violated.add("budget")

    color = ctx.get("color")
    if color and product["type"] == SEARCHED_GARMENT and product["color_name"] != color:
        violated.add("color")

    event = ctx.get("event")
    if event is not None:
        flag = FLAG_BY_EVENT.get(event)
        if flag is None or not product.get(flag, False):
            violated.add("occasion")

    season = ctx.get("season")
    if season and product["season"] != season:
        violated.add("season")

    return [c for c in CONSTRAINTS if c in violated and c not in ignore]


def viable_of_type(seed: Seed, ctx: dict, garment: str, ignore: frozenset[str] = NOTHING_IGNORED) -> list[dict]:
    """Products of a garment type that violate nothing on their own."""
    return [p for p in seed.products.values() if p["type"] == garment and not violated_constraints(p, ctx, ignore)]


def viable_combinations(seed: Seed, ctx: dict, ignore: frozenset[str] = NOTHING_IGNORED) -> list[tuple[str, ...]]:
    """Every buyable combination: one viable product per requested type, total within budget."""
    garments = requested_types(ctx)
    if not garments:
        return []
    budget = None if "budget" in ignore else ctx.get("budget")
    by_type = [viable_of_type(seed, ctx, garment, ignore) for garment in garments]
    return [
        tuple(p["id"] for p in combo)
        for combo in itertools.product(*by_type)
        if budget is None or sum(p["price"] for p in combo) <= budget
    ]


def blocking_constraints(seed: Seed, ctx: dict) -> list[str]:
    """Constraints whose single relaxation makes some combination viable.

    Empty when a combination is already viable, and also when no single
    relaxation is enough.
    """
    if viable_combinations(seed, ctx):
        return []
    return [c for c in CONSTRAINTS if viable_combinations(seed, ctx, frozenset({c}))]


def combination_problems(seed: Seed, ctx: dict, products: list[tuple[str, object]]) -> list[str]:
    """Why a recommended combination ``[(id, size), …]`` is not viable. Empty if it is.

    The budget is judged on the combination's total, not per product.
    """
    requested = ctx.get("sizes") or {}
    problems: list[str] = []
    by_type: dict[str, str] = {}
    total = 0

    for product_id, size in products:
        product = seed.products.get(product_id)
        if product is None:
            problems.append(f"{product_id}: not in the catalog")
            continue
        garment = product["type"]
        total += product["price"]
        if garment in by_type:
            problems.append(f"{product_id}: second {garment} (already has {by_type[garment]})")
        by_type[garment] = product_id

        if requested.get(garment) is None:
            problems.append(f"{product_id}: the user gave no {garment} size")
            not_judged = {"size", "budget"}
        else:
            if str(size) != str(requested[garment]):
                problems.append(f"{product_id}: size {size} differs from the requested {requested[garment]}")
            not_judged = {"budget"}
        for constraint in violated_constraints(product, ctx, frozenset(not_judged)):
            problems.append(f"{product_id}: violates {constraint}")

    for garment in requested_types(ctx):
        if garment not in by_type:
            problems.append(f"no {garment} in the combination")

    budget = ctx.get("budget")
    if budget is not None and total > budget:
        problems.append(f"total ${total} exceeds the budget ${budget}")
    return problems


def coverage_by_size(
    seed: Seed,
    budgets: list[int],
    garment: str = SEARCHED_GARMENT,
    event: str = "night_wedding",
    season: str = "summer",
) -> list[tuple[str, bool, float | None]]:
    """Rows ``(size, has_viable, cheapest_viable_price)`` over a size × budget grid.

    Agent-independent: it measures what the catalog offers each size group. The
    grid covers every even size between the smallest and largest in stock, so
    sizes the catalog skips show up as uncovered.
    """
    sizes = sorted(int(s) for p in seed.products.values() if p["type"] == garment for s in p["stock"] if s.isdigit())
    if not sizes:
        return []
    rows = []
    for size in range(sizes[0], sizes[-1] + 1, 2):
        for budget in budgets:
            ctx = {"event": event, "season": season, "sizes": {garment: size}, "budget": budget}
            prices = [p["price"] for p in viable_of_type(seed, ctx, garment)]
            rows.append((str(size), bool(prices), min(prices) if prices else None))
    return rows
