"""Retriever: from what the assistant understood to the sources it grounds on.

This is the ``retrieval`` stage of the pipeline (AGENTS.md). It takes the
``RequestContext`` that ``understand_request`` produced and returns what the
contract needs in ``Turn``: the standalone query (``retrieval_query``), the
sources (``retrieved_contexts``) and whether the evidence is enough.

Four design choices, each one explained in docs/RAG.md:

* Sheets are searched once per garment the user is shopping for, with the
  garment as a metadata filter (``product_type``); guides are searched without it.
* The retriever does not filter by the user's constraints (size, budget, color,
  season). The contract asks for three rankings of the *same* candidates, so the
  constraints are applied later, in the ranking stage, not here.
* Evidence is judged on the event alone (see ``evidence.py``).
* The turn's query does not name the garments the user already has: they pulled it away
  from the occasion, the season and the color (docs/RAG.md, experiment E6). Each of
  them is still asked for on its own, as a facet.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

from eval.contract import Context, RequestContext
from src.infra.corpus_index import CorpusIndex
from src.infra.representations import GARMENT_NAME, OCCASION_NAMES, SEASON_NAMES
from src.rag.evidence import EVIDENCE_THRESHOLD, has_evidence

PRIMARY_GARMENT = "jacket"
"""The garment the assistant is asked to find; the rankings are over its candidates."""

SHEETS_PER_GARMENT = 8
"""How many sheets each search brings back.

12 of the 17 sheets are jackets: 8 leaves the ranking enough candidates to find a viable one
(recall) without handing the LLM the whole catalog (precision). See docs/RAG.md.
"""
GUIDES_PER_QUERY = 3
"""How many guides each search brings back."""

FACET_THRESHOLD = 0.5
"""The cosine similarity above which the closest guide of a facet counts.

Guides are retrieved with multiple queries: one short question per facet of the request (the
event, the season, each garment the user already has). The whole request as one query is
dominated by its longest part and misses the season and color guides; a question per facet
finds them (docs/RAG.md, "Guías por faceta").
"""

EVENT_TEXT = {"night_wedding": OCCASION_NAMES["night_wedding"]}
"""The words the query is written with, here and below: the ones of the sheets' lines.

They come from ``representations.py`` so that a query and a line name the same thing the same
way. The keys are the contract's English vocabulary.
"""
SEASON_WORD = {season: SEASON_NAMES[season] for season in ("summer", "winter")}
GARMENT_WORD = GARMENT_NAME
SEASON_QUESTION = "qué telas usar en {season}"
OWN_GARMENT_QUESTION = "colores que combinan con {garment}"


@dataclass
class Retrieval:
    """What the retrieval stage hands to the rest of the pipeline."""

    query: str
    """The standalone query, for ``Turn.retrieval_query``."""
    sheets: list[Context] = field(default_factory=list)
    """Each with its similarity to ``query``."""
    guides: list[Context] = field(default_factory=list)
    """The guides closest to ``query``, plus the event and facet guides; each with its similarity to ``query``."""
    event_score: Optional[float] = None
    """Similarity of the event to its closest guide."""
    has_evidence: bool = False
    facet_guides: dict[str, Context] = field(default_factory=dict)
    """Facet -> the guide that covers it (only facets whose closest guide clears ``FACET_THRESHOLD``).

    Each keeps its similarity to its own facet question, the one the threshold judged; ``guides``
    holds the same guide scored against ``query``.
    """

    @property
    def grounding_guides(self) -> list[Context]:
        """The guides that cover some facet of the request, without repeats: what an answer cites."""
        unique: dict[str, Context] = {}
        for guide in self.facet_guides.values():
            unique.setdefault(guide.id, guide)
        return list(unique.values())

    @property
    def contexts(self) -> list[Context]:
        """Every source retrieved, closest to ``query`` first -> Turn.retrieved_contexts."""
        return sorted(self.sheets + self.guides, key=lambda c: -(c.score or 0.0))


def garments_to_search(context: RequestContext) -> list[str]:
    """Search sized garments, with a jacket fallback for standalone retrieval without sizes."""
    selected = [g for g in context.sizes if g not in context.own_garments]
    return sorted(selected, key=lambda garment: garment != PRIMARY_GARMENT) or (
        [] if PRIMARY_GARMENT in context.own_garments else [PRIMARY_GARMENT]
    )


def event_phrase(context: RequestContext, event_text: str = "") -> str:
    """The event in the user's words: the modeled one, or ``event_text`` for any other."""
    return event_text.strip() or EVENT_TEXT.get(context.event or "", "")


def build_query(
    context: RequestContext, event_text: str = "", own_descriptions: Sequence[str] = (), *, with_own: bool = False
) -> str:
    """The standalone query of the turn: what is searched and for what.

    Standalone means it can be understood without the conversation: what the user
    said in an earlier turn is already in ``context`` (accumulated by the agent).
    The garments the user already has stay out of the query unless ``with_own`` asks for them
    (the tuning compares both); either way they are not searched, and their facets ask for
    their guides.
    """
    parts = [" y ".join(GARMENT_WORD.get(g, g) for g in garments_to_search(context))]
    event = event_phrase(context, event_text)
    if event:
        parts.append(f"para {event}")
    if context.season:
        parts.append(f"en {SEASON_WORD[context.season]}")
    own = list(own_descriptions) or [GARMENT_WORD.get(g, g) for g in context.own_garments]
    if own and with_own:
        parts.append("con " + " y ".join(own))
    if context.color:
        parts.append(f"color {context.color}")
    return " ".join(parts)


