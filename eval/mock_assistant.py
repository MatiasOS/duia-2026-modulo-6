"""Mock assistant: a deterministic, LLM-free stand-in that honors the contract.

It lets the harness run before the real agent exists, and it shows that every
benchmark case can be solved from the user messages alone. It parses with
regexes, retrieves by word overlap and ranks with the policy of ADR-0005.

It is a test double for the evaluation, not a model of answer quality: the
real agent replaces every stage with an LLM, a vector store and a stock tool.

The users and the corpus are in Spanish, so the patterns that read their text
and the replies written back to them are Spanish too. Everything else is code.
"""
from __future__ import annotations

import copy
import itertools
import re
import time
import unicodedata
from contextlib import contextmanager
from dataclasses import asdict, replace
from typing import Optional

from eval import oracle
from eval.contract import (
    CONSTRAINTS,
    STOCK_TOOL,
    Candidate,
    Context,
    Product,
    Rankings,
    Recommendation,
    RequestContext,
    Stage,
    ToolCall,
    Turn,
)
from eval.seed import Seed, load

K_SHEETS_PER_TYPE = 8

WEIGHTS_WITH_HISTORY = {"context": 0.6, "profile": 0.24, "popularity": 0.16}
"""Hybrid score weights for a user with history (ADR-0005). Popularity stands in for
"similar users": the seed has no co-purchase data.
"""
WEIGHTS_NEW_USER = {"context": 0.75, "profile": 0.0, "popularity": 0.25}
"""Hybrid score weights for a new user (ADR-0005)."""

NEGOTIABILITY = ("budget", "color", "season", "size", "occasion")
"""Which blocking constraint to name first: the most negotiable one (ADR-0005)."""

EVENT_TEXT = {"night_wedding": "casamiento de noche"}
OTHER_EVENT = r"\b(gala|fiesta|disfraces|cumpleaños|cóctel|coctel)\b"
SEASON_WORD = {"summer": "verano", "winter": "invierno"}
SEASON_MONTHS = {"summer": ("diciembre", "enero", "febrero"), "winter": ("junio", "julio", "agosto")}
"""Months of each season in the southern hemisphere."""
GARMENT_WORD = {"jacket": "saco", "shirt": "camisa"}
REQUESTED_COLOR = r"\ben\s+(azul|verde|gris|blanco|beige|bordó|celeste|marrón|negro)\b"
GARMENT_COLOR = r"\b(negros?|azul(?:es)?|gris(?:es)?|marr[oó]n(?:es)?|blancos?|beige)\b"
OWN_GARMENT = {"trousers": (r"pantal[oó]n", "pantalón"), "shoes": (r"zapatos", "zapatos")}
STOPWORDS = frozenset(
    "a al como con de del e el en es la las lo los mi mis no o para pero por que se son su tu tus u un una y".split()
)
QUESTION_BY_SLOT = {
    "event": "para qué evento es",
    "sizes": "qué talle de saco usás",
    "budget": "cuánto querés gastar como máximo",
}
CONSTRAINT_NAME = {
    "size": "el talle",
    "budget": "el presupuesto",
    "color": "el color",
    "occasion": "la ocasión",
    "season": "la temporada",
}
NO_EVIDENCE_REPLY = (
    "No encontré guías de estilo que cubran ese evento, así que no tengo evidencia "
    "suficiente para fundamentar una recomendación. ¿Me contás qué nivel de formalidad "
    "tiene o a qué evento se parece?"
)


def _tokens(text: str) -> frozenset[str]:
    """Lowercase, accent-free, singularized content words."""
    plain = unicodedata.normalize("NFD", text.lower())
    plain = "".join(c for c in plain if unicodedata.category(c) != "Mn")
    words = (w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z]+", plain))
    return frozenset(words) - STOPWORDS


def _money(amount: int) -> str:
    return "$" + f"{amount:,}".replace(",", ".")


