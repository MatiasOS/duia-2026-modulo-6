"""Deterministic reading of a user message: the slots it states, by pattern.

This is one of the two readers of ``understand_request`` (the other is the LLM in
``understanding.py``). It is precise on formats ("talle 50", "$280.000",
"enero") and blind to paraphrase; the LLM is the opposite.
The agent checks each reading against the message (``understanding.validate``) and then
combines both (``understanding.combine``).

The users write in Spanish, so the patterns are Spanish. They are values, not
names: every identifier stays in English (AGENTS.md, rule 9).
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

COLOR_WORDS = dict([
    ("azul", "azul"), ("verde", "verde"), ("gris", "gris"), ("blanco", "blanco"), ("blanca", "blanco"),
    ("beige", "beige"), ("bordo", "bordó"), ("celeste", "celeste"), ("marron", "marrón"),
    ("negro", "negro"), ("negra", "negro"),
])
"""Catalog color names (``color_name`` in data/catalog.json) and the words users say for them.

Keys are accent-free: messages are matched with ``plain``.
"""
CATALOG_COLORS = frozenset(COLOR_WORDS.values())

SEASON_WORDS = {"verano": "summer", "invierno": "winter"}
SEASON_MONTHS = {
    "diciembre": "summer", "enero": "summer", "febrero": "summer",
    "junio": "winter", "julio": "winter", "agosto": "winter",
}
"""Season of each month in the southern hemisphere (the store is in Argentina).

Months outside these have no season in the catalog (it only knows summer and winter).
"""

OTHER_EVENT_WORDS = (
    "gala", "fiesta", "cumpleaños", "cumpleanos", "cóctel", "coctel", "after office", "graduación",
    "graduacion", "egresados", "recital", "bautismo", "funeral", "velorio", "entrevista", "oficina",
    "cena", "comunión", "comunion", "bar mitzvá", "bar mitzva", "evento", "salida", "reunión", "reunion",
)
"""Events the catalog does not model: the user's words are kept to search the guides."""
WEDDING = r"\b(casamiento|boda|civil)\b"
NIGHT = r"\b(noche|nocturn[oa])\b"
DAYTIME = (r"\b(?:(?:de|durante\s+el)\s+dia|diurn[oa]|(?:a|por|de|en|durante)\s+la\s+(?:manana|tarde)"
           r"|al?\s+mediodia|de\s+tarde)\b")
"""A time-of-day phrase: "de día", "a la mañana", "en la tarde", "al mediodía", "de tarde".

A bare "mañana", "tarde" or "día" is usually a date or a delay ("es mañana", "llego tarde",
"el día 20"), and so is "de mañana" ("el casamiento de mañana"), so they do not count.
Matched against ``plain`` text.
"""
DAYTIME_ANSWER = r"(?:(?:es\s+)?de\s+)?(?:dia|manana|mediodia|tarde)"
"""A first clause that is only a day word ("Día, en enero", "Tarde."): it answers "¿de día o de noche?".

"Es mañana" and "es tarde" are a date and a delay, not an answer.
"""
REFERENCE = r"\b(?:el|la|los|las|del|al|ese|esa|esos|esas|este|esta|estos|estas)\s+$"
"""A definite article or demonstrative right before an event word: "la fiesta", "ese evento".

Possessives are left out: "mi fiesta de egresados" is a new event, not the one already said.
"""
GENERIC_EVENT_WORDS = frozenset({"fiesta", "evento", "cena", "celebracion", "festejo"})
"""Catch-all words that can name any event: with ``REFERENCE`` they name the event already said.

Fixed here, not in the admin's vocabulary: the words added there name specific events
("bautismo", "quinceañero"), which are a change of event even after "el". Accent-free, as ``plain``.
"""

SHIRT_SIZES = ("XXL", "XL", "XS", "S", "M", "L")

OWN_GARMENT_PATTERNS = {
    "trousers": r"\bpantal[oó]n(?:es)?\b",
    "shoes": r"\b(?:zapatos|zapatillas|mocasines|botas|botines)\b",
}
"""Garments the store does not sell: mentioning them means the user has them."""
OWNERSHIP_CLAUSE = r"\bque\s+(?:ya\s+)?tengo\b(?!\s+que\b)(?=\s+(?:es|son)\b|\s*[,.;!?]|\s*$)"
"""Right after a garment, says it is the user's: "(la camisa) que tengo es blanca", "(la camisa) que ya tengo".

It ends the phrase or comes before a copula. In "una camisa que tengo un casamiento" the "que" is
causal, and in "una camisa que tengo que comprar" it is an obligation: neither says the user has it.
"""
OWNED_SOLD_GARMENT_PATTERNS = {
    "shirt": r"\b(?:tengo|mi|mis|ya tengo)\s+(?:una\s+)?camisas?\b"
    r"|\bcamisas?\s+(?:(?!(?:igual|como|parecid\w*|similar\w*|a|la|el|de|que)\b)\w+\s+){0,2}" + OWNERSHIP_CLAUSE,
    "jacket": r"\b(?:tengo|mi|mis|ya tengo)\s+(?:un\s+)?sacos?\b",
}
"""Garments the store sells: they are the user's only when said so ("tengo", "mi", "la camisa que tengo")."""
DESCRIPTION_STOP = frozenset(
    "y o que para con porque pero hasta talle si busco busca necesito quiero tengo uso a al en".split()
)
COPULA = r"\b(?:es|son)\b(?:\s+(?:el|la|los|las)\b)?"
"""A copula and the article after it, which a description skips: "mi pantalón es (el) gris" -> "pantalón gris"."""