def facet_queries(
    context: RequestContext,
    event_text: str = "",
    own_descriptions: Sequence[str] = (),
    season_question: str = SEASON_QUESTION,
    own_garment_question: str = OWN_GARMENT_QUESTION,
) -> dict[str, str]:
    """One short question per facet of the request: ``{facet: query}``.

    Facets: ``event``, ``season`` and one ``own:<description>`` per garment the
    user already has. Each one is searched alone among the guides.
    """
    queries: dict[str, str] = {}
    event = event_phrase(context, event_text)
    if event:
        queries["event"] = event
    if context.season:
        queries["season"] = season_question.format(season=SEASON_WORD[context.season])
    own = list(own_descriptions) or [GARMENT_WORD.get(g, g) for g in context.own_garments]
    for description in own:
        queries[f"own:{description}"] = own_garment_question.format(garment=description)
    return queries


class Retriever:
    def __init__(
        self,
        index: CorpusIndex,
        sheets_per_garment: int = SHEETS_PER_GARMENT,
        guides_per_query: int = GUIDES_PER_QUERY,
        evidence_threshold: float = EVIDENCE_THRESHOLD,
        facet_threshold: float = FACET_THRESHOLD,
        season_question: str = SEASON_QUESTION,
        own_garment_question: str = OWN_GARMENT_QUESTION,
        own_garments_in_query: bool = False,
    ) -> None:
        self.index = index
        self.sheets_per_garment = sheets_per_garment
        self.guides_per_query = guides_per_query
        self.evidence_threshold = evidence_threshold
        self.facet_threshold = facet_threshold
        self.season_question = season_question
        self.own_garment_question = own_garment_question
        self.own_garments_in_query = own_garments_in_query

    def search(
        self, query: str, k: int = 5, kind: Optional[str] = None, product_type: Optional[str] = None
    ) -> list[Context]:
        """The ``k`` closest sources to a free-text query, as contract ``Context`` objects."""
        return [
            Context(id=hit.id, kind=hit.kind, text=hit.text, score=hit.score)
            for hit in self.index.search(query, k=k, kind=kind, product_type=product_type)
        ]

    def find(
        self, query: str, source_id: str, kind: str, product_type: Optional[str] = None
    ) -> Optional[Context]:
        """The source ``source_id`` with its similarity to ``query``; ``None`` when the index lacks it."""
        hits = self.search(query, self.index.count(), kind=kind, product_type=product_type)
        return next((hit for hit in hits if hit.id == source_id), None)

    def retrieve(
        self, context: RequestContext, event_text: str = "", own_descriptions: Sequence[str] = ()
    ) -> Retrieval:
        """Retrieve the sources for one turn.

        ``context`` is what the assistant understood so far. ``event_text`` is the
        user's own words for an event the catalog does not model (``context.event ==
        "other"``). ``own_descriptions`` describe the garments the user already has
        ("pantalón negro de vestir"); without them the garment types are used.

        The guide that covers the event is always among the sources that can be cited. Each
        facet keeps its closest guide only when it is close enough; the event facet reuses the
        event search, and an event without evidence covers nothing.
        """
        query = build_query(context, event_text, own_descriptions, with_own=self.own_garments_in_query)

        sheets: list[Context] = []
        for garment in garments_to_search(context):
            sheets += self.search(query, self.sheets_per_garment, kind="sheet", product_type=garment)

        ranked = self.search(query, self.index.count(), kind="guide")
        guides = ranked[: self.guides_per_query]
        by_query = {guide.id: guide for guide in ranked}

        event = event_phrase(context, event_text)
        event_hits = self.search(event, 1, kind="guide") if event else []
        event_score = event_hits[0].score if event_hits else None
        if event_hits and event_hits[0].id not in {g.id for g in guides}:
            guides.append(by_query[event_hits[0].id])

        evidence = has_evidence(event_score, self.evidence_threshold)
        facet_guides: dict[str, Context] = {}
        questions = facet_queries(
            context, event_text, own_descriptions, self.season_question, self.own_garment_question
        )
        for facet, facet_query in questions.items():
            if facet == "event":
                hits = event_hits if evidence else []
            else:
                hits = self.search(facet_query, 1, kind="guide")
            if hits and (hits[0].score or 0.0) >= self.facet_threshold:
                facet_guides[facet] = hits[0]
                if hits[0].id not in {g.id for g in guides}:
                    guides.append(by_query[hits[0].id])

        return Retrieval(
            query=query,
            sheets=sheets,
            guides=guides,
            event_score=event_score,
            has_evidence=evidence,
            facet_guides=facet_guides,
        )
