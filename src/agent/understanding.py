"""``understand_request``: from a message to the accumulated ``RequestContext``.

Two readers look at every message:

* ``rules.read`` — deterministic patterns. Exact on formats, blind to paraphrase.
* ``LLMReader`` — the agent model (Groq, through LangChain's structured output)
  fills a typed schema. It understands paraphrase ("doscientos mil", "boda por
  la noche") but can infer what the user never said ("playa" -> summer).

``validate`` checks each reading before it reaches the context: values outside
the closed vocabularies are dropped, every slot must be said in the message,
and sizes must look like sizes. ``combine`` then merges both slot by slot, and a
pattern match wins over the model on the formats patterns read exactly. What the
user said in an earlier turn stays unless a new message changes it (the context
is accumulated, as the contract asks).
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Optional

from eval.contract import RequestContext
from src.agent import rules

JACKET_SIZES = range(40, 62, 2)
SHIRT_SIZES = frozenset(rules.SHIRT_SIZES)

EXTRACTION_PROMPT = """You read one message of a customer of a menswear store who wants an outfit for an event.
Extract ONLY what THIS message states explicitly. Leave a field null when the message does not say it.
Do not infer: a beach does not imply a season, a wedding without a time of day is not a night wedding.

Fields:
- event: "night_wedding" for a wedding (casamiento, boda) at night; "other" for any other event; null if none.
- event_text: for event "other", the user's own words for the event (in Spanish, as written).
- season: "summer" or "winter" only when the message names the season or a month
  (Southern Hemisphere: December-February is summer, June-August is winter).
- jacket_size: the jacket size as an integer (e.g. 50), only if stated.
- trousers_size: the trousers size as an integer (e.g. 44), only if stated.
- shoe_size: the shoe size as an integer (e.g. 42), only if stated ("calzo 42").
- buy: garments the customer wants to BUY: jacket, shirt, trousers or shoes. A jacket is optional.
  Garments they already have ("mi pantalón", "mis zapatos") go in own_garments, not here.
- shirt_size: the shirt size as a letter (XS, S, M, L, XL or XXL), only if stated.
- budget: the maximum total to spend, as an integer in pesos ("$280.000" -> 280000, "300 mil" -> 300000).
- color: the color the customer asks for the jacket, as one of: {colors}. Ignore colors they reject.
- own_garments: garments the customer already has, each with type (trousers, shoes, shirt, jacket)
  and a short Spanish description in their words ("pantalón negro de vestir").
- excluded_colors: jacket colors the customer rejects ("que no sea azul" -> ["azul"]), from: {colors}.
- optional_shirt: true when the shirt is only wanted if the budget allows it ("si alcanza una camisa").
- alternative: true when the customer asks for another option or combination than the one shown.
- wants_shirt: true when the customer wants to buy a shirt, false when they drop it, null if not said.
Jackets are sized by number (46-56) and shirts by letter (XS, S, M, L, XL, XXL): a letter size is the shirt's.
If the last assistant message asked for a size or the budget, a short reply ("m", "50", "300 mil") answers it.

Context understood in earlier turns (for reference only; do not repeat it unless the message changes it):
{context}

Last assistant message (the customer may be answering it):
{last_reply}
"""


@dataclass
class Understanding:
    """The result of the stage: the new context plus what the retriever needs."""

    context: RequestContext
    own_descriptions: dict = field(default_factory=dict)
    """Garment -> description."""
    event_text: str = ""
    wedding_pending: bool = False
    excluded_colors: list = field(default_factory=list)
    """Jacket colors the user rejected."""
    optional_shirt: bool = False
    """The shirt can be dropped to fit the budget."""
    alternative: bool = False
    """This turn asks for another combination."""
    wants_shirt: bool = False
    """The user wants to buy a shirt too."""
    wanted: dict = field(default_factory=dict)
    """Jacket/trousers/shoes -> whether the user wants to buy it."""
    sources: dict = field(default_factory=dict)
    """Slot -> ``"rules"`` or ``"llm"``: who supplied the value this turn."""
    llm_used: bool = False
    llm_error: str = ""
    llm_usage: dict = field(default_factory=dict)
    """Tokens and retries of this turn's extraction call; empty without one or when it failed."""


