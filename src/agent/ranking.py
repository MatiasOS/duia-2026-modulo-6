"""``ranking``: compatibility score, the three orders and the combination to offer.

Every candidate is a product the retriever brought, with its facts read from the
structured base (``StockDB.product``) and its stock from ``check_stock``. The
policy is the one of ADR-0005, written for the agent:

* hard constraints (size in stock, budget, color, occasion, season) **filter**;
* the rest **orders**: the hybrid score mixes how well the product fits the
  request (``context``), the user's history (``profile``) and what sells
  (``popularity``, which stands in for "similar users": the seed has no
  co-purchase data).

The three orders (``semantic``, ``context``, ``hybrid``) rank the same
candidates: the jackets the retriever brought. Complements (the shirt) are
chosen by semantic closeness among the viable ones.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from typing import Optional

from eval.contract import CONSTRAINTS, Candidate, RequestContext, Rankings

PRIMARY_GARMENT = "jacket"

WEIGHTS_WITH_HISTORY = {"context": 0.6, "profile": 0.24, "popularity": 0.16}
"""Hybrid weights for a user with history (ADR-0005)."""
WEIGHTS_NEW_USER = {"context": 0.75, "profile": 0.0, "popularity": 0.25}
"""Hybrid weights without history (ADR-0005): the profile weight goes to the request."""

NEGOTIABILITY_DEFAULT = ("budget", "color", "season", "size", "occasion")
"""Which blocking constraint to name first: the most negotiable one (ADR-0005)."""
NEGOTIABILITY = NEGOTIABILITY_DEFAULT
"""The order in use, editable from the admin page (src/admin/settings.py)."""

JACKETS_CAP = 12
COMPLEMENTS_CAP = 6

OPTIONS_COUNT = 3
"""How many combinations a recommendation offers (the first is the recommendation itself).

