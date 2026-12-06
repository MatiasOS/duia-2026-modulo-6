"""The labeled set the retriever is tuned on, built from ``data/`` and ``data/full/``.

Nothing here comes from the benchmark: ``eval/fixtures/`` is the evaluation's ground truth and
``src/`` does not read it. Four kinds of labels:

* sheet requests, generated from the catalog: garment x occasion x season, plus one color. A
  product is graded by the properties it meets (the idea of ADR-0005), so no label is written by
  hand;
* guide queries, written by hand, one correct guide each;
* facet requests: a whole request and the guides that justify each of its parts;
* event phrases, covered by a guide of the corpus or not, to place the evidence threshold.

Every item belongs to ``tune`` or ``holdout``. Parameters are chosen on ``tune``; ``holdout`` is
read once, to check the choice (Class 1, slide 53: the test set is used only once). An item's
side comes from a hash of the seed and its key (``split_keys``), so a request keeps it in both
corpora, across its paraphrases and whatever else is added to the set. A new round needs new
items to hold out: the ones here have been read.
"""
from __future__ import annotations

import hashlib
import random
import statistics
from dataclasses import dataclass
from typing import Iterable, Optional, Sequence

from eval.contract import RequestContext
from src.infra.validate import OCCASIONS
from src.rag.retriever import build_query
from src.rag.sample_queries import GUIDE_QUERIES

SEED = 42
HOLDOUT_SHARE = 0.3
TUNE = "tune"
HOLDOUT = "holdout"

SEASONS = ("summer", "winter")

OCCASION_TEXT = {
    "night_wedding": ("un", "casamiento de noche"),
    "day_wedding": ("un", "casamiento de día"),
    "cocktail": ("un", "cóctel o after office"),
    "office": ("una", "entrevista u oficina"),
    "outdoor": ("un", "evento al aire libre"),
    "casual": ("una", "salida casual"),
    "formal": ("un", "evento formal"),
}
"""Occasion -> (article, phrase). The phrases of the occasions the agent maps are the agent's
(``src.agent.rules.OCCASION_PHRASE``; a test compares them)."""

GARMENT_ASK = {
    "jacket": ("un saco", "saco"),
    "shirt": ("una camisa", "camisa"),
    "trousers": ("un pantalón", "pantalón"),
    "shoes": ("unos zapatos", "zapatos"),
}
SEASON_NAME = {"summer": "verano", "winter": "invierno"}
SEASON_WEATHER = {"summer": "con calor", "winter": "con frío"}

NEW_GUIDE_QUERIES = [
    ("¿Cómo se viste un invitado a un casamiento a la noche?", "GUIA-07"),
    ("Mi pantalón es negro, ¿qué tonos le van bien arriba?", "GUIA-12"),
    ("Para diciembre quiero una tela que no dé calor", "GUIA-03"),
    ("Hace mucho frío, ¿qué materiales abrigan?", "GUIA-09"),
    ("Me llamaron para una entrevista laboral", "GUIA-01"),
    ("Festejo al mediodía en un jardín, ¿qué me pongo?", "GUIA-05"),
    ("Tragos con compañeros al salir de la oficina, ¿voy de corbata?", "GUIA-15"),
    ("Plan informal de domingo, nada de saco", "GUIA-18"),
    ("La invitación dice etiqueta, ¿qué uso?", "GUIA-20"),
    ("¿Cuándo corresponde usar smoking?", "GUIA-20"),
    ("Fiesta black tie, ¿qué llevo puesto?", "GUIA-20"),
    ("Compré un saco negro, ¿con qué camisa va?", "GUIA-21"),
    ("¿El saco negro queda bien de noche?", "GUIA-21"),
    ("¿Marrón combina con un saco negro?", "GUIA-21"),
    ("Se casan al mediodía, ¿qué colores uso?", "GUIA-22"),
    ("Ropa de invitado para un casamiento de día", "GUIA-22"),
    ("¿Va smoking en un casamiento a la tarde?", "GUIA-22"),
    ("Fiesta de noche en pleno invierno, ¿qué color de saco?", "GUIA-23"),
    ("¿Terciopelo bordó para una fiesta en julio?", "GUIA-23"),
    ("Evento nocturno con frío, quiero verme elegante", "GUIA-23"),
    ("¿Qué color de camisa es el más versátil?", "GUIA-24"),
    ("¿Puedo usar una camisa a cuadros de noche?", "GUIA-24"),
    ("¿Queda bien una camisa rosa?", "GUIA-24"),
    ("¿Qué pantalón me pongo con un saco oscuro?", "GUIA-25"),
    ("¿Chino beige o pantalón de vestir?", "GUIA-25"),
    ("Dudo entre pantalón gris carbón y chino", "GUIA-25"),
    ("¿Qué calzado va con ropa de noche?", "GUIA-26"),
    ("¿Se puede ir en zapatillas a un casamiento?", "GUIA-26"),
    ("¿Mocasines o zapatos Derby?", "GUIA-26"),
]