def _schema():
    """The structured-output schema. Built lazily so pydantic is only needed with an LLM."""
    from pydantic import BaseModel, Field

    class OwnGarment(BaseModel):
        type: Literal["trousers", "shoes", "shirt", "jacket"]
        description: str = Field(description="short Spanish description in the user's words")

    class Extraction(BaseModel):
        """Slots stated in one message of the customer."""

        event: Optional[Literal["night_wedding", "other"]] = None
        event_text: Optional[str] = None
        season: Optional[Literal["summer", "winter"]] = None
        jacket_size: Optional[int] = None
        trousers_size: Optional[int] = None
        shoe_size: Optional[int] = None
        buy: list[Literal["jacket", "shirt", "trousers", "shoes"]] = Field(default_factory=list)
        shirt_size: Optional[str] = None
        budget: Optional[int] = None
        color: Optional[str] = None
        own_garments: list[OwnGarment] = Field(default_factory=list)
        excluded_colors: list[str] = Field(default_factory=list)
        optional_shirt: Optional[bool] = None
        alternative: bool = False
        wants_shirt: Optional[bool] = None

    return Extraction


class LLMReader:
    """Reads a message with the agent model through LangChain structured output."""

    def __init__(self, llm: Any, sleep: Callable[[float], None] = time.sleep) -> None:
        """``sleep`` waits out a 429 before reading again, within ``invoke_with_retries``'s budget."""
        self._structured = llm.with_structured_output(_schema(), include_raw=True)
        self._sleep = sleep

    def read(self, message: str, context: RequestContext, last_reply: str = "") -> tuple[rules.Reading, dict]:
        """The reading of ``message`` and the call's usage: ``input_tokens``, ``output_tokens`` and ``retries``.

        The usage has the keys ``Generator.answer_with_context`` reports. A reply the schema
        rejects raises its parsing error, and one that fills nothing raises ``ValueError``.
        """
        prompt = EXTRACTION_PROMPT.format(
            colors=", ".join(sorted(rules.CATALOG_COLORS)),
            context=json.dumps(context.__dict__, ensure_ascii=False),
            last_reply=last_reply or "(none)",
        )
        from src.rag.generator import invoke_with_retries

        output, retries = invoke_with_retries(lambda: self._structured.invoke([("system", prompt), ("human", message)]),
                                              retries=2, default_wait=5.0, sleep=self._sleep)
        if output["parsed"] is None:
            raise output["parsing_error"] or ValueError("the model returned no extraction")
        extraction = output["parsed"]
        raw_usage = getattr(output["raw"], "usage_metadata", None) or {}
        usage = {"input_tokens": raw_usage.get("input_tokens", 0), "output_tokens": raw_usage.get("output_tokens", 0),
                 "retries": retries}
        reading = rules.Reading(
            event=extraction.event,
            event_text=(extraction.event_text or "").strip(),
            season=extraction.season,
            budget=extraction.budget,
            color=extraction.color,
            own_garments={g.type: g.description.strip() for g in extraction.own_garments},
            excluded_colors=list(extraction.excluded_colors or []),
            optional_shirt=extraction.optional_shirt,
            alternative=bool(extraction.alternative),
            wants_shirt=extraction.wants_shirt,
        )
        reading.wants = {g: True for g in (extraction.buy or []) if g in ("jacket", "trousers", "shoes")}
        if "shirt" in (extraction.buy or []) and reading.wants_shirt is None:
            reading.wants_shirt = True
        if extraction.trousers_size is not None:
            reading.sizes["trousers"] = extraction.trousers_size
        if extraction.shoe_size is not None:
            reading.sizes["shoes"] = extraction.shoe_size
        if extraction.jacket_size is not None:
            reading.sizes["jacket"] = extraction.jacket_size
        if extraction.shirt_size:
            reading.sizes["shirt"] = extraction.shirt_size
        return reading, usage


