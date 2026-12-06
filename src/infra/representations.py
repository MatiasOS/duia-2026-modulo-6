"""The texts a source is found by: what gets a vector in the RAG index.

A guide is indexed by its text. A product sheet gets several vectors (multi-vector RAG,
Class 2, slide 34): its description and one short line per occasion it is for, written from
the catalog's attributes. A sheet is found by its closest vector and is always returned with
its description.

The lines are there because the descriptions seldom say the season and name only some of the
occasions a product declares; the measurements are in ``docs/RAG.md`` (experiment E1).
Every vocabulary here covers the one ``validate.py`` accepts (tests compare them).
"""
from __future__ import annotations

GARMENT_NAME = {"jacket": "saco", "shirt": "camisa", "trousers": "pantalón", "shoes": "zapatos"}
"""Spanish, here and below: the users and the corpus are. The retriever writes its queries with these words."""
SEASON_NAMES = {"summer": "verano", "winter": "invierno", "all": "verano e invierno"}
OCCASION_NAMES = {
    "night_wedding": "casamiento de noche",
    "day_wedding": "casamiento de día",
    "cocktail": "cóctel",
    "office": "oficina y entrevistas",
    "outdoor": "aire libre",
    "casual": "uso casual",
    "formal": "eventos formales",
}


def occasion_line(product: dict, occasion: str) -> str:
    """One short sentence for one occasion of a product."""
    return (f"{GARMENT_NAME[product['type']].capitalize()} {product['color_name']} para "
            f"{OCCASION_NAMES[occasion]}, {SEASON_NAMES[product['season']]}")


def sheet_texts(product: dict) -> list[str]:
    """The description and a line per occasion."""
    return [product["description"]] + [occasion_line(product, o) for o in product.get("occasions", [])]