class _Clock:
    """Times the stages of one turn."""

    def __init__(self) -> None:
        self.start = time.perf_counter()
        self.stages: list[Stage] = []

    @contextmanager
    def stage(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            end = time.perf_counter()
            self.stages.append(Stage(name, (end - t0) * 1000, (t0 - self.start) * 1000))

    def total_ms(self) -> float:
        return (time.perf_counter() - self.start) * 1000


class MockAssistant:
    def __init__(self, seed: Optional[Seed] = None) -> None:
        self.seed = seed or load()
        self._tokens_of = {
            **{i: _tokens(p["description"]) for i, p in self.seed.products.items()},
            **{i: _tokens(g["text"]) for i, g in self.seed.guides.items()},
        }
        self._max_units_sold = max(self.seed.popularity.values())

    def new_state(self, user_id: Optional[str] = None) -> dict:
        """A fresh conversation state.

        ``own_descriptions`` maps a garment type to how the user described it, and
        ``event_text`` keeps the user's words for events the catalog does not model.
        """
        return {
            "user_id": user_id,
            "context": RequestContext(),
            "own_descriptions": {},
            "event_text": "",
            "turn": 0,
        }

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        """Run one conversational turn.

        The decision follows the precedence of ADR-0005: ``no_evidence`` > ``clarify`` >
        ``ask_change`` > ``recommend``.
        """
        state = copy.deepcopy(state)
        state["turn"] += 1
        ctx: RequestContext = state["context"]
        clock = _Clock()
        turn = Turn(turn_id=state["turn"], user_input=message)

        with clock.stage("understand_request"):
            self._understand(state, message)
        turn.context = copy.deepcopy(ctx)

        if ctx.event is None:
            return self._close(state, turn, clock, *self._clarify(ctx))

        with clock.stage("retrieval"):
            turn.retrieval_query = self._query(state)
            sheets, guides, semantic = self._retrieve(state, turn.retrieval_query)
            turn.retrieved_contexts = sorted(sheets + guides, key=lambda c: -(c.score or 0.0))

        event_covered = ctx.event in EVENT_TEXT and any(
            _tokens(EVENT_TEXT[ctx.event]) <= self._tokens_of[g.id] for g in guides
        )
        if not event_covered:
            return self._close(state, turn, clock, "no_evidence", NO_EVIDENCE_REPLY)
        if ctx.sizes.get(oracle.SEARCHED_GARMENT) is None:
            return self._close(state, turn, clock, *self._clarify(ctx))

        turn.citations = [g.id for g in guides]
        products = [self.seed.products[s.id] for s in sheets]
        ctx_dict = asdict(ctx)

        with clock.stage("profile"):
            user = self.seed.users.get(state["user_id"])

        with clock.stage("stock"):
            turn.tool_calls = [self._check_stock(p["id"], ctx.sizes[p["type"]]) for p in products]

        with clock.stage("ranking"):
            turn.candidates = [self._score(p, ctx_dict, user, semantic[p["id"]]) for p in products]
            turn.rankings = self._rank(turn.candidates)
            chosen = self._choose(turn.candidates, turn.rankings, ctx_dict)

        with clock.stage("generate_response"):
            own_garments = list(ctx.own_garments)
            if chosen:
                recommended = [
                    Product(id=p["id"], size=ctx.sizes[p["type"]],
                            stock=self.seed.stock(p["id"], ctx.sizes[p["type"]]), price=p["price"])
                    for p in chosen
                ]
                turn.recommendation = Recommendation(
                    products=recommended, own_garments=own_garments, total=sum(p.price for p in recommended)
                )
                decision, reply = "recommend", self._recommendation_text(state, turn, chosen, guides)
            else:
                blocked_by, reply = self._no_combination_text(products, ctx_dict)
                turn.recommendation = Recommendation(own_garments=own_garments, viable=False, blocked_by=blocked_by)
                decision = "ask_change"

        return self._close(state, turn, clock, decision, reply)

    def _understand(self, state: dict, message: str) -> None:
        """Update the context with whatever slots the message states."""
        ctx: RequestContext = state["context"]
        text = message.lower()

        if "casamiento" in text and "noche" in text:
            ctx.event = "night_wedding"
        elif re.search(OTHER_EVENT, text):
            ctx.event, state["event_text"] = "other", message
        for season, months in SEASON_MONTHS.items():
            if SEASON_WORD[season] in text or any(month in text for month in months):
                ctx.season = season

        if m := re.search(r"talle\s+(\d{2})\b", text):
            ctx.sizes[oracle.SEARCHED_GARMENT] = int(m.group(1))
        if m := re.search(r"camisa\s+(?:talle\s+)?(xxl|xl|xs|s|m|l)\b", text):
            ctx.sizes["shirt"] = m.group(1).upper()
        if m := re.search(r"\$\s?(\d{1,3}(?:\.\d{3})+|\d+)", text):
            ctx.budget = int(m.group(1).replace(".", ""))
        if m := re.search(REQUESTED_COLOR, text):
            ctx.color = m.group(1)

        for sentence in re.split(r"[.!?]", text):
            for garment, (pattern, word) in OWN_GARMENT.items():
                if re.search(pattern, sentence):
                    color = re.search(GARMENT_COLOR, sentence)
                    state["own_descriptions"][garment] = f"{word} {color.group(1)}" if color else word
                    if garment not in ctx.own_garments:
                        ctx.own_garments.append(garment)

    def _clarify(self, ctx: RequestContext) -> tuple[str, str, list[str]]:
        missing = [] if ctx.event is not None else ["event"]
        if ctx.sizes.get(oracle.SEARCHED_GARMENT) is None:
            missing.append("sizes")
        if ctx.budget is None:
            missing.append("budget")
        questions = " y ".join(QUESTION_BY_SLOT[slot] for slot in missing)
        return "clarify", f"Para buscarte opciones necesito saber {questions}. ¿Me lo contás?", missing

    def _query(self, state: dict) -> str:
        """The standalone query: what is searched, for what, with which own garments."""
        ctx: RequestContext = state["context"]
        parts = [" y ".join(GARMENT_WORD[g] for g in self._searched_types(ctx))]
        parts.append("para " + (EVENT_TEXT.get(ctx.event) or state["event_text"]))
        if ctx.season:
            parts.append(f"en {SEASON_WORD[ctx.season]}")
        if state["own_descriptions"]:
            parts.append("con " + " y ".join(state["own_descriptions"].values()))
        if ctx.color:
            parts.append(f"color {ctx.color}")
        return " ".join(parts)

    @staticmethod
    def _searched_types(ctx: RequestContext) -> list[str]:
        return [oracle.SEARCHED_GARMENT] + [g for g in ctx.sizes if g != oracle.SEARCHED_GARMENT]

    def _retrieve(self, state: dict, query: str) -> tuple[list[Context], list[Context], dict[str, float]]:
        """Top sheets per searched type, and every guide that covers a facet of the request."""
        ctx: RequestContext = state["context"]
        q = _tokens(query)
        semantic = {i: len(q & tokens) / len(q) for i, tokens in self._tokens_of.items()}

        sheets = []
        for garment in self._searched_types(ctx):
            of_type = [p for p in self.seed.products.values() if p["type"] == garment]
            of_type.sort(key=lambda p: -semantic[p["id"]])
            sheets += [
                Context(id=p["id"], kind="sheet", text=p["description"], score=round(semantic[p["id"]], 3))
                for p in of_type[:K_SHEETS_PER_TYPE]
            ]

        facets = [_tokens(EVENT_TEXT[ctx.event])] if ctx.event in EVENT_TEXT else []
        facets += [_tokens(description) for description in state["own_descriptions"].values()]
        if ctx.season:
            facets.append(_tokens(SEASON_WORD[ctx.season]))
        guide_ids = dict.fromkeys(i for facet in facets for i in self.seed.guides if facet <= self._tokens_of[i])
        guides = [
            Context(id=i, kind="guide", text=self.seed.guides[i]["text"], score=round(semantic[i], 3))
            for i in guide_ids
        ]
        return sheets, guides, semantic

    def _check_stock(self, sku: str, size) -> ToolCall:
        """The stock tool: (sku, size) -> (stock, price), read from the structured base."""
        result = {"stock": self.seed.stock(sku, size), "price": self.seed.products[sku]["price"]}
        return ToolCall(name=STOCK_TOOL, arguments={"sku": sku, "size": size}, result=result)

    def _score(self, product: dict, ctx: dict, user: Optional[dict], semantic: float) -> Candidate:
        """Score a product as a ``Candidate``.

        The profile color counts only when the request names no color: what the user says in
        the chat overrides the profile color.
        """
        violations = oracle.violated_constraints(product, ctx)
        context = 1 - len(violations) / len(CONSTRAINTS)
        popularity = self.seed.popularity.get(product["id"], 0) / self._max_units_sold

        profile = None
        if user is not None:
            lowest, highest = user["price_range"]
            parts = [1.0 if lowest <= product["price"] <= highest else 0.0]
            if not ctx.get("color"):
                parts.append(1.0 if product["color_name"] in user["colors"] else 0.0)
            profile = sum(parts) / len(parts)

        weights = WEIGHTS_WITH_HISTORY if user is not None else WEIGHTS_NEW_USER
        hybrid = (
            weights["context"] * context + weights["profile"] * (profile or 0.0) + weights["popularity"] * popularity
        )
        return Candidate(
            id=product["id"], viable=not violations, violations=violations,
            semantic_score=round(semantic, 3), context_score=round(context, 3),
            profile_score=None if profile is None else round(profile, 3), hybrid_score=round(hybrid, 3),
        )

    def _rank(self, candidates: list[Candidate]) -> Rankings:
        """Three orders of the searched garment's candidates.

        Hard constraints filter, the rest orders (ADR-0005): the hybrid order
        puts every viable candidate before any non-viable one.
        """
        searched = [c for c in candidates if self.seed.products[c.id]["type"] == oracle.SEARCHED_GARMENT]
        semantic = sorted(searched, key=lambda c: -c.semantic_score)
        return Rankings(
            semantic=[c.id for c in semantic],
            context=[c.id for c in sorted(semantic, key=lambda c: -c.context_score)],
            hybrid=[c.id for c in sorted(semantic, key=lambda c: (not c.viable, -c.hybrid_score))],
        )

    def _choose(self, candidates: list[Candidate], rankings: Rankings, ctx: dict) -> list[dict]:
        """First combination within budget: best hybrid garment, then the most similar complements."""
        by_id = {c.id: c for c in candidates}
        searched = [self.seed.products[i] for i in rankings.hybrid if by_id[i].viable]
        complements = []
        for garment in oracle.requested_types(ctx):
            if garment == oracle.SEARCHED_GARMENT:
                continue
            of_type = [c for c in candidates if c.viable and self.seed.products[c.id]["type"] == garment]
            of_type.sort(key=lambda c: -c.semantic_score)
            complements.append([self.seed.products[c.id] for c in of_type])

        budget = ctx.get("budget")
        for combo in itertools.product(searched, *complements):
            if budget is None or sum(p["price"] for p in combo) <= budget:
                return list(combo)
        return []

    def _recommendation_text(self, state: dict, turn: Turn, chosen: list[dict], guides: list[Context]) -> str:
        ctx: RequestContext = state["context"]
        described = [f"{p['id']} ({p['name']}, talle {ctx.sizes[p['type']]}, {_money(p['price'])})" for p in chosen]
        parts = [f"Del catálogo te propongo {' con '.join(described)}: total {_money(turn.recommendation.total)}."]
        if state["own_descriptions"]:
            parts.append(f"Combina con lo que ya tenés: {' y '.join(state['own_descriptions'].values())}.")
        closest = turn.rankings.semantic[0]
        if closest != chosen[0]["id"]:
            violations = next(c.violations for c in turn.candidates if c.id == closest)
            if violations:
                reasons = " y ".join(CONSTRAINT_NAME[v] for v in violations)
                parts.append(f"El más parecido a tu pedido, {closest}, queda afuera por {reasons}.")
        parts += [f"{g.text} ({g.id})" for g in guides]
        return " ".join(parts)

    def _no_combination_text(self, products: list[dict], ctx: dict) -> tuple[str, str]:
        """The blocking constraint to name and the question, grounded on the checked products."""
        checked = replace(self.seed, products={p["id"]: p for p in products})
        blocking = oracle.blocking_constraints(checked, ctx)
        if blocking:
            blocked_by = min(blocking, key=NEGOTIABILITY.index)
        else:
            violated = [v for p in products for v in oracle.violated_constraints(p, ctx)]
            blocked_by = max(CONSTRAINTS, key=violated.count)

        text = f"No hay una combinación que cumpla todo a la vez. Lo que bloquea es {CONSTRAINT_NAME[blocked_by]}"
        options = oracle.viable_combinations(checked, ctx, frozenset({blocked_by}))
        if options:
            prices = [sum(self.seed.products[i]["price"] for i in combo) for combo in options]
            ids = ", ".join(sorted({i for combo in options for i in combo}))
            text += f": sin esa condición hay {len(options)} opción(es) desde {_money(min(prices))} ({ids})"
            if blocked_by == "budget":
                text += f", y tu máximo es {_money(ctx['budget'])}"
        return blocked_by, text + ". ¿Qué cambio aceptarías?"

    @staticmethod
    def _close(state: dict, turn: Turn, clock: _Clock, decision: str, reply: str,
               missing: Optional[list[str]] = None) -> tuple[dict, Turn]:
        if not any(s.name == "generate_response" for s in clock.stages):
            with clock.stage("generate_response"):
                pass
        turn.decision, turn.response = decision, reply
        turn.missing = missing or []
        turn.stages = clock.stages
        turn.total_duration_ms = clock.total_ms()
        return state, turn


assistant = MockAssistant()