def _valid_size(garment: str, size: Any) -> Optional[Any]:
    if garment == "jacket":
        try:
            value = int(size)
        except (TypeError, ValueError):
            return None
        return value if value in JACKET_SIZES else None
    if garment == "shirt":
        value = str(size).strip().upper()
        return value if value in SHIRT_SIZES else None
    if garment in ("trousers", "shoes"):
        try:
            value = int(size)
        except (TypeError, ValueError):
            return None
        low, high = (30, 60) if garment == "trousers" else (34, 48)
        return value if low <= value <= high else None
    return None


def _valid_color(color: Optional[str]) -> Optional[str]:
    if not color:
        return None
    word = rules.plain(color).split()[0] if color.strip() else ""
    return rules.COLOR_WORDS.get(word)


def _mentions_season(message: str) -> bool:
    text = rules.plain(message)
    words = list(rules.SEASON_WORDS) + list(rules.SEASON_MONTHS)
    return any(re.search(rf"(?<!\w){re.escape(w)}(?!\w)", text) for w in words)


def _says_shirt_size(size: str, text: str) -> bool:
    """The letter as a whole word ("m"), or a word users say for that size ("mediana", "extra grande")."""
    return bool(re.search(rf"\b{size.lower()}\b", text)) or any(
        letter == size and re.search(rf"(?<!\w){re.escape(word)}(?!\w)", text) for word, letter in rules.SIZE_WORDS.items())


def _says_color(color: str, text: str) -> bool:
    """A word users say for ``color`` starts a word of the text, so plurals count ("azules", "grises")."""
    return any(name == color and re.search(rf"\b{re.escape(word)}", text) for word, name in rules.COLOR_WORDS.items())


def _says_amount(text: str) -> bool:
    """An amount, in digits or in words: "doscientos mil", "250 lucas", "un millón", "medio palo"."""
    return bool(re.search(r"\d|\b(?:mil|millon(?:es)?|lucas?|palos?)\b", text))


def _shares_a_word(phrase: str, text: str) -> bool:
    """The phrase is in the text as written, or they share a word: one starts the other.

    Words count from four letters ("zapato" and "zapatos", "cumple" and "cumpleaños"): shorter
    ones ("de", "la", "mi") are in every message, so they never decide. A short phrase still
    counts as written ("un té", or "bar" added as an event word in the admin).
    """
    whole = rules.plain(phrase).strip()
    if whole and re.search(rf"(?<!\w){re.escape(whole)}(?!\w)", text):
        return True
    said = re.findall(r"\w{4,}", text)
    return any(word.startswith(other) or other.startswith(word)
               for word in re.findall(r"\w{4,}", whole) for other in said)


_TENS = dict([("treinta", 30), ("cuarenta", 40), ("cincuenta", 50), ("sesenta", 60)])
_UNITS = dict([("uno", 1), ("dos", 2), ("tres", 3), ("cuatro", 4), ("cinco", 5), ("seis", 6), ("siete", 7),
               ("ocho", 8), ("nueve", 9)])


def _spelled_numbers(text: str) -> set:
    """Sizes written in words: "cincuenta" -> 50, "cuarenta y cuatro" -> 44."""
    found = set()
    for tens, value in _TENS.items():
        for match in re.finditer(rf"\b{tens}(?:\s+y\s+(\w+))?", text):
            found.add(value + _UNITS.get(match.group(1) or "", 0))
    return found


