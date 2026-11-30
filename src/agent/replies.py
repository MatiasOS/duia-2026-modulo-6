"""The assistant's replies (Spanish: they are addressed to the user).

The parts a user must be able to verify are written here, deterministically,
from the stock tool and the base: the product ids, sizes, stock and prices, the
total and the sources. The model cannot change them.

With the LLM on, two parts may come from a model. The description of the user's
own garments may be the reader's (``understanding``). The explanation of *why* the
set fits is the generator's (``Generator``); an offline template writes it when
there is no LLM. The explanation is checked after it is written
(``TurnGraph.recommend`` with ``generator.unsupported_claims``): when it names a
``$`` amount or an id the turn did not verify, the template answers instead. The
check sees only those two; ``unsupported_claims`` names what it misses.
"""
from __future__ import annotations

from typing import Optional, Sequence

from eval.contract import Context, RequestContext
from src.agent.ranking import Item
from src.rag.prompt import money

EVENT_NAME = {"night_wedding": "un casamiento de noche"}
SEASON_NAME = {"summer": "verano", "winter": "invierno"}
GARMENT_NAME = {"jacket": "saco", "shirt": "camisa", "trousers": "pantalón", "shoes": "zapatos"}
GARMENT_PLURAL = {"jacket": "sacos", "shirt": "camisas", "trousers": "pantalones", "shoes": "zapatos"}
GARMENT_WITH_ARTICLE = {"jacket": "el saco", "shirt": "la camisa", "trousers": "el pantalón", "shoes": "los zapatos"}
CONSTRAINT_NAME = {
    "size": "el talle (no hay stock en tu talle)",
    "budget": "el presupuesto",
    "color": "el color",
    "occasion": "la ocasión",
    "season": "la temporada",
}
CHANGE_QUESTION = {
    "budget": "¿Podés subir el presupuesto?",
    "color": "¿Aceptarías otro color?",
    "season": "¿Aceptarías una tela de otra temporada?",
    "size": "¿Querés que busque en otro talle?",
    "occasion": "¿Aceptarías una prenda menos formal para el evento?",
}
QUESTION_BY_SLOT = {
    "event": "para qué evento es (y si es de día o de noche)",
    "sizes": "qué talle de saco usás",
    "garment": "qué prenda querés buscar (saco, camisa, pantalón o calzado)",
    "jacket_size": "qué talle de saco usás (por ejemplo, 50)",
    "shirt_size": "qué talle de camisa usás (XS, S, M, L, XL o XXL)",
    "trousers_size": "qué talle de pantalón usás (por ejemplo, 44)",
    "shoes_size": "qué número de calzado usás (por ejemplo, 42)",
    "budget": "cuánto querés gastar como máximo",
}


def describe_violation(constraint: str, item: Item, ctx: RequestContext) -> str:
    """Why ``item`` breaks ``constraint``, as a clause of the reply.

    A color breaks the request when it is not the one asked (``ctx.color``) or when the user
    rejected it; without a color asked, it was rejected.
    """
    if constraint == "size":
        return f"no hay stock en talle {ctx.sizes.get(item.type)}"
    if constraint == "budget":
        return f"cuesta {money(item.price)}, más que tu presupuesto"
    if constraint == "color":
        if ctx.color:
            return f"es {item.facts['color_name']}, no {ctx.color}"
        return f"es {item.facts['color_name']}, un color que descartaste"
    if constraint == "occasion":
        return "no es apto para la ocasión"
    if constraint == "season":
        return f"es de {SEASON_NAME.get(item.facts['season'], item.facts['season'])}"
    return constraint


WEDDING_TIME_QUESTION = "¿El casamiento es de día o de noche? Con eso busco las prendas adecuadas."
"""The default; editable from the admin page (src/admin/settings.py)."""
NO_EVIDENCE_TEMPLATE = (
    "No encontré guías de estilo que cubran ese evento{event}, así que no tengo evidencia "
    "suficiente para fundamentar una recomendación. ¿Me contás qué nivel de formalidad "
    "tiene o a qué evento se parece (por ejemplo, un casamiento de noche)?"
)
"""The default; editable from the admin page (src/admin/settings.py)."""


def clarify(missing: Sequence[str], wedding_pending: bool = False) -> str:
    asks_wedding_time = wedding_pending and "event" in missing
    parts = [QUESTION_BY_SLOT[slot] for slot in missing
             if slot in QUESTION_BY_SLOT and (slot != "event" or not asks_wedding_time)]
    if asks_wedding_time and not parts:
        return WEDDING_TIME_QUESTION
    questions = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " y " + parts[-1]
    other_questions = f"Para buscarte opciones necesito saber {questions}. ¿Me lo contás?"
    return f"{WEDDING_TIME_QUESTION}\n\n{other_questions}" if asks_wedding_time else other_questions


def no_evidence(event_text: str) -> str:
    event = f" «{event_text}»" if event_text else ""
    return NO_EVIDENCE_TEMPLATE.replace("{event}", event)


def not_in_catalog(missing: Sequence[str], rest: Sequence[str]) -> str:
    """The reply when the catalog has no product of a garment the user wants to buy.

    ``missing`` are those garments; ``rest`` the other garments the user is shopping for. The
    reply offers to go on with the rest; the conversation forgets the missing garments
    (``OutfitAssistant.forget_garments``), so any answer goes on without them.
    """
    text = f"El catálogo no tiene {' ni '.join(GARMENT_PLURAL.get(g, g) for g in missing)}."
    if not rest:
        return f"{text} ¿Querés que busque otra prenda?"
    return f"{text} ¿Seguimos solo con {' y '.join(GARMENT_WITH_ARTICLE.get(g, g) for g in rest)}?"


