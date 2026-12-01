"""The turn as a LangGraph ``StateGraph``: six canonical stages and the decisions between them.

    understand_request ──(no event yet)────────────────────────────┐
            │                                                      │
        retrieval ──(event not covered: no_evidence)───────────────┤
            │      ──(garment not in catalog: no_evidence)─────────┤
            │      ──(jacket size missing: clarify)────────────────┤
         profile                                                    │
            │                                                      ▼
          stock ──► ranking ──(recommend | ask_change | no_evidence)──► generate_response ──► END

The conditional edges are where the agent decides (``docs/CONTRACT.md``,
Decisión; precedence of ADR-0005: ``no_evidence`` > ``clarify`` >
``ask_change`` > ``recommend``). Each node is timed and recorded as a
``Stage``, so the trace shows which stages a decision ran.

The conversation itself (the accumulated context) lives in the contract's
opaque state, handed in and out of ``run_turn``: the graph runs one turn.
"""
from __future__ import annotations

import re
import time
from typing import Any, Callable, Optional, TypedDict

from langgraph.graph import END, START, StateGraph

from eval.contract import STOCK_TOOL, Product, Recommendation, Stage, ToolCall, Turn
from src.agent import replies, rules
from src.agent.ranking import Item, Preferences, combinations, rank, requested_types, violations
from src.agent.understanding import Understanding, understand
from src.infra.manifest import StorageMismatchError, rebuild_hint
from src.infra.stock_db import UnknownProductError
from src.rag.generator import extract_citations, unsupported_claims
from src.rag.prompt import describe_product


SKU = r"\b[A-Z]{2,}-\d+\b"
"""A product id as users type it ("SAC-0451"), matched against upper-cased text."""


class TurnState(TypedDict, total=False):
    message: str
    conversation: dict
    """The contract state of the conversation, accumulated across turns."""
    turn: Turn
    """The trace being built."""
    started: float
    """``perf_counter`` at the start of the turn."""
    decision: Optional[str]
    missing: list
    understanding: Any
    """An ``understanding.Understanding``."""
    retrieval: Any
    """A ``rag.retriever.Retrieval``."""
    user: Optional[dict]
    items: list
    """A list of ``ranking.Item``."""
    ranked: Any
    """A ``ranking.RankingResult``."""
    usage: dict
    details: dict
    """Extra information for the UI (not part of the contract)."""


def timed(name: str, node: Callable[[TurnState], dict]) -> Callable[[TurnState], dict]:
    """Wrap a node so its duration is recorded as the canonical stage ``name``."""

    def run(state: TurnState) -> dict:
        start = time.perf_counter()
        update = node(state)
        end = time.perf_counter()
        state["turn"].stages.append(
            Stage(name=name, duration_ms=(end - start) * 1000, start_ms=(start - state["started"]) * 1000)
        )
        return update

    return run