def validate(reading: rules.Reading, message: str) -> rules.Reading:
    """Drop what the closed vocabularies or the message itself do not support.

    Every slot must be said in the message: the model sees the earlier context in its prompt and
    sometimes repeats it ("44" copied from its own prompt; a shirt size echoed after "mejor sin
    camisa"). A season needs a season word or a month; a numeric size, its number in digits or
    words; a shirt size, its letter or a word for it ("mediana"); a color, a word for it; a budget,
    a number or an amount word ("mil", "lucas", "millón", "palo"); an event "other" and each
    own-garment description, their text as written or a word in common ("cumple" for
    "cumpleaños"); a shirt or garment to buy, its noun. The model's
    ``night_wedding`` is not checked: it is there to read paraphrases of the event ("nos casamos
    el sábado a las 21") that no word list covers.
    """
    text = rules.plain(message)
    clean = rules.Reading(event_text=reading.event_text if _shares_a_word(reading.event_text, text) else "")
    if reading.event == "night_wedding" or (reading.event == "other" and clean.event_text):
        clean.event = reading.event
    if reading.season in ("summer", "winter") and _mentions_season(message):
        clean.season = reading.season
    for garment, size in reading.sizes.items():
        valid = _valid_size(garment, size)
        if valid is None:
            continue
        if garment == "shirt":
            said = _says_shirt_size(valid, text)
        else:
            said = re.search(rf"\b{valid}\b", text) is not None or valid in _spelled_numbers(text)
        if said:
            clean.sizes[garment] = valid
    if isinstance(reading.budget, int) and reading.budget >= 1000 and _says_amount(text):
        clean.budget = reading.budget
    color = _valid_color(reading.color)
    clean.color = color if color and _says_color(color, text) else None
    clean.own_garments = {
        g: d for g, d in reading.own_garments.items()
        if g in ("trousers", "shoes", "shirt", "jacket") and d and _shares_a_word(d, text)
    }
    clean.wedding_without_time = reading.wedding_without_time
    clean.event_refers_back = bool(reading.event_refers_back)
    clean.time_of_day = reading.time_of_day
    clean.excluded_colors = [c for c in dict.fromkeys(_valid_color(c) for c in reading.excluded_colors) if c]
    clean.optional_shirt = reading.optional_shirt if isinstance(reading.optional_shirt, bool) else None
    clean.alternative = bool(reading.alternative)
    clean.wants_shirt = reading.wants_shirt if isinstance(reading.wants_shirt, bool) else None
    if clean.wants_shirt and not re.search(r"\bcamisas?\b", text):
        clean.wants_shirt = None
    nouns = dict(rules.GARMENT_NOUNS)
    clean.wants = {g: bool(v) for g, v in reading.wants.items()
                   if g in ("jacket", "trousers", "shoes") and re.search(nouns[g], text)}
    clean.rejected_one = [g for g in dict.fromkeys(reading.rejected_one) if g in nouns and re.search(nouns[g], text)]
    clean.asked_back = [g for g in dict.fromkeys(reading.asked_back) if g in nouns and re.search(nouns[g], text)]
    clean.light_colors = bool(reading.light_colors)
    return clean


