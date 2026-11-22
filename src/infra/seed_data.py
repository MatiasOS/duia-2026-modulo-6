"""Reads the shared seed in ``data/`` as plain dictionaries.

This is the only input of the storage layer. It does not use ``eval/``.
"""
from __future__ import annotations

import json
from pathlib import Path


def _read(path: Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_products(data_dir: Path) -> list[dict]:
    """Every catalog product (all groups flattened), in file order."""
    catalog = _read(data_dir / "catalog.json")
    return [product for group in catalog.values() for product in group]


def load_guides(data_dir: Path) -> list[dict]:
    """Every style guide, in file order."""
    return _read(data_dir / "guides.json")["guides"]