FACETS = [
    ("night_wedding", "summer", ("pantalón negro de vestir",), (("GUIA-07",), ("GUIA-03",), ("GUIA-12", "GUIA-25"))),
    ("night_wedding", "winter", (), (("GUIA-07",), ("GUIA-09",))),
    ("night_wedding", "winter", ("saco negro",), (("GUIA-07",), ("GUIA-09",), ("GUIA-21",))),
    ("night_wedding", "summer", ("zapatos Derby marrones",), (("GUIA-07",), ("GUIA-03",), ("GUIA-26",))),
    ("night_wedding", "winter", ("pantalón gris carbón",), (("GUIA-07",), ("GUIA-09",), ("GUIA-25",))),
    ("office", "summer", (), (("GUIA-01",), ("GUIA-03",))),
    ("office", "winter", ("pantalón negro",), (("GUIA-01",), ("GUIA-09",), ("GUIA-12", "GUIA-25"))),
    ("day_wedding", "summer", (), (("GUIA-22",), ("GUIA-03",))),
    ("day_wedding", "summer", ("pantalón chino beige",), (("GUIA-22",), ("GUIA-03",), ("GUIA-25",))),
    ("cocktail", "winter", (), (("GUIA-15",), ("GUIA-09",))),
    ("cocktail", "summer", ("camisa rosa",), (("GUIA-15",), ("GUIA-03",), ("GUIA-24",))),
    ("casual", "summer", (), (("GUIA-18",), ("GUIA-03",))),
    ("casual", "winter", ("camisa a cuadros",), (("GUIA-18",), ("GUIA-09",), ("GUIA-24",))),
    ("outdoor", "summer", ("pantalón beige",), (("GUIA-05",), ("GUIA-03",), ("GUIA-25",))),
]
"""(occasion, season, own garments, required parts). Each part is a tuple of acceptable guides;
a part with none of its guides in the corpus is not required there."""

_NIGHT = ("GUIA-07", "GUIA-20")
EVENTS = [
    ("casamiento de noche", _NIGHT, False),
    ("boda de noche", _NIGHT, False),
    ("boda nocturna", _NIGHT, False),
    ("fiesta de casamiento a la noche", _NIGHT, False),
    ("entrevista de trabajo", ("GUIA-01",), False),
    ("entrevista laboral", ("GUIA-01",), False),
    ("primer día en la oficina", ("GUIA-01",), False),
    ("reunión en la oficina", ("GUIA-01",), False),
    ("evento de día al aire libre", ("GUIA-05",), False),
    ("almuerzo al aire libre", ("GUIA-05",), False),
    ("picnic de día en un parque", ("GUIA-05",), False),
    ("salida casual de fin de semana", ("GUIA-18",), False),
    ("salida informal un sábado", ("GUIA-18",), False),
    ("asado de fin de semana con amigos", ("GUIA-18",), False),
    ("after office con compañeros", ("GUIA-15",), False),
    ("fiesta de gala", ("GUIA-20",), False),
    ("evento black tie", ("GUIA-20",), False),
    ("casamiento de día", ("GUIA-22",), False),
    ("casamiento al mediodía", ("GUIA-22",), False),
    ("fiesta de invierno a la noche", ("GUIA-23",), False),
    ("funeral", (), False),
    ("recital de rock", (), False),
    ("partido de fútbol con amigos", (), False),
    ("excursión de trekking en la montaña", (), False),
    ("bautismo en una iglesia", (), False),
    ("carrera de maratón", (), False),
    ("fiesta de egresados en un salón", (), False),
    ("clase de yoga", (), False),
    ("día de pesca", (), False),
    ("mudanza de un departamento", (), False),
    ("festival de música electrónica", (), False),
    ("visita al dentista", (), False),
    ("partido de pádel", (), False),
    ("campamento en la sierra", (), False),
    ("carnaval en la calle", (), False),
    ("torneo de golf", (), False),
    ("cumpleaños infantil en un pelotero", (), False),
    ("entrenamiento en el gimnasio", (), False),
    ("cóctel", ("GUIA-15",), True),
    ("cóctel después de la oficina", ("GUIA-15",), True),
    ("cóctel o after office", ("GUIA-15",), True),
    ("casamiento de día en el campo", ("GUIA-22",), True),
    ("boda civil por la mañana", ("GUIA-22",), True),
    ("cena de trabajo formal", (), True),
    ("cena de aniversario", (), True),
    ("acto de graduación universitaria", (), True),
    ("fiesta de fin de año de la empresa", (), True),
    ("cumpleaños de quince", (), True),
]
"""(phrase, guides that cover it, borderline). Borderline phrases are the ones where the
similarity can mislead: too short, or close to a covered event."""