@dataclass
class Reading:
    """What one message states. ``None`` / empty means the message does not say it."""

    event: Optional[str] = None
    """``"night_wedding"`` or ``"other"``."""
    event_text: str = ""
    """The user's words, for an event the catalog does not model."""
    season: Optional[str] = None
    """``"summer"`` or ``"winter"``."""
    sizes: dict = field(default_factory=dict)
    """Garment -> size."""
    budget: Optional[int] = None
    color: Optional[str] = None
    """A catalog color name."""
    own_garments: dict = field(default_factory=dict)
    """Garment -> the user's description of it."""
    wedding_without_time: bool = False
    """"un casamiento" with no time of day: ask, do not guess."""
    event_refers_back: bool = False
    """"la fiesta", "el evento": a generic event word with a definite article or demonstrative.

    It names the event already said, not a new one. Only the rules reader sets it.
    """
    time_of_day: Optional[str] = None
    """``"night"`` or ``"day"``: answers a pending wedding question."""
    excluded_colors: list = field(default_factory=list)
    """Jacket colors the user rejects ("que no sea azul")."""
    optional_shirt: Optional[bool] = None
    """"y si alcanza una camisa": the shirt can be dropped."""
    alternative: bool = False
    """"mostrame otra opción": do not repeat the last combination."""
    wants_shirt: Optional[bool] = None
    """True: the user wants to buy a shirt; False: "sin camisa"."""
    wants: dict = field(default_factory=dict)
    """Trousers/shoes -> True (to buy) / False ("sin zapatos")."""
    rejected_one: list = field(default_factory=list)
    """Garments of which the user rejects only the one shown ("no quiero la camisa celeste").

    Such a garment is neither asked for nor dropped, and the words describe the store's product, not one the user has.
    """
    asked_back: list = field(default_factory=list)
    """Garments asked for only with a definite article ("la camisa también", "¿y la camisa?").

    They are a request unless the user has that garment: then the article points at theirs.
    """
    light_colors: bool = False
    """"algo claro": drop a dark color asked before."""


def plain(text: str) -> str:
    """Lowercase without accents, for matching."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in decomposed if unicodedata.category(c) != "Mn")


def parse_money(raw: str) -> Optional[int]:
    """"$280.000", "280000", "280 mil", "280k" -> 280000."""
    text = plain(raw).replace("$", "").strip()
    found = re.match(r"(\d{1,3}(?:[.,]\d{3})+|\d+)\s*(mil|k)?\b", text)
    if not found:
        return None
    amount = int(re.sub(r"[.,]", "", found.group(1)))
    if found.group(2):
        amount *= 1000
    return amount if amount > 0 else None


def _event(message: str, reading: Reading) -> None:
    """The event and time of day the message names.

    A wedding without a time of day is flagged, not guessed: the agent asks. Another event is
    read from the first word of ``OTHER_EVENT_WORDS`` the message has. When every event word in
    the message is a catch-all one after an article ("la fiesta", "el evento"), the message
    refers back to the event already said (``Reading.event_refers_back``).
    """
    text = plain(message)
    first_clause = " ".join(re.sub(r"[^\w\s]", " ", re.split(r"[,.;!?\n]", text)[0]).split())
    if re.search(NIGHT, text):
        reading.time_of_day = "night"
    elif re.search(DAYTIME, text) or re.fullmatch(DAYTIME_ANSWER, first_clause):
        reading.time_of_day = "day"
    if re.search(WEDDING, text):
        if re.search(NIGHT, text):
            reading.event = "night_wedding"
            return
        if re.search(DAYTIME, text):
            reading.event = "other"
            reading.event_text = _phrase_from(message, re.search(WEDDING, text).start())
            return
        reading.wedding_without_time = True
        return
    named = [(plain(word), found) for word in OTHER_EVENT_WORDS
             if (found := re.search(rf"(?<!\w){re.escape(plain(word))}(?!\w)", text))]
    if not named:
        return
    reading.event = "other"
    reading.event_text = _phrase_from(message, named[0][1].start())
    reading.event_refers_back = all(
        word in GENERIC_EVENT_WORDS and re.search(REFERENCE, text[:found.start()]) for word, found in named
    )


def _phrase_from(message: str, start: int) -> str:
    """The clause of ``message`` that starts at ``start``, up to the next punctuation."""
    return re.split(r"[.;!?\n]", message[start:])[0].strip()


def _season(message: str, reading: Reading) -> None:
    text = plain(message)
    for word, season in SEASON_WORDS.items():
        if re.search(rf"\b{word}\b", text):
            reading.season = season
    for month, season in SEASON_MONTHS.items():
        if re.search(rf"(?<!\w){re.escape(month)}(?!\w)", text):
            reading.season = season


GARMENT_NOUNS = (
    ("jacket", r"\b(?:sacos?|blazers?|smokings?)\b"),
    ("trousers", r"\bpantal(?:on|ones)\b"),
    ("shoes", r"\b(?:zapatos?|zapatillas?|mocasines|botas|botines|calzado|nauticos?)\b"),
    ("shirt", r"\bcamisas?\b"),
)
"""Garment nouns, to tell which garment a numeric size belongs to ("pantalón talle 44")."""
PURCHASE = (
    r"\b(?:busco|buscando|necesito|necesitaria|quiero|comprar|sumar|suma(?:me|le|s)?|agregar|agrega(?:me|le|s)?"
    r"|pone(?:me|le)|pone(?=\s+(?:un|una|unos|unas)\b)|inclui(?:me|le|s)?|tambien|ademas|me\s+faltan?"
    r"|me\s+hacen?\s+falta|elijo|prefiero"
    r"|vamos\s+con|me\s+quedo\s+con)\b"
)
POLITE_REQUEST = (r"\b(?:mostrame|dame|quisiera|me\s+gustaria)\s+(?:(?:ver|probar|llevar|sumar|agregar)\s+)?"
                  r"(?:(?:el|la|los|las|un|una|unos|unas|otr[oa]s?)\s+)?$")
"""Right before a garment noun: a polite request for it ("mostrame una camisa", "me gustaría un saco").