class TurnGraph:
    """Builds and runs the graph for one assistant (its tools are the assistant's)."""

    def __init__(self, assistant: Any) -> None:
        self.a = assistant
        graph = StateGraph(TurnState)
        graph.add_node("understand_request", timed("understand_request", self.understand_request))
        graph.add_node("retrieval", timed("retrieval", self.retrieval))
        graph.add_node("profile", timed("profile", self.profile))
        graph.add_node("stock", timed("stock", self.stock))
        graph.add_node("ranking", timed("ranking", self.ranking))
        graph.add_node("generate_response", timed("generate_response", self.generate_response))

        graph.add_edge(START, "understand_request")
        graph.add_conditional_edges(
            "understand_request", self.after_understanding,
            {"retrieval": "retrieval", "generate_response": "generate_response"},
        )
        graph.add_conditional_edges(
            "retrieval", self.after_retrieval,
            {"profile": "profile", "generate_response": "generate_response"},
        )
        graph.add_edge("profile", "stock")
        graph.add_edge("stock", "ranking")
        graph.add_edge("ranking", "generate_response")
        graph.add_edge("generate_response", END)
        self.compiled = graph.compile()

    def run(self, conversation: dict, message: str, turn: Turn) -> TurnState:
        state: TurnState = {
            "message": message, "conversation": conversation, "turn": turn, "started": time.perf_counter(),
            "decision": None, "missing": [], "usage": {}, "details": {},
        }
        return self.compiled.invoke(state)

    @staticmethod
    def after_understanding(state: TurnState) -> str:
        return "generate_response" if state["decision"] == "clarify" else "retrieval"

    @staticmethod
    def after_retrieval(state: TurnState) -> str:
        return "generate_response" if state["decision"] in ("no_evidence", "clarify") else "profile"

    def understand_request(self, state: TurnState) -> dict:
        """Read the message over the conversation, and the products it chooses.

        ``understand`` takes every color as the jacket's. When the turn is about another garment
        ("¿Qué camisas tenés en azul?"), the color is that garment's: the jacket keeps the color
        and the rejections it had, plus any rejection this message adds.
        """
        conversation = state["conversation"]
        result = understand(
            state["message"],
            conversation["context"],
            conversation["own_descriptions"],
            conversation["event_text"],
            conversation["wedding_pending"],
            llm_reader=self.a.llm_reader,
            last_reply=conversation.get("last_reply", ""),
            excluded_colors=conversation.get("excluded_colors", []),
            optional_shirt=conversation.get("optional_shirt", False),
            wants_shirt=conversation.get("wants_shirt", False),
            pending=conversation.get("pending", []),
            wanted=conversation.get("wanted", {}),
        )
        focus, locked = self.selection(state, result)
        scoped_colors = dict(conversation.get("scoped_colors", {}))
        explicit_focus = rules.option_focus(state["message"])
        if focus and focus != next(iter(requested_types(conversation["context"])), None):
            color = rules.option_color(state["message"], focus, bool(explicit_focus))
            if color:
                scoped_colors[focus] = color
                result.context.color = conversation["context"].color
                rejected = conversation.get("excluded_colors", [])
                result.excluded_colors = [*rejected, *(c for c in result.excluded_colors if c not in rejected)]
            elif rules.wants_light_colors(state["message"]):
                scoped_colors.pop(focus, None)
                result.context.color = conversation["context"].color
        scoped_colors = {garment: color for garment, color in scoped_colors.items()
                         if result.wanted.get(garment) or (garment == "shirt" and result.wants_shirt)}
        state["turn"].context = result.context
        usage = dict(state["usage"])
        if self.a.llm_reader is not None:
            usage["llm_calls"] = usage.get("llm_calls", 0) + 1
            if result.llm_error:
                usage["llm_errors"] = usage.get("llm_errors", 0) + 1
            for key, value in result.llm_usage.items():
                usage[key] = usage.get(key, 0) + value
        details = {**state["details"], "understood_from": result.sources, "llm_error": result.llm_error,
                   "excluded_colors": result.excluded_colors, "optional_shirt": result.optional_shirt,
                   "option_focus": focus, "locked_products": locked, "scoped_colors": scoped_colors}
        update: dict = {"understanding": result, "usage": usage, "details": details}
        if result.context.event is None:
            update["decision"] = "clarify"
            update["missing"] = self.missing_slots(result.context, result.wants_shirt, result.wanted)
        return update

    def selection(self, state: TurnState, understanding: Understanding) -> tuple[Optional[str], dict]:
        """The garment in focus and the products the user fixed, among those offered last turn.

        The user chooses with a SKU next to a choice verb ("me quedo con SAC-0451"), with an
        option number ("elijo la opción 2") or by naming the garment in a clause that chooses
        ("vamos con el saco mezcla lino negro"; ``rules.choice_clauses``). A clause that rejects,
        asks for another or asks a question chooses nothing, not even a SKU it names
        (``rules.declining_clauses``). A SKU the last reply named can be chosen by its code even when
        it showed no options (an ``ask_change``); option numbers and garment names resolve only
        against the options shown and the products already fixed, since a reply also names
        products it left out.
        A jacket in a rejected color is never fixed by naming the
        garment, and one fixed in an earlier turn is released when its color is rejected.
        """
        context = understanding.context
        conversation = state["conversation"]
        message = state["message"]
        text = rules.plain(message)
        explicit_focus = rules.option_focus(message)
        focus = explicit_focus or conversation.get("option_focus")
        locked = {garment: sku for garment, sku in conversation.get("locked_products", {}).items()
                  if garment in context.sizes and garment not in context.own_garments}
        if explicit_focus:
            locked.pop(explicit_focus, None)
        previous = conversation.get("last_options") or conversation.get("details", {}).get("options", [])
        products = {}
        offered = {item["id"] for combo in previous for item in combo} | set(locked.values())
        listed = set(re.findall(SKU, conversation.get("last_reply", "").upper()))
        for sku in offered | listed:
            try:
                products[sku] = self.a.stock_db.product(sku)
            except UnknownProductError:
                continue
        selects = re.search(rules.CHOICE, text)
        declined = set(re.findall(SKU, " ".join(rules.declining_clauses(message)).upper()))
        choices = []
        if selects or message.strip().upper() in products:
            choices = [sku for sku in re.findall(SKU, message.upper()) if sku not in declined]
        numbered = re.search(r"\b(?:me gusta|me quedo con|elijo|prefiero|quiero|vamos con)\s+(?:la\s+)?opcion\s+([1-9])\b", text)
        if not choices and numbered:
            index = int(numbered[1]) - 1
            if index < len(previous):
                choices = [item["id"] for item in previous[index]]
        primary = next(iter(requested_types(context)), None)
        rejected = [sku for sku in products
                    if products[sku]["type"] == primary and products[sku]["color_name"] in understanding.excluded_colors]
        locked = {garment: sku for garment, sku in locked.items() if sku not in rejected}
        if not choices:
            for clause in rules.choice_clauses(message):
                for garment, noun in rules.GARMENT_NOUNS:
                    if garment == explicit_focus or not re.search(noun, clause):
                        continue
                    candidates = [sku for sku in products
                                  if sku in offered and products[sku]["type"] == garment and sku not in rejected]
                    named = [sku for sku in candidates if rules.plain(products[sku]["name"]) in clause]
                    if len(named) == 1:
                        choices.extend(named)
                        continue
                    color = context.color if garment == primary else None
                    if color:
                        candidates = [sku for sku in candidates if products[sku]["color_name"] == color]
                    if not candidates:
                        continue
                    if len(candidates) == 1:
                        choices.extend(candidates)
        for sku in choices:
            if sku in products:
                garment = products[sku]["type"]
                if garment in context.sizes and (not numbered or garment != explicit_focus):
                    locked[garment] = sku
                    if garment == focus:
                        focus = explicit_focus if explicit_focus != garment else None
        return focus, locked

    @staticmethod
    def shopping_garments(context, wants_shirt: bool = False, wanted: Optional[dict] = None) -> list[str]:
        """The garments the user is buying (asked for or sized, and not their own), jacket first."""
        shopping = {garment for garment, requested in (wanted or {}).items() if requested}
        if wants_shirt:
            shopping.add("shirt")
        shopping.update(requested_types(context))
        shopping.difference_update(context.own_garments)
        return [garment for garment in ("jacket", "shirt", "trousers", "shoes") if garment in shopping]

    @staticmethod
    def missing_slots(context, wants_shirt: bool = False, wanted: Optional[dict] = None) -> list:
        """What to ask for: ``event``, then each missing size (jacket, shirt, trousers, shoes), then ``budget``.

        The contract's ``Turn.missing`` names slots; both sizes map to ``sizes``.
        """
        asks = [] if context.event is not None else ["event"]
        shopping = TurnGraph.shopping_garments(context, wants_shirt, wanted)
        if not shopping:
            asks.append("garment")
        for garment in shopping:
            if context.sizes.get(garment) is None:
                asks.append(f"{garment}_size")
        if any(a.endswith("_size") for a in asks) and context.budget is None:
            asks.append("budget")
        return asks

    def retrieval(self, state: TurnState) -> dict:
        """The sheets and guides for the request, and whether they are evidence for its event.

        When the embeddings miss an occasion that was recognized exactly (they place "cóctel"
        far from its own guide), a guide that names it is evidence: a lexical backup.
        A garment the user wants to buy that the catalog has no product of is not covered
        either. ``no_evidence`` takes precedence over ``clarify`` (ADR-0005), so its size is
        never asked.

        A product the user fixed that the query did not bring, and the guide of the lexical
        backup, enter scored against the turn's query, like every other source
        (docs/CONTRACT.md, ``Context.score``).
        """
        understanding = state["understanding"]
        context = understanding.context
        own = [understanding.own_descriptions[g] for g in context.own_garments if g in understanding.own_descriptions]
        event_text = understanding.event_text
        if context.event == "other":
            event_text = rules.OCCASION_PHRASE.get(rules.occasion_of(event_text), event_text)
        retrieval = self.a.retriever.retrieve(context, event_text, own)
        existing = {sheet.id for sheet in retrieval.sheets}
        for garment, sku in state["details"]["locked_products"].items():
            if sku not in existing:
                sheet = self.a.retriever.find(retrieval.query, sku, "sheet", product_type=garment)
                if sheet is not None:
                    retrieval.sheets.append(sheet)
        occasion = rules.occasion_of(understanding.event_text) if context.event == "other" else None
        if not retrieval.has_evidence and occasion in rules.OCCASION_PHRASE:
            pattern = dict(rules.OCCASION_PATTERNS)[occasion]
            named = [g for g in self.a.retriever.search(event_text, 50, kind="guide")
                     if re.search(pattern, rules.plain(g.text))]
            if named:
                retrieval.has_evidence = True
                retrieval.facet_guides["event"] = named[0]
                if named[0].id not in {g.id for g in retrieval.guides}:
                    guide = self.a.retriever.find(retrieval.query, named[0].id, "guide")
                    if guide is not None:
                        retrieval.guides.append(guide)
        turn = state["turn"]
        turn.retrieval_query = retrieval.query
        turn.retrieved_contexts = retrieval.contexts
        details = {
            **state["details"],
            "occasion": rules.occasion_of(understanding.event_text) if context.event == "other" else context.event,
            "event_score": retrieval.event_score,
            "evidence_threshold": self.a.retriever.evidence_threshold,
            "facet_guides": {facet: g.id for facet, g in retrieval.facet_guides.items()},
        }
        update: dict = {"retrieval": retrieval, "details": details}
        if not retrieval.has_evidence:
            update["decision"] = "no_evidence"
            return update
        shopping = self.shopping_garments(context, understanding.wants_shirt, understanding.wanted)
        unavailable = self.garments_not_in_catalog(shopping, retrieval.query)
        if unavailable:
            update["decision"] = "no_evidence"
            details["unavailable"] = unavailable
            return update
        asks = self.missing_slots(context, understanding.wants_shirt, understanding.wanted)
        if "garment" in asks or any(a.endswith("_size") for a in asks):
            update["decision"] = "clarify"
            update["missing"] = asks
        return update

    def garments_not_in_catalog(self, garments: list[str], query: str) -> list[str]:
        """The garments the catalog has no product of: a sheet search filtered to the garment finds none."""
        return [garment for garment in garments
                if not self.a.retriever.search(query, 1, kind="sheet", product_type=garment)]

    def profile(self, state: TurnState) -> dict:
        user_id = state["conversation"]["user_id"]
        user = self.a.profiles.get(user_id) if user_id else None
        details = {**state["details"], "profile": "history" if user else "popularity"}
        return {"user": user, "details": details}

    def stock(self, state: TurnState) -> dict:
        """The stock tool, once per retrieved product, in the user's size for its garment.

        An ``ask_change`` that offers other sizes adds one call per offered size, from
        ``change_options``.

        A sheet the stock base does not have raises ``StorageMismatchError`` instead of being
        skipped: the sheet comes from the index in this same turn, so a missing row means the
        index and the base were built from different data, which the start refuses and a
        silent skip would hide. ``selection`` skips instead, because its SKUs come from an
        earlier turn and the admin may have removed one since.
        """
        understanding = state["understanding"]
        context = understanding.context
        wanted = set(requested_types(context))
        occasion = state["details"]["occasion"]
        turn = state["turn"]
        items = []
        for sheet in state["retrieval"].sheets:
            try:
                facts = self.a.stock_db.product(sheet.id)
            except UnknownProductError as error:
                raise StorageMismatchError(
                    f"the RAG index holds {sheet.id} but the stock base does not: they were built from "
                    f"different data. {rebuild_hint(self.a.settings)}"
                ) from error
            if facts["type"] not in wanted:
                continue
            facts["fits_occasion"] = bool(occasion) and occasion in facts.get("occasions", [])
            size = context.sizes.get(facts["type"])
            result = self.a.stock_db.check_stock(sheet.id, size)
            turn.tool_calls.append(ToolCall(name=STOCK_TOOL, arguments={"sku": sheet.id, "size": size}, result=result))
            items.append(Item(facts=facts, size=size, stock=result["stock"], price=result["price"],
                              semantic=sheet.score or 0.0))
        return {"items": items}

    def ranking(self, state: TurnState) -> dict:
        understanding = state["understanding"]
        context = understanding.context
        prefs = Preferences(
            excluded_colors=tuple(understanding.excluded_colors),
            optional=("shirt",) if understanding.optional_shirt else (),
            shown=tuple(tuple(c) for c in state["conversation"].get("shown", [])),
            alternative=understanding.alternative,
            focus=state["details"]["option_focus"],
            locked=state["details"]["locked_products"],
            scoped_colors=state["details"]["scoped_colors"],
            previous_options=tuple(tuple(item["id"] for item in combo)
                                   for combo in state["conversation"].get("last_options", [])),
        )
        ranked = rank(state["items"], context, state.get("user"), self.a.popularity, prefs)
        turn = state["turn"]
        turn.candidates = ranked.candidates
        turn.rankings = ranked.rankings
        if ranked.unavailable:
            return {"ranked": ranked, "decision": "no_evidence",
                    "details": {**state["details"], "unavailable": ranked.unavailable}}
        return {"ranked": ranked, "decision": "recommend" if ranked.chosen else "ask_change"}

    def generate_response(self, state: TurnState) -> dict:
        turn = state["turn"]
        decision = state["decision"]
        understanding = state["understanding"]
        context = understanding.context
        usage = dict(state["usage"])
        details = dict(state["details"])

        if decision == "clarify":
            asks = list(state["missing"])
            turn.missing = list(dict.fromkeys("sizes" if a.endswith("_size") or a == "garment" else a for a in asks))
            turn.response = replies.clarify(asks, understanding.wedding_pending)
            details["pending"] = asks
        elif decision == "no_evidence":
            unavailable = details.get("unavailable")
            if unavailable:
                shopping = self.shopping_garments(context, understanding.wants_shirt, understanding.wanted)
                turn.response = replies.not_in_catalog(unavailable, [g for g in shopping if g not in unavailable])
            else:
                turn.response = replies.no_evidence(understanding.event_text)
        elif decision == "ask_change":
            ranked = state["ranked"]
            turn.recommendation = Recommendation(
                products=[], own_garments=list(context.own_garments), total=0, viable=False,
                blocked_by=ranked.blocked_by,
            )
            turn.response = replies.ask_change(ranked.blocked_by, context, ranked.relaxed_options, len(state["items"]),
                                               ranked.also_blocking)
            hint, pending = self.change_options(state)
            if hint:
                turn.response = replies.ask_change_lead(ranked.blocked_by, ranked.also_blocking, len(state["items"])) \
                    + " " + hint
            details["pending"] = pending
        else:
            turn.response, turn.citations = self.recommend(state, usage, details)
            chosen = state["ranked"].chosen
            products = [Product(id=i.id, size=i.size, stock=i.stock, price=i.price) for i in chosen]
            turn.recommendation = Recommendation(
                products=products, own_garments=list(context.own_garments),
                total=sum(p.price for p in products), viable=True, blocked_by=None,
            )
            if details["locked_products"]:
                locked_ids = ", ".join(details["locked_products"].values())
                turn.response = f"Mantengo tu selección: {locked_ids}.\n\n{turn.response}"
            details["products"] = {i.id: i.facts for combo in state["ranked"].options for i in combo}
            details["shown"] = [[i.id for i in combo] for combo in state["ranked"].options]
            details["options"] = [
                [{"id": i.id, "name": i.facts["name"], "size": i.size, "stock": i.stock, "price": i.price,
                  "image": i.facts.get("image", "")} for i in combo]
                for combo in state["ranked"].options
            ]
        turn.decision = decision
        turn.usage = usage
        return {"usage": usage, "details": details}

    def change_options(self, state: TurnState) -> tuple[str, list]:
        """Concrete ways out of an ``ask_change``: other sizes in stock, or what fits the budget.

        Returns the text to offer and the question left pending, so a short reply
        ("M", "52", "250 mil") is read as its answer in the next turn. Other sizes are offered
        only for a garment the user's size blocks. Every product-size pair offered is backed by
        a ``check_stock`` call in the turn (``sizes_in_stock``), and only the products written
        (four at most) are checked.
        """
        ranked, items = state["ranked"], state["items"]
        context = state["understanding"].context
        blocked = [ranked.blocked_by, *ranked.also_blocking]
        excluded = tuple(state["understanding"].excluded_colors)
        scoped_colors = state["details"]["scoped_colors"]
        locked = state["details"]["locked_products"]
        parts: list[str] = []
        pending: list[str] = []

        if "size" in blocked:
            for garment in requested_types(context):
                fitting = [i for i in items if i.type == garment
                           and i.id == locked.get(garment, i.id)
                           and violations(i, context, frozenset({"size", "budget"}), excluded, scoped_colors) == []]
                if not fitting or any(i.stock > 0 for i in fitting):
                    continue
                offers = []
                for item in sorted(fitting, key=lambda i: i.price):
                    in_stock = self.sizes_in_stock(state["turn"], item.id)
                    if in_stock:
                        price = next(iter(in_stock.values()))["price"]
                        offers.append(f"{item.id} ({item.facts['name']}, {replies.money(price)}) "
                                      f"en talle {', '.join(in_stock)}")
                    if len(offers) == 4:
                        break
                name = replies.GARMENT_NAME.get(garment, garment)
                size = context.sizes.get(garment)
                if offers:
                    parts.append(f"De {name} apto no hay talle {size}; sí hay: " + "; ".join(offers) + ".")
                else:
                    parts.append(f"No hay {name} apto en ningún talle.")
                pending.append(f"{garment}_size")
            if pending:
                parts.append("¿Te sirve otro talle?")

        if "budget" in blocked and context.budget is not None:
            garments = requested_types(context)
            if garments == ["jacket", "shirt"] and not state["details"]["locked_products"]:
                alone = combinations(items, ranked.rankings.hybrid, context, excluded_colors=excluded,
                                     garments=["jacket"])
                if alone:
                    jacket = alone[0][0]
                    parts.append(f"Sin la camisa, el saco {jacket.id} ({jacket.facts['name']}) entra: "
                                 f"{replies.money(jacket.price)}.")
            cheapest = sorted(ranked.relaxed_options, key=lambda combo: sum(i.price for i in combo))[:3]
            if cheapest and "size" not in blocked:
                listed = "; ".join(" + ".join(i.id for i in combo) + f" = {replies.money(sum(i.price for i in combo))}"
                                   for combo in cheapest)
                parts.append(f"Las más económicas que cumplen lo demás: {listed}.")
            parts.append("¿Podés subir el presupuesto o preferís sacar algo?")
            pending.append("budget")
        return " ".join(parts), pending

    def sizes_in_stock(self, turn: Turn, sku: str) -> dict[str, dict[str, int]]:
        """The sizes of ``sku`` with units, each confirmed by the stock tool: ``{"48": {"stock": 1, "price": …}}``.

        ``StockDB.sizes`` only finds the sizes. Each one is asked to ``check_stock`` and the call
        is recorded in ``turn.tool_calls``, so every size the reply offers is in the turn's
        evidence. A size the tool reports with no units is recorded but left out. The calls run
        inside ``generate_response``, so their time counts there, not in ``stock``.
        """
        confirmed = {}
        for size in sorted(self.a.stock_db.sizes(sku), key=lambda s: (len(s), s)):
            result = self.a.stock_db.check_stock(sku, size)
            turn.tool_calls.append(ToolCall(name=STOCK_TOOL, arguments={"sku": sku, "size": size}, result=result))
            if result["stock"] > 0:
                confirmed[size] = result
        return confirmed

    def recommend(self, state: TurnState, usage: dict, details: dict) -> tuple[str, list]:
        """The verifiable reply: products from the base, explanation from the LLM (or a template).

        A failed LLM call never breaks the turn: the template still answers. The template also
        answers when the explanation names a ``$`` amount or an id the turn did not verify (the
        chosen products' prices, the total, the budget, the retrieved sources), since it would
        contradict the list above it; that is counted in ``usage["explanations_rejected"]``. The
        model's text is used only once the check passes. The citations are
        the sources that back the answer: the guides of the request's facets, the sheets of the
        products offered and whatever else the explanation cites. A product mentioned only
        because it was excluded is not a source of the answer.
        """
        understanding = state["understanding"]
        context = understanding.context
        retrieval = state["retrieval"]
        ranked = state["ranked"]
        chosen = ranked.chosen
        guides = retrieval.grounding_guides
        chosen_ids = {i.id for i in chosen}
        sheets = [s for s in retrieval.sheets if s.id in chosen_ids]

        explanation = ""
        if self.a.generator is not None:
            facts = [describe_product(i.id, i.facts["name"], i.size, i.stock, i.price) for i in chosen]
            question = replies.explanation_request(state["message"], chosen, context, understanding.own_descriptions)
            try:
                answer = self.a.generator.answer_with_context(question, guides + sheets, facts)
                usage["llm_calls"] = usage.get("llm_calls", 0) + 1
                for key in ("input_tokens", "output_tokens", "retries"):
                    usage[key] = usage.get(key, 0) + answer.usage.get(key, 0)
                total = sum(i.price for i in chosen)
                amounts = [total] if context.budget is None else [total, context.budget]
                claims = unsupported_claims(answer.text, facts, retrieval.contexts, amounts)
                if claims:
                    usage["explanations_rejected"] = usage.get("explanations_rejected", 0) + 1
                    details["unsupported_claims"] = claims
                else:
                    explanation = answer.text
            except Exception as exc:
                usage["llm_errors"] = usage.get("llm_errors", 0) + 1
                details["llm_error"] = f"{type(exc).__name__}: {exc}"[:300]
        if not explanation:
            explanation = replies.offline_explanation(chosen, context, guides)

        excluded = None
        closest = ranked.rankings.semantic[0] if ranked.rankings.semantic else None
        if closest and closest != chosen[0].id:
            candidate = next(c for c in ranked.candidates if c.id == closest)
            if candidate.violations:
                item = next(i for i in state["items"] if i.id == closest)
                excluded = (item, candidate.violations)

        sources = guides + sheets
        response = replies.recommendation(chosen, context, understanding.own_descriptions, explanation, sources,
                                          excluded, dropped=ranked.dropped, repeated=ranked.repeated,
                                          alternative=understanding.alternative)
        more = replies.other_options(ranked.options[1:], context)
        if more:
            response += "\n\n" + more
        cited = [c.id for c in sources]
        cited += [c for c in extract_citations(explanation, retrieval.contexts) if c not in cited]
        return response, cited