@dataclass(frozen=True)
class SheetRequest:
    key: str
    garment: str
    occasion: str
    season: str
    color: Optional[str]
    size: str
    budget: int
    split: str
    queries: dict
    """Phrasing -> query: ``agent`` is what the agent sends; ``ask`` and ``casual`` are paraphrases."""
    grades: dict
    """Sheet id -> 0 when the occasion does not match, else 1 + season match + color match."""
    relevant: frozenset
    """The sheets that meet every property asked for."""
    viable: frozenset
    """The relevant sheets with stock in ``size`` and a price within ``budget``."""

    @property
    def cell(self) -> str:
        """Garment, occasion and season: the unit the split and the resampling work on.

        The request with a color and the one without share it, so they are not independent.
        """
        return f"{self.garment}|{self.occasion}|{self.season}"


@dataclass(frozen=True)
class GuideQuery:
    query: str
    guide_id: str
    split: str


@dataclass(frozen=True)
class FacetRequest:
    occasion: str
    season: str
    own: tuple
    required: tuple
    split: str

    @property
    def context(self) -> RequestContext:
        event = "night_wedding" if self.occasion == "night_wedding" else "other"
        return RequestContext(event=event, season=self.season, sizes={"jacket": 50})

    @property
    def event_text(self) -> str:
        return "" if self.occasion == "night_wedding" else OCCASION_TEXT[self.occasion][1]


@dataclass(frozen=True)
class EventPhrase:
    text: str
    expected: tuple
    """The guides of the corpus that cover the phrase."""
    borderline: bool
    split: str

    @property
    def covered(self) -> bool:
        return bool(self.expected)