def combine(by_rules: rules.Reading, by_llm: Optional[rules.Reading],
            wedding_pending: bool = False) -> tuple[rules.Reading, dict]:
    """One reading from both, and who supplied each slot.

    Patterns win on what they read exactly (sizes, budget, season, color); the
    model fills what the patterns missed, and wins on the event and on the
    descriptions of the user's garments, where paraphrase matters most. Own garments keep
    the order the rules read them in, then the ones only the model read, because the order
    reaches the retrieval query.

    The model tends to copy the jacket size onto "mi pantalón": only a purchase the rules saw
    gets a trousers or shoes size from it. A garment the rules read as a purchase is not owned,
    even when the model read it so. The model's color is not the color asked for when either
    reader read it as rejected in this message.
    """
    if by_llm is None:
        sources = {slot: "rules" for slot in _stated(by_rules)}
        return by_rules, sources

    merged = rules.Reading(
        wedding_without_time=by_rules.wedding_without_time,
        event_refers_back=by_rules.event_refers_back,
        time_of_day=by_rules.time_of_day,
    )
    sources: dict[str, str] = {}

    def pick(slot: str, rule_value, llm_value, prefer_rules: bool = True):
        first, second = (rule_value, llm_value) if prefer_rules else (llm_value, rule_value)
        names = ("rules", "llm") if prefer_rules else ("llm", "rules")
        if first not in (None, "", {}):
            sources[slot] = names[0]
            return first
        if second not in (None, "", {}):
            sources[slot] = names[1]
            return second
        return None

    if by_rules.wedding_without_time or wedding_pending or re.search(rules.WEDDING, rules.plain(by_rules.event_text)):
        merged.event = pick("event", by_rules.event, None)
        merged.event_text = by_rules.event_text
    else:
        merged.event = pick("event", by_rules.event, by_llm.event, prefer_rules=by_rules.event == "night_wedding")
        if merged.event == "other":
            merged.event_text = by_llm.event_text or by_rules.event_text
    merged.season = pick("season", by_rules.season, by_llm.season)
    merged.budget = pick("budget", by_rules.budget, by_llm.budget)
    rejected = by_rules.excluded_colors + by_llm.excluded_colors
    llm_color = by_llm.color if by_llm.color not in rejected else None
    merged.color = pick("color", by_rules.color, llm_color)
    for garment in ("trousers", "shoes"):
        if not by_rules.wants.get(garment):
            by_llm.sizes.pop(garment, None)
    for garment in ("jacket", "shirt", "trousers", "shoes"):
        value = pick(f"sizes.{garment}", by_rules.sizes.get(garment), by_llm.sizes.get(garment))
        if value is not None:
            merged.sizes[garment] = value
    for garment in dict.fromkeys([*by_rules.own_garments, *by_llm.own_garments]):
        value = pick(
            f"own_garments.{garment}", by_rules.own_garments.get(garment), by_llm.own_garments.get(garment),
            prefer_rules=False,
        )
        merged.own_garments[garment] = value
    merged.excluded_colors = list(dict.fromkeys(by_rules.excluded_colors + by_llm.excluded_colors))
    merged.optional_shirt = by_rules.optional_shirt if by_rules.optional_shirt is not None else by_llm.optional_shirt
    merged.alternative = by_rules.alternative or by_llm.alternative
    merged.rejected_one = list(by_rules.rejected_one)
    merged.asked_back = list(by_rules.asked_back)
    rejected_shirt = "shirt" in merged.rejected_one
    merged.wants_shirt = by_rules.wants_shirt if by_rules.wants_shirt is not None or rejected_shirt else by_llm.wants_shirt
    merged.wants = {**{g: wish for g, wish in by_llm.wants.items() if g not in merged.rejected_one}, **by_rules.wants}
    for garment in ("jacket", "shirt", "trousers", "shoes"):
        if (garment != "shirt" and merged.wants.get(garment)) or garment in merged.rejected_one:
            merged.own_garments.pop(garment, None)
    merged.light_colors = by_rules.light_colors or by_llm.light_colors
    if merged.excluded_colors:
        sources["excluded_colors"] = "rules" if by_rules.excluded_colors else "llm"
    return merged, sources


def _stated(reading: rules.Reading) -> list[str]:
    stated = [s for s in ("event", "season", "budget", "color") if getattr(reading, s) not in (None, "")]
    stated += [f"sizes.{g}" for g in reading.sizes] + [f"own_garments.{g}" for g in reading.own_garments]
    return stated