def ask_change(blocked_by: str, ctx: RequestContext, options: Sequence[tuple[Item, ...]],
               checked: int, also_blocking: Sequence[str] = ()) -> str:
    blocking = " y ".join(CONSTRAINT_NAME[c] for c in [blocked_by, *also_blocking])
    text = (
        f"Revisé el stock de {checked} productos y no hay una combinación que cumpla todo a la vez. "
        f"Lo que bloquea es {blocking}"
    )
    if options:
        totals = sorted(sum(i.price for i in combo) for combo in options)
        ids = sorted({i.id for combo in options for i in combo})
        text += f": sin esa condición habría {len(options)} opción(es) desde {money(totals[0])} ({', '.join(ids)})"
        if blocked_by == "budget" and ctx.budget is not None:
            text += f", y tu máximo es {money(ctx.budget)}"
    return f"{text}. {CHANGE_QUESTION[blocked_by]} ¿Qué cambio aceptarías?"


def ask_change_lead(blocked_by: str, also_blocking: Sequence[str], checked: int) -> str:
    """The first sentence of an ``ask_change`` when concrete options follow it."""
    blocking = " y ".join(CONSTRAINT_NAME[c] for c in [blocked_by, *also_blocking])
    return (f"Revisé el stock de {checked} productos y no hay una combinación que cumpla todo a la vez. "
            f"Lo que bloquea es {blocking}.")


def product_lines(chosen: Sequence[Item]) -> list[str]:
    return [
        f"- **{i.id}** · {i.facts['name']} · talle {i.size} · {money(i.price)} ({i.stock} en stock)"
        for i in chosen
    ]


def recommendation(
    chosen: Sequence[Item],
    ctx: RequestContext,
    own_descriptions: dict,
    explanation: str,
    sources: Sequence[Context],
    excluded: Optional[tuple[Item, list[str]]] = None,
    dropped: Sequence[str] = (),
    repeated: bool = False,
    alternative: bool = False,
) -> str:
    """The reply for a recommendation, in Markdown.

    The product list is one block; every other line is its own paragraph, so nothing after the
    list is read as a continuation of its last item.
    """
    total = sum(i.price for i in chosen)
    blocks = []
    if repeated:
        blocks.append("No encontré otra combinación que cumpla todo; esta sigue siendo la opción disponible.")
    elif alternative:
        blocks.append("Te muestro otra opción:")
    blocks.append("\n".join(["**Del catálogo** (verificado contra el stock):"] + product_lines(chosen)))
    budget = f" · tu presupuesto: {money(ctx.budget)}" if ctx.budget is not None else ""
    blocks.append(f"**Total: {money(total)}**{budget}")
    if dropped:
        names = " y ".join(GARMENT_NAME.get(g, g) for g in dropped)
        blocks.append(f"No alcanzó para sumar {names} dentro del presupuesto, así que la dejé afuera.")
    if own_descriptions:
        own = ", ".join(own_descriptions[g] for g in ctx.own_garments if g in own_descriptions)
        blocks.append(f"**Lo que ya tenés** (no se compra): {own}")
    if excluded is not None:
        item, broken = excluded
        reasons = " y ".join(describe_violation(c, item, ctx) for c in broken)
        blocks.append(f"El más parecido a tu pedido, {item.id} ({item.facts['name']}), queda afuera: {reasons}.")
    blocks.append(f"**Por qué combina:** {explanation}")
    if sources:
        blocks.append("Fuentes: " + ", ".join(s.id for s in sources))
    return "\n\n".join(blocks)


def other_options(options: Sequence[Sequence[Item]], ctx: RequestContext) -> str:
    """The alternatives after the recommendation: one line per combination, with its total."""
    if not options:
        return ""
    lines = ["**Otras opciones** (también verificadas):"]
    for number, combo in enumerate(options, start=2):
        parts = " + ".join(f"**{i.id}** {i.facts['name']} (talle {i.size}, {money(i.price)})" for i in combo)
        lines.append(f"- Opción {number}: {parts} · total {money(sum(i.price for i in combo))}")
    return "\n".join(lines)


def offline_explanation(chosen: Sequence[Item], ctx: RequestContext, guides: Sequence[Context]) -> str:
    """The explanation without an LLM: the facts that make the set fit, and the guides that say so."""
    main = chosen[0]
    reasons = [f"talle {main.size} en stock"]
    if ctx.budget is not None:
        reasons.append("entra en tu presupuesto")
    if ctx.season:
        reasons.append(f"es de {SEASON_NAME[ctx.season]}")
    if ctx.event in EVENT_NAME:
        reasons.append(f"es apto para {EVENT_NAME[ctx.event]}")
    if ctx.color:
        reasons.append(f"es {ctx.color} como pediste")
    text = f"{main.facts['name']}: {', '.join(reasons)}."
    if guides:
        text += " " + " ".join(f"{g.text} ({g.id})" for g in guides)
    return text


def explanation_request(message: str, chosen: Sequence[Item], ctx: RequestContext, own_descriptions: dict) -> str:
    """The question handed to the generator: why this set fits this request (English prompt, Spanish answer)."""
    products = ", ".join(f"{i.id} ({i.facts['name']})" for i in chosen)
    own = ", ".join(own_descriptions.values()) or "nothing declared"
    event = EVENT_NAME.get(ctx.event or "", "the event")
    return (
        f"Customer's last message: {message}\n"
        f"The store already selected and verified this set: {products}. "
        f"The customer already owns: {own}. Event: {event}"
        + (f", season: {SEASON_NAME[ctx.season]}" if ctx.season else "")
        + (f", requested color: {ctx.color}" if ctx.color else "")
        + ". In two or three sentences explain why the set fits the event, the season and what the customer "
        "owns, citing the guides. Do not list prices or stock: they are shown separately."
    )