Editable from the admin page.
"""


@dataclass
class Item:
    """A retrieved product with what the stock tool and the base say about it."""

    facts: dict
    """``StockDB.product()`` (id, type, name, color_name, price, season, occasions) plus ``fits_occasion``."""
    size: object
    """The size checked (the user's size for its garment)."""
    stock: int
    """``check_stock`` result."""
    price: int
    """``check_stock`` result."""
    semantic: float = 0.0
    """Retrieval similarity."""

    @property
    def id(self) -> str:
        return self.facts["id"]

    @property
    def type(self) -> str:
        return self.facts["type"]


@dataclass
class RankingResult:
    candidates: list[Candidate]
    rankings: Rankings
    chosen: list[Item] = field(default_factory=list)
    """The combination to offer (empty: none viable)."""
    blocked_by: Optional[str] = None
    """The constraint to name, when nothing is viable."""
    relaxed_options: list[tuple[Item, ...]] = field(default_factory=list)
    """The combinations viable without ``blocked_by``."""
    also_blocking: list[str] = field(default_factory=list)
    """When one relaxation is not enough: the others."""
    dropped: list[str] = field(default_factory=list)
    """Optional garments left out to fit the budget."""
    repeated: bool = False
    """Another option was asked and there is none."""
    options: list[list[Item]] = field(default_factory=list)
    """``chosen`` first, then other viable combinations."""
    unavailable: list[str] = field(default_factory=list)
    """Requested garments without a single candidate: nothing to offer, and no constraint to blame."""


@dataclass
class Preferences:
    """What the user said beyond the contract's context: it shapes the choice, not the slots."""

    excluded_colors: tuple = ()
    """Jacket colors rejected."""
    optional: tuple = ()
    """Garments that can be dropped to fit the budget ("si alcanza")."""
    shown: tuple = ()
    """Combinations already offered (tuples of ids)."""
    alternative: bool = False
    """The user asked for another combination."""
    focus: Optional[str] = None
    locked: dict[str, str] = field(default_factory=dict)
    scoped_colors: dict[str, str] = field(default_factory=dict)
    previous_options: tuple = ()


def violations(item: Item, ctx: RequestContext, ignore: frozenset = frozenset(),
               excluded_colors: tuple = (), scoped_colors: Optional[dict[str, str]] = None) -> list[str]:
    """Constraints (in CONSTRAINTS order) the product violates on its own.

    The product fits the event when its ``occasions`` include the one the user named (the stock
    stage marks it as ``fits_occasion``). A product without occasions fits none.
    """
    found = set()
    primary = item.type == next(iter(requested_types(ctx)), None)
    if primary and item.facts["color_name"] in excluded_colors:
        found.add("color")
    if ctx.sizes.get(item.type) is None or item.stock <= 0:
        found.add("size")
    if ctx.budget is not None and item.price > ctx.budget:
        found.add("budget")
    color = (scoped_colors or {}).get(item.type, ctx.color if primary else None)
    if color and item.facts["color_name"] != color:
        found.add("color")
    if ctx.event is not None and not item.facts.get("fits_occasion", False):
        found.add("occasion")
    if ctx.season and item.facts["season"] not in (ctx.season, "all"):
        found.add("season")
    return [c for c in CONSTRAINTS if c in found and c not in ignore]


def profile_score(item: Item, ctx: RequestContext, user: Optional[dict]) -> Optional[float]:
    """How the product matches the user's history: price range and usual colors.

    A color said in the chat overrides the profile's colors.
    """
    if user is None:
        return None
    lowest, highest = user["price_range"]
    parts = [1.0 if lowest <= item.price <= highest else 0.0]
    if not ctx.color:
        parts.append(1.0 if item.facts["color_name"] in user["colors"] else 0.0)
    return sum(parts) / len(parts)


def score(item: Item, ctx: RequestContext, user: Optional[dict], popularity: dict, max_sold: int,
          excluded_colors: tuple = (), scoped_colors: Optional[dict[str, str]] = None) -> Candidate:
    broken = violations(item, ctx, excluded_colors=excluded_colors, scoped_colors=scoped_colors)
    context = 1 - len(broken) / len(CONSTRAINTS)
    profile = profile_score(item, ctx, user)
    popular = popularity.get(item.id, 0) / max_sold if max_sold else 0.0
    weights = WEIGHTS_WITH_HISTORY if user is not None else WEIGHTS_NEW_USER
    hybrid = weights["context"] * context + weights["profile"] * (profile or 0.0) + weights["popularity"] * popular
    return Candidate(
        id=item.id,
        viable=not broken,
        violations=broken,
        semantic_score=round(item.semantic, 4),
        context_score=round(context, 4),
        profile_score=None if profile is None else round(profile, 4),
        hybrid_score=round(hybrid, 4),
    )


def requested_types(ctx: RequestContext) -> list[str]:
    """Return the requested, sized garments that the user does not own."""
    garments = [g for g, size in ctx.sizes.items() if size is not None and g not in ctx.own_garments]
    return sorted(garments, key=lambda garment: garment != PRIMARY_GARMENT)


def combinations(items: list[Item], order: list[str], ctx: RequestContext,
                 ignore: frozenset = frozenset(), excluded_colors: tuple = (),
                 garments: Optional[list] = None,
                 scoped_colors: Optional[dict[str, str]] = None) -> list[tuple[Item, ...]]:
    """Find verified combinations within the total budget.

    The first category follows hybrid ranking; the rest follow semantic ranking.
    """
    garments = requested_types(ctx) if garments is None else garments
    if not garments:
        return []
    excluded = () if "color" in ignore else excluded_colors
    positions = {sku: index for index, sku in enumerate(order)}
    groups = []
    for index, garment in enumerate(garments):
        eligible = [i for i in items if i.type == garment and not violations(i, ctx, ignore, excluded, scoped_colors)]
        if index == 0:
            eligible.sort(key=lambda i: positions.get(i.id, len(positions)))
        else:
            eligible.sort(key=lambda i: -i.semantic)
        limit = JACKETS_CAP if index == 0 else COMPLEMENTS_CAP
        top = eligible[:limit]
        if eligible:
            cheapest = min(eligible, key=lambda item: item.price)
            if cheapest not in top:
                top.append(cheapest)
        groups.append(top)
    budget = None if "budget" in ignore else ctx.budget
    return [
        combo for combo in itertools.product(*groups)
        if budget is None or sum(i.price for i in combo) <= budget
    ]


def blocking_constraint(items: list[Item], order: list[str], ctx: RequestContext,
                        excluded_colors: tuple = (), garments: Optional[list] = None,
                        scoped_colors: Optional[dict[str, str]] = None) -> tuple[str, list, list]:
    """The constraint to name when nothing is viable, what relaxing it would allow, and any partner.

    A constraint blocks when relaxing it alone makes some combination viable; among
    those, the most negotiable is named. When no single relaxation is enough, the
    most negotiable *pair* that works is named (the first one goes to ``blocked_by``).
    Otherwise the constraint the candidates break most often is named.

    Every requested garment needs at least one candidate: with none, no constraint explains
    the block, so naming one would be a made-up reason (``rank`` reports those garments as
    ``unavailable`` instead). Raises ``ValueError`` when no candidate breaks any constraint.
    """
    def relaxed(constraints) -> list:
        return combinations(items, order, ctx, frozenset(constraints), excluded_colors, garments, scoped_colors)

    by_negotiability = sorted(CONSTRAINTS, key=NEGOTIABILITY.index)
    for constraint in by_negotiability:
        options = relaxed({constraint})
        if options:
            return constraint, options, []
    for pair in itertools.combinations(by_negotiability, 2):
        options = relaxed(set(pair))
        if options:
            return pair[0], options, [pair[1]]
    counts = {c: 0 for c in CONSTRAINTS}
    for item in items:
        for c in violations(item, ctx, excluded_colors=excluded_colors, scoped_colors=scoped_colors):
            counts[c] += 1
    broken = [c for c in CONSTRAINTS if counts[c]]
    if not broken:
        raise ValueError("every requested garment needs at least one candidate")
    return max(broken, key=lambda c: (counts[c], -NEGOTIABILITY.index(c))), [], []


def pick_options(combos: list, count: int, focus: Optional[str] = None) -> list[list[Item]]:
    """Diversify by the garment the user is shopping for in this turn."""
    picked, seen = [], set()
    for combo in combos:
        item = next((item for item in combo if item.type == focus), combo[0])
        if item.id not in seen:
            picked.append(list(combo))
            seen.add(item.id)
        if len(picked) == count:
            break
    if focus is None and len(picked) == 1:
        picked.extend(list(combo) for combo in combos if list(combo) != picked[0])
    return picked[:count]


def rank(items: list[Item], ctx: RequestContext, user: Optional[dict], popularity: dict,
         prefs: Optional[Preferences] = None) -> RankingResult:
    """Score the candidates, order them three ways and pick the combinations to offer.

    When nothing is viable, the optional garments ("y si alcanza una camisa") are dropped
    before giving up. A requested garment without any candidate (the catalog has none) is
    reported in ``unavailable``: nothing is chosen and no constraint is named, because none
    of them is the reason.
    """
    prefs = prefs or Preferences()
    excluded = tuple(prefs.excluded_colors)
    garments = requested_types(ctx)
    primary_type = garments[0] if garments else None
    items = [item for item in items if prefs.locked.get(item.type, item.id) == item.id]
    max_sold = max(popularity.values()) if popularity else 0
    candidates = [score(i, ctx, user, popularity, max_sold, excluded, prefs.scoped_colors) for i in items]
    primary = [c for c in candidates if any(i.id == c.id and i.type == primary_type for i in items)]
    semantic = sorted(primary, key=lambda c: -(c.semantic_score or 0.0))
    rankings = Rankings(
        semantic=[c.id for c in semantic],
        context=[c.id for c in sorted(semantic, key=lambda c: -(c.context_score or 0.0))],
        hybrid=[c.id for c in sorted(semantic, key=lambda c: (not c.viable, -(c.hybrid_score or 0.0)))],
    )
    unavailable = [garment for garment in garments if not any(item.type == garment for item in items)]
    if unavailable:
        return RankingResult(candidates, rankings, unavailable=unavailable)
    viable = combinations(items, rankings.hybrid, ctx, excluded_colors=excluded, garments=garments,
                          scoped_colors=prefs.scoped_colors)
    dropped: list[str] = []
    if not viable:
        kept = [g for g in garments if g not in prefs.optional or g in prefs.locked]
        if kept != garments:
            viable = combinations(items, rankings.hybrid, ctx, excluded_colors=excluded, garments=kept,
                                  scoped_colors=prefs.scoped_colors)
            if viable:
                dropped = [g for g in garments if g not in kept]
                garments = kept
    if viable:
        pool, repeated = list(viable), False
        focus = prefs.focus if prefs.focus in garments else next(
            (garment for garment in garments if prefs.locked and garment not in prefs.locked), None,
        )
        if focus and prefs.previous_options:
            item_types = {item.id: item.type for item in items}
            baseline = set(prefs.previous_options[0])
            previously_offered = {sku for option in prefs.previous_options for sku in option
                                  if item_types.get(sku) == focus}
            pool.sort(key=lambda combo: (
                next((item.id in previously_offered for item in combo if item.type == focus), False)
                if prefs.alternative else False,
                sum(item.id not in baseline for item in combo if item.type != focus),
            ))
        elif prefs.alternative:
            shown = {tuple(combo) for combo in prefs.shown}
            fresh = [combo for combo in viable if tuple(item.id for item in combo) not in shown]
            shown_primary = {combo[0] for combo in shown if combo}
            fresh.sort(key=lambda combo: combo[0].id in shown_primary)
            pool, repeated = (fresh, False) if fresh else (list(viable), True)
        options = pick_options(pool, OPTIONS_COUNT, focus)
        return RankingResult(candidates, rankings, chosen=options[0], dropped=dropped, repeated=repeated,
                             options=options)
    blocked_by, options, partners = blocking_constraint(items, rankings.hybrid, ctx, excluded, garments,
                                                       prefs.scoped_colors)
    return RankingResult(candidates, rankings, blocked_by=blocked_by, relaxed_options=options,
                         also_blocking=partners)
