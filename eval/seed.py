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
    productos: dict[str, dict]   # product id -> product (all catalog groups flattened)
    guias: dict[str, dict]       # guide id -> guide
    usuarios: dict[str, dict]    # user id -> profile
    popularidad: dict[str, int]  # product id -> units sold

    def stock(self, producto_id: str, talle) -> int:
        """Units available of a product in a size (0 if unknown)."""
        producto = self.productos.get(producto_id)
        return producto["stock"].get(str(talle), 0) if producto else 0

    def tipo_fuente(self, fuente_id: str) -> str | None:
        """'ficha' or 'guia' for an id of the RAG corpus, None if it is not in it."""
        if fuente_id in self.productos:
            return "ficha"
        if fuente_id in self.guias:
            return "guia"
        return None


def _leer(ruta: Path) -> dict:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)


def cargar(data_dir: Path = DATA) -> Seed:
    catalogo = _leer(data_dir / "catalogo.json")
    productos = {p["id"]: p for grupo in catalogo.values() for p in grupo}
    guias = {g["id"]: g for g in _leer(data_dir / "guias.json")["guias"]}
    usuarios = {u["id"]: u for u in _leer(data_dir / "perfil.json")["usuarios"]}
    popularidad = _leer(data_dir / "popularidad.json")["ventas"]
    return Seed(productos=productos, guias=guias, usuarios=usuarios, popularidad=popularidad)