def _position(seed: int, key: str) -> float:
    """A number in [0, 1) fixed by ``seed`` and ``key``."""
    digest = hashlib.sha256(f"{seed}|{key}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2 ** 64


def split_keys(keys: Iterable[str], seed: int = SEED) -> dict[str, str]:
    """Key -> ``tune`` or ``holdout``, about ``HOLDOUT_SHARE`` of them held out.

    The side of a key comes from a hash of the seed and the key alone: it is the same in both
    corpora and it does not move when keys are added. The first round shuffled the whole list
    instead (``docs/RAG.md``, "Cómo repetirlo").
    """
    return {key: HOLDOUT if _position(seed, key) < HOLDOUT_SHARE else TUNE for key in keys}


def _queries(garment: str, size: str, occasion: str, season: str, color: Optional[str]) -> dict[str, str]:
    article, phrase = OCCASION_TEXT[occasion]
    asked, noun = GARMENT_ASK[garment]
    night = occasion == "night_wedding"
    context = RequestContext(
        event="night_wedding" if night else "other", season=season, sizes={garment: size}, color=color
    )
    ask = f"Busco {asked} para {article} {phrase}, es en {SEASON_NAME[season]}"
    casual = f"¿Qué {noun} me pongo para {article} {phrase} {SEASON_WEATHER[season]}?"
    return {
        "agent": build_query(context, "" if night else phrase),
        "ask": ask + (f", en color {color}" if color else ""),
        "casual": casual + (f" Quiero algo {color}." if color else ""),
    }


def _grade(product: dict, occasion: str, season: str, color: Optional[str]) -> int:
    if occasion not in product.get("occasions", []):
        return 0
    return 1 + (product["season"] in (season, "all")) + (color is not None and product["color_name"] == color)


def _sheet_request(items: Sequence[dict], garment: str, occasion: str, season: str, color: Optional[str],
                   draw: random.Random, split: str) -> SheetRequest:
    grades = {p["id"]: _grade(p, occasion, season, color) for p in items}
    top = 2 if color is None else 3
    relevant = [p for p in items if grades[p["id"]] == top]
    stocked = sorted({size for p in relevant for size, units in p["stock"].items() if units > 0})
    size = draw.choice(stocked or sorted({size for p in items for size in p["stock"]}))
    in_size = [p for p in relevant if p["stock"].get(size, 0) > 0]
    budget = statistics.median_low(p["price"] for p in in_size or relevant)
    viable = [p["id"] for p in in_size if p["price"] <= budget]
    return SheetRequest(
        key=f"{garment}|{occasion}|{season}|{color or '-'}",
        garment=garment,
        occasion=occasion,
        season=season,
        color=color,
        size=size,
        budget=budget,
        split=split,
        queries=_queries(garment, size, occasion, season, color),
        grades=grades,
        relevant=frozenset(p["id"] for p in relevant),
        viable=frozenset(viable),
    )


def sheet_requests(products: Sequence[dict], seed: int = SEED) -> list[SheetRequest]:
    """A request per garment, occasion and season the catalog offers, without and with a color.

    Size and color are drawn with a generator seeded by the request, so the set does not change
    between runs. The size is one some relevant sheet has in stock, and the budget is the median
    price of those, so that something is viable and not everything relevant is.
    """
    requests = []
    for garment in sorted({p["type"] for p in products}):
        items = [p for p in products if p["type"] == garment]
        asked = [
            (occasion, season)
            for occasion in OCCASIONS
            for season in SEASONS
            if any(_grade(p, occasion, season, None) == 2 for p in items)
        ]
        splits = split_keys((f"{garment}|{o}|{s}" for o, s in asked), seed)
        for occasion, season in asked:
            draw = random.Random(f"{seed}|{garment}|{occasion}|{season}")
            colors = sorted({p["color_name"] for p in items if _grade(p, occasion, season, None) == 2})
            for color in (None, draw.choice(colors)):
                requests.append(_sheet_request(items, garment, occasion, season, color, draw,
                                               splits[f"{garment}|{occasion}|{season}"]))
    return requests


def guide_queries(guide_ids: set, seed: int = SEED) -> list[GuideQuery]:
    """The queries whose guide is in the corpus.

    ``sample_queries.GUIDE_QUERIES`` already calibrated the current values, so they stay in
    ``tune``: the holdout is made only of queries no parameter has seen.
    """
    splits = split_keys((query for query, _ in NEW_GUIDE_QUERIES), seed)
    labeled = [(q, g, TUNE) for q, g in GUIDE_QUERIES] + [(q, g, splits[q]) for q, g in NEW_GUIDE_QUERIES]
    return [GuideQuery(q, g, split) for q, g, split in labeled if g in guide_ids]


def facet_requests(guide_ids: set, seed: int = SEED) -> list[FacetRequest]:
    """The facet requests with the parts the corpus can justify."""
    keys = [f"{o}|{s}|{'+'.join(own)}" for o, s, own, _ in FACETS]
    splits = split_keys(keys, seed)
    requests = []
    for key, (occasion, season, own, parts) in zip(keys, FACETS):
        present = tuple(tuple(g for g in part if g in guide_ids) for part in parts)
        requests.append(FacetRequest(occasion, season, own, tuple(p for p in present if p), splits[key]))
    return requests


def event_phrases(guide_ids: set, seed: int = SEED) -> list[EventPhrase]:
    """Every event phrase, labeled against the corpus."""
    splits = split_keys((text for text, _, _ in EVENTS), seed)
    return [
        EventPhrase(text, tuple(g for g in guides if g in guide_ids), borderline, splits[text])
        for text, guides, borderline in EVENTS
    ]