These verbs ask only for the garment right after them: in "me gustaría un saco, tengo zapatos marrones"
the shoes are the user's.
"""


def _garment_before(clause: str, position: int):
    """The garment named last before ``position`` in the clause, or None."""
    best = None
    for garment, pattern in GARMENT_NOUNS:
        for found in re.finditer(pattern, clause[:position]):
            if best is None or found.start() > best[1]:
                best = (garment, found.start())
    return best[0] if best else None


def _sizes(message: str, reading: Reading) -> None:
    """The sizes the message states, by garment.

    Shoe sizes come from "calzo 42", "zapatos 42", "número 42". A numeric size ("talle 50",
    "saco 50", "uso el 50", "pantalón 44") belongs to the garment named last before it in the
    same clause; none named means the jacket. Jackets are sized by number and shirts by letter,
    so a letter size is always the shirt's.
    """
    text = plain(message)
    shirt = re.search(r"\bcamisas?\s+(?:talle\s+)?(xxl|xl|xs|s|m|l)\b", text)
    if shirt:
        reading.sizes["shirt"] = shirt.group(1).upper()
    shoes = re.search(r"\b(?:calzo(?:\s+el)?|(?:zapatos?|zapatillas?|mocasines|botas|botines|calzado)\s+"
                      r"(?:talle\s+|numero\s+|n[°o]?\s*)?|numero)\s*(\d{2})\b", text)
    if shoes:
        reading.sizes["shoes"] = int(shoes.group(1))
    for clause_match in re.finditer(r"[^.;!?\n]+", text):
        clause = clause_match.group(0)
        for found in re.finditer(r"\b(?:talle|saco|uso(?:\s+el)?|pantal(?:on|ones))\s+(?:talle\s+)?(\d{2})\b", clause):
            if shoes and clause_match.start() + found.start(1) == shoes.start(1):
                continue
            garment = _garment_before(clause, found.start(1)) or "jacket"
            if garment == "shirt":
                garment = "jacket"
            reading.sizes.setdefault(garment, int(found.group(1)))
    if "shirt" not in reading.sizes:
        letter = re.search(r"\btalle\s+(xxl|xl|xs|s|m|l)\b", text)
        if letter:
            reading.sizes["shirt"] = letter.group(1).upper()


SIZE_WORDS = dict([
    ("extra small", "XS"), ("extra chico", "XS"), ("extra chica", "XS"), ("muy chico", "XS"),
    ("small", "S"), ("chico", "S"), ("chica", "S"),
    ("medium", "M"), ("mediano", "M"), ("mediana", "M"),
    ("large", "L"), ("grande", "L"),
    ("extra large", "XL"), ("extra grande", "XL"),
    ("doble extra large", "XXL"), ("doble xl", "XXL"), ("2xl", "XXL"), ("xxl", "XXL"), ("extra extra large", "XXL"),
])
"""Words users say for the six shirt sizes: XS, S, M, L, XL, XXL."""


ARTICLE = r"(?:el|la|los|las|un|una|unos|unas)\s+"
"""An article the user may put before a garment noun."""
DROP = r"\b(?:sin|no\s+(?:quiero|necesito|hace\s+falta))\s+"
"""Words that do without what follows them: "sin", "no quiero", "no necesito", "no hace falta"."""
DROPPED = rf"{DROP}(?:{ARTICLE})?$"
"""Right before a garment noun: the user does without it ("sin camisa", "no quiero el pantalón")."""
REJECTED_ONE = rf"{DROP}(?:el|la|los|las)\s+$"
"""Right before a garment noun: a drop with a definite article, which may reject only the one shown.

It does when a color follows the noun ("no quiero la camisa celeste") or the clause asks for
another one ("no quiero la camisa, mostrame otra").
"""
NAMED = (r"\b(?:mi|mis|tengo|tenes|con|para|estos\s+son|estas\s+son|los\s+tengo|ya\s+tengo)\s+"
         rf"(?:{ARTICLE})?$")
"""Right before a garment noun: the user only names it, as theirs or as the match for another one."""
STOCK_QUESTION = r"\b(?:tenes|tienen|hay)\s+(?:(?:un|una|unos|unas|algun|alguna|algunos|algunas)\s+)?$"
"""Right before a garment noun in a question: the user asks the store for it ("¿tenés camisas?", "¿hay alguna camisa?")."""
ADDED = r"\b(?:y|por ahora|por el momento)\s+"
"""Words that add a garment to the request: "y", "por ahora", "por el momento"."""
LIST_ITEM = rf"(?:^[\s¿¡]*|,\s*|{ADDED})"
"""What opens an item of a list of the garments the store sells: the clause start, a comma or an ``ADDED`` word.

