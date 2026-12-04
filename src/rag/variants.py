"""Other ways of indexing the corpus, to measure them against the current one.

A sheet or a guide is a sentence or three (under 80 tokens; the model reads 128), so splitting
by size has nothing to split. What can change is *what text* gets a vector (experiment E1):
the text as it is, with the product's attributes written into it, cut into sentences, or
several representations of the same source (the multi-vector RAG of Class 2, slide 34). With
several vectors a source scores its closest one, and what is returned is still its original
text: only the way it is found changes.

``VectorIndex`` searches exactly, in memory, with the interface ``Retriever`` uses of
``CorpusIndex``. It exists to measure; the application keeps its Chroma index, which holds
the variant that passed the tuning.
"""
from __future__ import annotations

import re
from typing import Callable, Optional, Sequence

import numpy

from src.infra.corpus_index import Embedder, SearchHit, documents_from_seed
from src.infra.representations import GARMENT_NAME, OCCASION_NAMES, SEASON_NAMES, sheet_texts


def attribute_line(product: dict) -> str:
    """The catalog's attributes of a product as one sentence."""
    line = f"{GARMENT_NAME[product['type']].capitalize()} color {product['color_name']}"
    occasions = [OCCASION_NAMES[o] for o in product.get("occasions", [])]
    if occasions:
        line += " para " + ", ".join(occasions)
    return f"{line}. Temporada: {SEASON_NAMES[product['season']]}."


def sentences(text: str) -> list[str]:
    return [part.strip(" .") for part in re.split(r"(?<=\.)\s+", text) if part.strip(" .")]


def clauses(text: str) -> list[str]:
    """The parts of a guide: its heading and each rule."""
    return [part.strip(" .") for part in re.split(r"[:;]", text) if part.strip(" .")]


Representation = Callable[[dict], list[str]]
"""A product or a guide -> the texts that get a vector."""

SHEET_VARIANTS: dict[str, Representation] = {
    "description": lambda p: [p["description"]],
    "description_with_attributes": lambda p: [f"{p['description']} {attribute_line(p)}"],
    "attributes_first": lambda p: [f"{attribute_line(p)} {p['description']}"],
    "sentences": lambda p: sentences(p["description"]),
    "description_and_attributes": lambda p: [p["description"], attribute_line(p)],
    "description_and_occasions": sheet_texts,
}
GUIDE_VARIANTS: dict[str, Representation] = {
    "text": lambda g: [g["text"]],
    "clauses": lambda g: clauses(g["text"]),
    "text_and_heading": lambda g: [g["text"], clauses(g["text"])[0]],
    "text_and_clauses": lambda g: [g["text"], *clauses(g["text"])],
}
PREVIOUS_SHEETS = "description"
PREVIOUS_GUIDES = "text"
APPLIED_SHEETS = "description_and_occasions"
APPLIED_GUIDES = "text"
"""What the application indexes since the tuning (``infra.representations``)."""
PREVIOUS_SETTINGS = {
    "evidence_threshold": 0.55,
    "guides_per_query": 3,
    "facet_threshold": 0.5,
    "season_question": "qué telas usar en {season}",
    "own_garment_question": "colores que combinan con {garment}",
}
PREVIOUS_RETRIEVER = {**PREVIOUS_SETTINGS, "own_garments_in_query": True}
"""The configuration before the tuning (commit beb982c): what every experiment compares with.

Written out here so that the experiments keep reproducing after the application changes.
"""


class CachedEmbedder:
    """Embeds each distinct text once: a sweep asks the same queries many times."""

    def __init__(self, embedder: Embedder) -> None:
        self.embedder = embedder
        self.known: dict[str, list[float]] = {}

    def __call__(self, texts: list[str]) -> list[list[float]]:
        missing = list(dict.fromkeys(t for t in texts if t not in self.known))
        if missing:
            self.known.update(zip(missing, self.embedder(missing)))
        return [self.known[t] for t in texts]


class VectorIndex:
    """Exact cosine search with any number of vectors per source."""

    def __init__(self, products: Sequence[dict], guides: Sequence[dict], embedder: Embedder,
                 sheets: str = PREVIOUS_SHEETS, guide_variant: str = PREVIOUS_GUIDES) -> None:
        self.embedder = embedder
        self.documents = documents_from_seed(list(products), list(guides))
        records = {p["id"]: SHEET_VARIANTS[sheets](p) for p in products}
        records.update({g["id"]: GUIDE_VARIANTS[guide_variant](g) for g in guides})
        owners, texts = [], []
        for position, document in enumerate(self.documents):
            for text in records[document.id]:
                owners.append(position)
                texts.append(text)
        self.owners = numpy.array(owners)
        self.vectors = numpy.array(embedder(texts))

    def count(self) -> int:
        return len(self.documents)

    def search(self, query: str, k: int = 5, kind: Optional[str] = None,
               product_type: Optional[str] = None) -> list[SearchHit]:
        similarity = self.vectors @ numpy.array(self.embedder([query])[0])
        best = numpy.full(len(self.documents), -numpy.inf)
        numpy.maximum.at(best, self.owners, similarity)
        hits = []
        for position in numpy.argsort(-best, kind="stable"):
            document = self.documents[position]
            if kind and document.kind != kind:
                continue
            if product_type and document.metadata.get("type") != product_type:
                continue
            hits.append(SearchHit(document.id, document.kind, document.text, round(float(best[position]), 4)))
            if len(hits) == k:
                break
        return hits
