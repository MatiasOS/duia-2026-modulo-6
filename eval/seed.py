"""Loader for the shared deterministic seed in ``data/`` (ADR-0003).

The seed is the single source of truth for what exists and what it costs. The
oracle, the conformance checks and the mock all read it through here.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"


@dataclass(frozen=True)
class Seed:
    products: dict[str, dict]
    """Product id -> product (all catalog groups flattened)."""
    guides: dict[str, dict]
    """Guide id -> guide."""
    users: dict[str, dict]
    """User id -> profile."""
    popularity: dict[str, int]
    """Product id -> units sold."""

    def stock(self, product_id: str, size) -> int:
        """Units available of a product in a size (0 if unknown)."""
        product = self.products.get(product_id)
        return product["stock"].get(str(size), 0) if product else 0

    def source_kind(self, source_id: str) -> str | None:
        """'sheet' or 'guide' for an id of the RAG corpus, None if it is not in it."""
        if source_id in self.products:
            return "sheet"
        if source_id in self.guides:
            return "guide"
        return None


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load(data_dir: Path = DATA) -> Seed:
    catalog = _read(data_dir / "catalog.json")
    products = {p["id"]: p for group in catalog.values() for p in group}
    guides = {g["id"]: g for g in _read(data_dir / "guides.json")["guides"]}
    users = {u["id"]: u for u in _read(data_dir / "profiles.json")["users"]}
    popularity = _read(data_dir / "popularity.json")["units_sold"]
    return Seed(products=products, guides=guides, users=users, popularity=popularity)