Trousers and shoes in a list are usually the user's ("tengo un pantalón negro, unos zapatos marrones").
"""


NEGATION = r"\bno\s+(?:(?:me|te|le|lo|la|los|las|se|quiero|queres|quiere|necesito|necesitas|hace\s+falta)\s+)*"
"""A "no" and the clitics or want verbs it may stand before ("no me", "no quiero"): it negates the verb that follows."""


def _asks_to_buy(before: str) -> bool:
    """Whether ``before`` holds a purchase verb, or ends in a ``POLITE_REQUEST``, that "no" does not negate.

    "No quiero cambiar" and "no me gustaría una" ask for nothing.
    """
    for verb in (*re.finditer(PURCHASE, before), *re.finditer(POLITE_REQUEST, before)):
        if not re.search(rf"{NEGATION}$", before[:verb.start()]):
            return True
    return False


REFUSED_AFTER = r"\s+no\s*(?:,|$)|\s+no\s+(?:me\s+)?(?:hace\s+falta|necesito|quiero)\b"
"""Right after a garment noun: the user does without it ("camisa no", "no, camisa no", "camisa no hace falta")."""


def _owned_after(colors: str) -> str:
    """Right after a garment noun: the user says they have it ("camisa ya tengo", "la camisa ya la tengo").

    Only words that describe the garment ("blanca", "ya", "también") may come between, and
    "tengo" closes the phrase or names one ("pantalón tengo uno negro"): "zapatos y tengo hasta
    400 mil", "camisa porque tengo un casamiento" and "camisa tengo que comprar" own nothing.
    """
    return (rf"\s+(?:(?:{colors}|ya|tambien|todavia)\s+){{0,2}}(?:(?:la|las|lo|los)\s+)?tengo\b(?!\s+que\b)"
            r"(?=\s*(?:[,.;!?]|$)|\s+(?:uno|una|unos|unas)\b)")


def _stated_after(colors: str) -> str:
    """Right after a garment noun: a statement about it ("la camisa es blanca"), not a request."""
    return rf"\s+(?:(?:{colors})\s+)?(?:es|son)\b"


def _owns_earlier(before: str) -> bool:
    """Whether the words before a garment noun say the user has something ("ya tengo los zapatos y …")."""
    return re.search(r"\btengo\b", before) is not None and re.search(r"\bno\s+tengo\b", before) is None
ASKED_AFTER = r"\s+(?:tambien\b|(?:me\s+)?(?:recomendas|recomendarias|sugeris|sugeririas)\b)"
"""Right after a garment noun: the user asks for it ("la camisa también", "¿qué camisa me recomendás?")."""
FOLLOW_UP = r"(?:^|,)[\s¿¡]*y\s+(?:el|la|los|las)\s+$"
"""Right before a garment noun the store sells, opening the clause: a follow-up asking about it ("¿y la camisa?")."""


def _asks_for_another(rest: str) -> bool:
    """Whether ``rest``, the clause after a dropped garment, asks for another one: a stand-alone "otra" ("mostrame otra").

    "Otra" before a word ("otra opción", "otro saco", "otra vez"), negated ("no quiero otra") or owned
    ("ya tengo otra") does not.
    """
    for found in re.finditer(r"\botr[oa]s?(?=\s*(?:[^\w\s]|$))", rest):
        if not re.search(rf"(?:{NEGATION}|\btengo\s+)$", rest[:found.start()]):
            return True
    return False


class Wish(Enum):
    """What a message says about one garment, besides naming it."""

    REQUEST = "request"
    ASKS_BACK = "asks_back"
    DROP = "drop"
    REJECT_ONE = "reject_one"


def _wish(text: str, garment: str) -> Optional[Wish]:
    """What the plain ``text`` says about a garment: asked for (``REQUEST``, ``ASKS_BACK``), dropped, one rejected, or None.

    None means only named or absent. Each time the noun appears, the words around it in its
    clause decide. Right after it, "(ya) (la) tengo" says it is the user's ("camisa ya tengo",
    ``_owned_after``) and a copula describes it ("la camisa es blanca", ``_stated_after``): both
    only name it; "no" or "no hace falta" drops it (``REFUSED_AFTER``). "también" or "me recomendás"
    right after it ask for it (``ASKED_AFTER``), and so does, for the garments the store sells, a
    clause that opens "¿y la …?" (``FOLLOW_UP``); with a definite article ("la camisa también",
    "¿y la camisa?") that is ``Wish.ASKS_BACK``, which may point at the user's own garment instead.
    "también" after the user said they have something ("ya tengo los zapatos y el pantalón también")
    only names it. A purchase verb that is not negated,
    a ``POLITE_REQUEST`` right before it, "y" / "por ahora" / "por el momento" with an
    indefinite article, or the noun opening the clause ask for it. For the garments the store sells
    a list item asks too, with or without the article: the clause start, a comma, or "y" ("una
    camisa también", "saco 50, camisa", "saco 50 y camisa"), and so does a stock question ("¿tenés
    camisas?"). "mi", "tengo", "con", "para" and the like right before it only name it. "sin" or "no
    quiero" right before it drop it. A drop with a definite article rejects only the one shown
    (``Wish.REJECT_ONE``) when a color follows the noun ("no quiero la camisa celeste") or the clause
    asks for another one ("no quiero la camisa, mostrame otra"): that asks for nothing and drops
    nothing, so a garment wanted before is still searched, and one not asked for, or the user's own,
    stays as it was. A bare noun and a color ("sin camisa blanca") drop it unless the text asks for
    the garment elsewhere or rejects one; any other drop wins.
    """
    noun = dict(GARMENT_NOUNS)[garment]
    colors = "|".join(re.escape(word) for word in sorted(COLOR_WORDS, key=len, reverse=True))
    sold = garment in OWNED_SOLD_GARMENT_PATTERNS
    item = rf"{LIST_ITEM}(?:(?:un|unos|una)\s+)?$" if sold else rf"{ADDED}(?:un|unos|una)\s+$"
    owned_after, stated_after = _owned_after(colors), _stated_after(colors)
    requested, asked_back, rejected, dropped = False, False, False, False
    for clause in re.finditer(r"[^.;!?\n]+", text):
        question = "¿" in clause[0] or text.startswith("?", clause.end())
        for found in re.finditer(noun, clause[0]):
            before = clause[0][:found.start()]
            rest = clause[0][found.end():]
            if re.search(DROPPED, before):
                colored = re.match(rf"\s+(?:{colors})", rest)
                if re.search(REJECTED_ONE, before) and (colored or _asks_for_another(rest)):
                    rejected = True
                elif colored:
                    dropped = True
                else:
                    return Wish.DROP
            elif re.match(owned_after, rest) or re.match(stated_after, rest):
                continue
            elif re.match(REFUSED_AFTER, rest):
                return Wish.DROP
            elif sold and question and re.search(STOCK_QUESTION, before):
                requested = True
            elif re.search(NAMED, before):
                continue
            elif _asks_to_buy(before) or not before.strip() or re.search(item, before):
                requested = True
            elif re.match(ASKED_AFTER, rest) or (sold and re.search(FOLLOW_UP, before)):
                if re.match(r"\s+tambien\b", rest) and _owns_earlier(before):
                    continue
                if re.search(r"\b(?:el|la|los|las)\s+$", before):
                    asked_back = True
                else:
                    requested = True
    if requested:
        return Wish.REQUEST
    if asked_back:
        return Wish.ASKS_BACK
    if rejected:
        return Wish.REJECT_ONE
    return Wish.DROP if dropped else None


WISH_VALUE = {Wish.REQUEST: True, Wish.ASKS_BACK: True, Wish.DROP: False}
"""The ``Reading.wants`` / ``Reading.wants_shirt`` value of a wish; a rejected one sets neither."""


def _record_wish(reading: Reading, garment: str, wish: Optional[Wish]) -> None:
    """Note in ``reading`` the garments whose wish is not a plain request or drop."""
    if wish is Wish.REJECT_ONE:
        reading.rejected_one.append(garment)
    elif wish is Wish.ASKS_BACK:
        reading.asked_back.append(garment)


def _shirt_wish(message: str, reading: Reading) -> None:
    """Whether the user asks for a shirt ("sumame una camisa", "y camisa M"), drops it ("sin camisa",
    "solo el saco") or only mentions it ("el saco para la camisa blanca", "no quiero cambiar la camisa")."""
    text = plain(message)
    if re.search(r"\bsolo\s+(?:el\s+)?saco\b", text):
        reading.wants_shirt = False
        return
    wish = _wish(text, "shirt")
    _record_wish(reading, "shirt", wish)
    wants = WISH_VALUE.get(wish)
    if wants is None and reading.optional_shirt:
        wants = True
    reading.wants_shirt = wants


def _wishes(message: str, reading: Reading) -> None:
    """The jacket, trousers and shoes the user asks for ("busco un saco y un pantalón", "pantalón talle 44").

    A size makes the garment a purchase unless the user drops it ("sin zapatos, calzo 42"): a drop
    beats a size. A garment only named ("mi pantalón", "tengo zapatos") is the user's own.
    """
    text = plain(message)
    for garment, _ in GARMENT_NOUNS[:3]:
        wish = _wish(text, garment)
        _record_wish(reading, garment, wish)
        wants = WISH_VALUE.get(wish)
        if wants is None and garment in reading.sizes:
            wants = True
        if wants is not None:
            reading.wants[garment] = wants


AMOUNT = re.compile(r"\b(\d{1,3}(?:[.,]\d{3})+|\d+)(\s*(?:mil|k)\b)?")
"""A number with optional thousand separators, and an optional "mil" or "k"; ``_amount_anywhere`` filters the matches."""


def _answer_words(text: str) -> str:
    """The words of a short answer: punctuation and filler ("talle de", "uso", "es") removed."""
    text = re.sub(r"[¿?¡!.,]", " ", text).strip()
    words = re.sub(r"\b(?:talle|de|la|el|una|un|camisa|saco|uso|es|en|para|mi|seria|sería|pantalon|zapatos|"
                   r"calzo|numero|calzado)\b", " ", text).split()
    return " ".join(words)


def _amount_anywhere(text: str) -> Optional[tuple[re.Match, int]]:
    """The first amount in ``text`` (1000 or more) with its match, or None: "50 y 300 mil" -> 300000.

    A number glued to a SKU code or a date (preceded by "-", "/" or a letter, or followed by "/")
    is no amount, and a bare number counts only with 5 to 8 digits: the cheapest product costs
    35.900, and nine digits are a phone number.
    """
    for found in AMOUNT.finditer(text):
        before = text[found.start() - 1] if found.start() else ""
        after = text[found.end():found.end() + 1]
        if before in ("-", "/") or before.isalpha() or after == "/":
            continue
        if found.group(1).isdigit() and not found.group(2) and not 5 <= len(found.group(1)) <= 8:
            continue
        amount = parse_money(found.group(0))
        if amount and amount >= 1000:
            return found, amount
    return None


def read_answer(message: str, pending: list) -> Reading:
    """A short reply to the question the assistant just asked: "m", "50", "300 mil".

    Out of context these are ambiguous ("m" is a letter, "50" could be anything), so
    they are read only against ``pending``, the slots the last turn asked for. Numbers fill
    the pending numeric sizes in order: "50", or "50 y 44" for two. With the budget pending,
    an amount anywhere ("50 y 300 mil") is the budget and the numbers around it are the sizes.
    """
    reading = Reading()
    answer = _answer_words(plain(message))
    if "shirt_size" in pending:
        letter = re.fullmatch(r"(xxl|xl|xs|s|m|l)", answer.replace("2xl", "xxl"))
        if letter:
            reading.sizes["shirt"] = letter.group(1).upper()
        elif answer in SIZE_WORDS:
            reading.sizes["shirt"] = SIZE_WORDS[answer]
    numeric = [g for g in ("jacket", "trousers", "shoes") if f"{g}_size" in pending]
    _budget(message, reading)
    size_answer = answer
    if reading.budget is not None:
        size_answer = re.split(r"\$|\b(?:hasta|maximo|tope|presupuesto|gastar|tengo)\b", answer, maxsplit=1)[0]
    elif "budget" in pending:
        text = plain(message)
        found = _amount_anywhere(text)
        if found:
            match, reading.budget = found
            size_answer = _answer_words(text[:match.start()] + " " + text[match.end():])
    numbers = re.findall(r"\b(\d{2})\b", size_answer) if not re.search(r"\d{3}|mil|k\b", size_answer) else []
    for garment, number in zip(numeric, numbers):
        reading.sizes[garment] = int(number)
    return reading


def _budget(message: str, reading: Reading) -> None:
    """The budget the message states; an amount under 1000 is not a budget ("talle 50")."""
    text = plain(message)
    found = re.search(r"\$\s?(\d{1,3}(?:[.,]\d{3})+|\d+)(\s*(?:mil|k)\b)?", text)
    if not found:
        found = re.search(
            r"\b(?:hasta|maximo|tope|presupuesto(?:\s+de)?|gastar|tengo)\s+(\d{1,3}(?:[.,]\d{3})+|\d+)(\s*(?:mil|k)\b)?",
            text,
        )
    if found:
        amount = parse_money(found.group(1) + (found.group(2) or ""))
        if amount and amount >= 1000:
            reading.budget = amount


def _color(message: str, reading: Reading) -> None:
    """The color asked for the searched garment: "en verde", "algo verde", "un saco gris".

    A negated color ("que no sea azul") is not a request for it, and neither is the color of a
    garment the user drops or rejects ("no quiero el saco azul", "sin la camisa celeste").
    """
    text = plain(message)
    words = "|".join(re.escape(w) for w in sorted({plain(w) for w in COLOR_WORDS}, key=len, reverse=True))
    nouns = "|".join(noun for _, noun in GARMENT_NOUNS)
    patterns = (
        rf"\b(?:en|algo|color|tono)\s+({words})(?!\w)",
        rf"\bsaco\s+(?:de\s+color\s+)?({words})(?!\w)",
    )
    for pattern in patterns:
        for found in re.finditer(pattern, text):
            before = text[max(0, found.start() - 12):found.start()]
            if re.search(r"\bno\s+(?:sea\s+)?$", before) or "no sea" in before:
                continue
            if re.search(rf"{DROP}(?:{ARTICLE})?(?:{nouns})\s+(?:(?:de\s+)?color\s+|en\s+)?$", text[:found.start(1)]):
                continue
            reading.color = COLOR_WORDS[found.group(1)]
            return


NEGATIVE_COLOR = (
    r"\b(?:no\s+(?:sea|quiero(?:\s+(?:algo|nada))?|me\s+gusta(?:\s+el)?)|nada|sin|evit\w*|menos|ni"
    rf"|{DROP}(?:{ARTICLE})?{dict(GARMENT_NOUNS)['jacket']})"
    r"\s+(?:de\s+)?(?:color\s+)?({words})(?!\w)"
)
"""A rejected jacket color: "que no sea azul", "nada gris", or the color of the jacket dropped ("no quiero el saco azul").

A dropped shirt's or shoes' color is left out: the rejected colors filter the jackets.
"""


def _excluded_colors(message: str, reading: Reading) -> None:
    """Jacket colors the user rejects: "que no sea azul", "nada gris", "sin beige", "no quiero el saco azul"."""
    text = plain(message)
    words = "|".join(re.escape(w) for w in sorted({plain(w) for w in COLOR_WORDS}, key=len, reverse=True))
    for found in re.finditer(NEGATIVE_COLOR.format(words=words), text):
        color = COLOR_WORDS[found.group(1)]
        if color not in reading.excluded_colors:
            reading.excluded_colors.append(color)


OPTIONAL = r"\bsi\s+(?:alcanza|da|llega|sobra|queda\s+plata)\b|\bopcional\b|\bde\s+ser\s+posible\b"
ALTERNATIVE = (
    r"\b(?:otra|otro|otras|otros)\s+(?:opcion|opciones|alternativa|alternativas|saco|conjunto|combinacion)\b"
    r"|\balgo\s+(?:distinto|diferente)\b|\bmostrame\s+otr|\bno\s+me\s+convence\b"
)


CHOICE = r"\b(?:me quedo|elijo|prefiero|vamos con|quiero (?:el|la|los)|conserva|mantene|deja)\b"
"""A verb that chooses among the products shown: "me quedo con", "elijo", "vamos con"."""
NOT_A_CHOICE = r"\b(?:no\s+(?:sea|quiero|me\s+(?:gusta|convence))|otr[oa]s?|distint[oa]s?|diferentes?)\b"
"""Words that turn a choice verb into a rejection or a request for something else.

"Prefiero que el saco no sea azul" rejects a color; "prefiero otro color de saco" asks for another jacket.
"""
ANOTHER_GARMENT = r"\b(?:otr[oa]s?|distint[oa]s?|diferentes?)\s+(?:{nouns})"
""""Otras camisas", "otro saco": another one of that garment, which ``option_focus`` reads.

It asks to replace that garment only, so the rest of its clause may still choose: "me quedo con
el saco y mostrame otras camisas" chooses the jacket.
"""


def _clauses(message: str) -> list[tuple[str, bool]]:
    """The clauses of ``message`` (as ``plain`` text), each with whether it declines.

    A clause ends at a comma, a period, a semicolon, "!", "?" or a line break, and "¿" opens a
    new one: in "me quedo con el saco ¿tenés otras camisas?" the first clause still chooses. A
    clause declines when it is a question (it opens with "¿" or closes with "?") or has a
    ``NOT_A_CHOICE`` word outside an ``ANOTHER_GARMENT`` phrase.
    """
    another = ANOTHER_GARMENT.format(nouns="|".join(noun for _, noun in GARMENT_NOUNS))
    found = []
    for clause, end in re.findall(r"(¿?[^,.;!?¿\n]*)([,.;!?\n]|(?=¿)|$)", plain(message)):
        asks = clause.startswith("¿") or end == "?"
        found.append((clause, asks or re.search(NOT_A_CHOICE, re.sub(another, " ", clause)) is not None))
    return found


def choice_clauses(message: str) -> list[str]:
    """The clauses of ``message`` (as ``plain`` text) that choose a product: a ``CHOICE`` verb, and they do not decline.

    "Me quedo con el saco, pero mostrame otras camisas" chooses in its first clause; "¿me quedo
    con el saco?" asks and "prefiero que el saco no sea azul" rejects, so neither chooses.
    """
    return [clause for clause, declines in _clauses(message) if not declines and re.search(CHOICE, clause)]


def declining_clauses(message: str) -> list[str]:
    """The clauses of ``message`` (as ``plain`` text) that reject, ask for something else or ask a question.

    A product named there is not chosen: "no quiero el SAC-0451, prefiero otro".
    """
    return [clause for clause, declines in _clauses(message) if declines]


def option_focus(message: str) -> Optional[str]:
    """The garment the user asks another option of; "no quiero otra camisa" asks for none."""
    text = re.sub(rf"{NEGATION}(?:(?:cambi|muestr|mostr)\w*\s+(?:(?:otr[oa]s?|distint[oa]s?)\s+)?"
                  r"|(?:otr[oa]s?|distint[oa]s?)\s+)", " ", plain(message))
    for garment, noun in GARMENT_NOUNS:
        if re.search(rf"\b(?:opciones?\s+de\s+|alternativas?\s+de\s+"
                     rf"|(?:otr[oa]s?|distint[oa]s?)\s+color(?:es)?\s+(?:de|para)\s+(?:(?:el|la|los|las)\s+)?"
                     rf"|otr[oa]s?\s+|distint[oa]s?\s+|(?:cambiar|cambia|cambiame)\s+(?:(?:el|la|los)\s+)?){noun}", text):
            return garment
        if re.search(rf"{noun}\s+(?:en|de)\s+(?:otr[oa]|distint[oa]|diferente)\s+color\b", text):
            return garment
        if re.search(rf"\b(?:que|cual(?:es)?)\s+{noun}\s+(?:(?:combin\w*|queda\w*|va[n]?)\s+con|tene[sn]|hay|recomenda[sn])\b", text):
            return garment
        if re.search(rf"\b(?:ahora\s+(?:(?:quiero|busco|mostrame)\s+)?|y\s+que\s+tal\s+)(?:(?:un|una|unos|los)\s+)?{noun}", text):
            return garment
    return None


def option_color(message: str, garment: str, explicit_focus: bool) -> Optional[str]:
    """Read the color in the request for one category, including elliptical follow-ups."""
    text = plain(message)
    noun = dict(GARMENT_NOUNS)[garment]
    words = "|".join(re.escape(word) + "s?" for word in sorted(COLOR_WORDS, key=len, reverse=True))
    for clause in re.split(r"[.;!?\n]", text):
        named = re.search(noun, clause) if explicit_focus else None
        if named:
            color = re.match(rf"\s+(?:(?:tene[sn]|hay|en|de\s+color)\s+)*({words})(?!\w)", clause[named.end():])
        elif not explicit_focus:
            color = re.search(rf"\b(?:tene[sn]|hay|busco|quiero|mostrame|prefiero)\s+(?:(?:uno|una|unos|unas|algo|en)\s+)*({words})(?!\w)", clause)
        else:
            continue
        if color:
            word = color[1]
            return COLOR_WORDS.get(word) or COLOR_WORDS.get(word.removesuffix("s"))
    return None


def _shirt_and_alternative(message: str, reading: Reading) -> None:
    text = plain(message)
    for clause in re.split(r"[.;!?\n]", text):
        if "camisa" in clause and re.search(OPTIONAL, clause):
            reading.optional_shirt = True
    if re.search(ALTERNATIVE, text) or option_focus(message):
        reading.alternative = True


def _describe(clause: str, start: int) -> str:
    """The garment word at ``start`` and the words that qualify it ("pantalón negro de vestir").

    A ``COPULA`` and an ``OWNERSHIP_CLAUSE`` are skipped: "la camisa que tengo es celeste" -> "camisa celeste".
    """
    phrase = re.sub(r"[()]", " ", clause[start:]).split(",")[0]
    words = re.sub(rf"{OWNERSHIP_CLAUSE}|{COPULA}", " ", phrase, flags=re.IGNORECASE).split()
    kept = [words[0]] if words else []
    for word in words[1:5]:
        if plain(word) in DESCRIPTION_STOP:
            break
        kept.append(word)
    while kept and plain(kept[-1]) in {"de", "del", "la", "el"}:
        kept.pop()
    return " ".join(kept)


def _own_garments(message: str, reading: Reading) -> None:
    """The garments the user has, with their description.

    A garment to buy (or explicitly dropped), or the one shown that the user rejects, is not one the user has.
    """
    for clause in re.split(r"[.;!?\n]", message):
        lowered = clause.lower()
        for garment, pattern in OWN_GARMENT_PATTERNS.items():
            if garment in reading.wants or garment in reading.rejected_one:
                continue
            found = re.search(pattern, lowered)
            if found:
                reading.own_garments[garment] = _describe(clause, found.start())
        for garment, pattern in OWNED_SOLD_GARMENT_PATTERNS.items():
            found = re.search(pattern, plain(clause))
            if found:
                noun = re.search(r"camisa|saco", clause.lower()[found.start():])
                reading.own_garments[garment] = _describe(clause, found.start() + noun.start())


def read(message: str) -> Reading:
    """Every slot ``message`` states explicitly."""
    reading = Reading()
    _event(message, reading)
    _season(message, reading)
    _sizes(message, reading)
    _budget(message, reading)
    _color(message, reading)
    _excluded_colors(message, reading)
    _shirt_and_alternative(message, reading)
    _shirt_wish(message, reading)
    _wishes(message, reading)
    focus = option_focus(message)
    if focus == "shirt":
        reading.wants_shirt = True
    elif focus:
        reading.wants[focus] = True
    reading.light_colors = wants_light_colors(message)
    _own_garments(message, reading)
    return reading



def configure(vocabulary: dict, catalog_colors=()) -> None:
    """Replace the vocabularies (from the admin page) and learn the catalog's colors.

    ``vocabulary`` has ``color_words`` (word -> catalog color), ``size_words`` (word ->
    shirt size), ``season_months`` (month -> season) and ``other_event_words``. Every
    ``color_name`` in the catalog is also a color word, so a product loaded with a new
    color is understood without touching the rules.
    """
    global COLOR_WORDS, CATALOG_COLORS, SIZE_WORDS, SEASON_MONTHS, OTHER_EVENT_WORDS
    colors = {plain(word): color for word, color in vocabulary.get("color_words", COLOR_WORDS).items()}
    for color in catalog_colors:
        colors.setdefault(plain(color), color)
    COLOR_WORDS = colors
    CATALOG_COLORS = frozenset(colors.values())
    SIZE_WORDS = {plain(word): str(size).upper() for word, size in vocabulary.get("size_words", SIZE_WORDS).items()}
    SEASON_MONTHS = {plain(month): season for month, season in vocabulary.get("season_months", SEASON_MONTHS).items()}
    OTHER_EVENT_WORDS = tuple(plain(w) for w in vocabulary.get("other_event_words", OTHER_EVENT_WORDS) if w.strip())


OCCASION_PATTERNS = (
    ("day_wedding", rf"{WEDDING}.*{DAYTIME}"),
    ("cocktail", r"\b(?:coctel|cocktail|after(?:\s+office)?|vernissage)\b"),
    ("office", r"\b(?:oficina|entrevista|trabajo|reunion)\b"),
    ("formal", r"\b(?:gala|etiqueta|black\s+tie|cena\s+formal|graduacion|egresados)\b"),
    ("outdoor", r"\b(?:aire\s+libre|campo|jardin|quinta|playa)\b"),
    ("casual", r"\b(?:salida|fin\s+de\s+semana|casual|cumpleanos|cumple|asado)\b"),
)
"""How users name the occasions of ``src.infra.validate.OCCASIONS``, as patterns over ``plain`` text.

The contract's events stay night_wedding / other; for "other" the agent looks the event up here
and keeps the products that declare the occasion.
"""


def occasion_of(event_text: str):
    """The occasion key an event in the user's words belongs to, or None."""
    text = plain(event_text or "")
    for occasion, pattern in OCCASION_PATTERNS:
        if re.search(pattern, text):
            return occasion
    return None


OCCASION_PHRASE = {
    "cocktail": "cóctel o after office",
    "day_wedding": "casamiento de día",
    "office": "entrevista u oficina",
}
"""The guide each recognized occasion is checked against for evidence.

The user's whole phrase ("cóctel after office en diciembre") scores low against a short guide;
its occasion does not.
"""

LIGHT_COLORS = r"\b(?:algo|colores?|tonos?|saco)\s+(?:mas\s+)?clar[oa]s?\b|\bcolores?\s+claros?\b"


def wants_light_colors(message: str) -> bool:
    """"algo claro", "colores claros": the user drops a specific (dark) color for light ones."""
    return re.search(LIGHT_COLORS, plain(message)) is not None