def apply(
    previous: RequestContext,
    reading: rules.Reading,
    own_descriptions: dict,
    event_text: str,
    wedding_pending: bool,
    excluded_colors: Optional[list] = None,
    optional_shirt: bool = False,
    wants_shirt: bool = False,
    wanted: Optional[dict] = None,
) -> Understanding:
    """Accumulate ``reading`` over what was understood in earlier turns.

    A follow-up that only names the known event ("para el casamiento", "la fiesta") keeps it.
    A time of day answers a pending "¿de día o de noche?", and said of a known wedding ("al final
    la fiesta es de día") it changes it. Asking for light colors ("algo claro"
    after "saco negro") drops the dark color asked before. A rejected color stays rejected until
    the user asks for it; asking for a color the user had rejected lifts the rejection, and
    rejecting the current color clears it. A garment is to buy when asked for or given a size, and
    then stops being the user's; one the same message says is theirs stays theirs. A description that
    is only the garment's noun ("camisa") does not replace one already known.
    """
    context = RequestContext(
        event=previous.event,
        season=previous.season,
        sizes=dict(previous.sizes),
        budget=previous.budget,
        color=previous.color,
        own_garments=list(previous.own_garments),
    )
    descriptions = dict(own_descriptions)

    known_wedding = not wedding_pending and (
        previous.event == "night_wedding"
        or (previous.event == "other" and re.search(rules.WEDDING, rules.plain(event_text)) is not None))
    names_known_event = reading.event_refers_back and (previous.event is not None or wedding_pending)
    new_event = None if names_known_event else reading.event

    if new_event is not None:
        context.event = new_event
        event_text = reading.event_text if new_event == "other" else ""
        wedding_pending = False
    elif reading.wedding_without_time and not known_wedding:
        context.event, event_text = None, ""
        wedding_pending = True
    elif (wedding_pending or (known_wedding and names_known_event)) and reading.time_of_day:
        if reading.time_of_day == "night":
            context.event, event_text = "night_wedding", ""
        else:
            context.event, event_text = "other", "casamiento de día"
        wedding_pending = False
    elif wedding_pending:
        context.event, event_text = None, ""

    if reading.season is not None:
        context.season = reading.season
    context.sizes.update(reading.sizes)
    if reading.budget is not None:
        context.budget = reading.budget
    if reading.color is not None:
        context.color = reading.color
    elif reading.light_colors and context.color in ("negro", "azul", "gris", "bordó", "verde", "marrón"):
        context.color = None
    for garment, description in reading.own_garments.items():
        bare_noun = re.fullmatch(dict(rules.GARMENT_NOUNS)[garment], rules.plain(description)) is not None
        if not (bare_noun and garment in descriptions):
            descriptions[garment] = description
        if garment not in context.own_garments:
            context.own_garments.append(garment)

    excluded = list(excluded_colors or [])
    if reading.color is not None:
        excluded = [c for c in excluded if c != reading.color]
    for color in reading.excluded_colors:
        if color not in excluded and color != reading.color:
            excluded.append(color)
    if context.color in excluded:
        context.color = None
    if reading.optional_shirt is not None:
        optional_shirt = reading.optional_shirt
    wishes = {**reading.wants, **({} if reading.wants_shirt is None else {"shirt": reading.wants_shirt})}
    for garment in reading.asked_back:
        if garment in previous.own_garments and garment not in reading.sizes:
            wishes.pop(garment, None)
    wanted = {**(wanted or {}), "shirt": wants_shirt}
    for garment in ("jacket", "shirt", "trousers", "shoes"):
        if garment in wishes:
            wanted[garment] = wishes[garment]
        if garment in reading.sizes and garment not in reading.own_garments and wishes.get(garment) is not False:
            wanted[garment] = True
        elif garment in reading.own_garments:
            wanted[garment] = False
        elif garment not in wanted and garment in context.sizes:
            wanted[garment] = True
        if wanted.get(garment):
            if garment in context.own_garments and garment not in reading.own_garments:
                context.own_garments.remove(garment)
                descriptions.pop(garment, None)
        else:
            context.sizes.pop(garment, None)
    wants_shirt = wanted.pop("shirt")

    return Understanding(
        context=context,
        own_descriptions=descriptions,
        event_text=event_text,
        wedding_pending=wedding_pending,
        excluded_colors=excluded,
        optional_shirt=optional_shirt,
        alternative=reading.alternative,
        wants_shirt=wants_shirt,
        wanted=wanted,
    )


def understand(
    message: str,
    previous: RequestContext,
    own_descriptions: dict,
    event_text: str,
    wedding_pending: bool,
    llm_reader: Optional[LLMReader] = None,
    last_reply: str = "",
    excluded_colors: Optional[list] = None,
    optional_shirt: bool = False,
    wants_shirt: bool = False,
    pending: Optional[list] = None,
    wanted: Optional[dict] = None,
) -> Understanding:
    """The stage: read the message with both readers, validate, merge and accumulate.

    An undated wedding that older conversations stored as a generic event is asked about again.
    A short answer to the last question fills only what the message did not state. A jacket size
    the model reads while the user is sizing another garment, in a message that does not name the
    jacket, is dropped: the number is that garment's ("46" after "¿qué talle de pantalón?"). A
    model alone never turns a shirt the user has into one to buy: that takes a request the rules read
    or a shirt size. A failed LLM call never breaks the turn: the rules still answer.
    """
    if previous.event == "other":
        event = rules.Reading()
        rules._event(event_text, event)
        wedding_pending = wedding_pending or event.wedding_without_time
    by_rules = rules.read(message)
    has_garment_name = any(re.search(noun, rules.plain(message)) for _, noun in rules.GARMENT_NOUNS)
    active_numeric = [garment for garment in ("jacket", "trousers", "shoes")
                      if garment in previous.sizes or (wanted or {}).get(garment)]
    if not pending and not has_garment_name and "jacket" in by_rules.sizes and len(active_numeric) == 1:
        target = active_numeric[0]
        if target != "jacket":
            by_rules.sizes[target] = by_rules.sizes.pop("jacket")
            by_rules.wants.pop("jacket", None)
    if pending:
        size_questions = [slot for slot in pending if slot[:-5] not in by_rules.sizes]
        if by_rules.sizes and has_garment_name:
            size_questions = [slot for slot in size_questions if not slot.endswith("_size")]
        if "shoes" in by_rules.sizes and re.search(r"\bcalzo\b", rules.plain(message)):
            size_questions = [slot for slot in size_questions if not slot.endswith("_size")]
        if "jacket" in by_rules.sizes and "jacket_size" not in pending:
            size_questions = list(pending)
        answer = rules.read_answer(message, size_questions)
        if answer.sizes and not has_garment_name:
            if "jacket" not in answer.sizes:
                by_rules.sizes.pop("jacket", None)
                by_rules.wants.pop("jacket", None)
        for garment, size in answer.sizes.items():
            by_rules.sizes.setdefault(garment, size)
        if by_rules.budget is None:
            by_rules.budget = answer.budget
    by_rules = validate(by_rules, message)
    by_llm, error, llm_usage = None, "", {}
    if llm_reader is not None:
        try:
            reading, llm_usage = llm_reader.read(message, previous, last_reply)
            by_llm = validate(reading, message)
            if (by_llm.wants_shirt and "shirt" in previous.own_garments and by_rules.wants_shirt is None
                    and "shirt" not in by_rules.sizes and "shirt" not in by_llm.sizes):
                by_llm.wants_shirt = None
            other_selected = any(
                garment != "jacket" for garment in (*by_rules.sizes, *previous.sizes)
            ) or any((wanted or {}).get(garment) for garment in ("trousers", "shoes")) or wants_shirt or by_rules.wants_shirt
            jacket_named = re.search(dict(rules.GARMENT_NOUNS)["jacket"], rules.plain(message))
            if other_selected and not jacket_named and "jacket_size" not in (pending or []):
                by_llm.sizes.pop("jacket", None)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"[:300]
    reading, sources = combine(by_rules, by_llm, wedding_pending)
    for garment, noun in rules.GARMENT_NOUNS:
        if re.search(rf"\b(?:solo|solamente|unicamente)\s+(?:(?:quiero|busco|comprar|un|una|el|la|unos|los)\s+)*{noun}", rules.plain(message)):
            reading.wants = {key: key == garment for key in ("jacket", "trousers", "shoes")}
            reading.wants_shirt = garment == "shirt"
            reading.sizes = {key: value for key, value in reading.sizes.items() if key == garment}
            break
    result = apply(previous, reading, own_descriptions, event_text, wedding_pending, excluded_colors, optional_shirt,
                   wants_shirt, wanted)
    result.sources = sources
    result.llm_used = by_llm is not None
    result.llm_error = error
    result.llm_usage = llm_usage
    return result
