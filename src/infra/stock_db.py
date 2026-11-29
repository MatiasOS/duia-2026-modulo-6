"""Structured stock base (SQLite): the source of truth for size, stock and price.

``StockDB.check_stock(sku, size)`` is the stock tool of the contract
(docs/CONTRACT.md): ``(sku, size) -> {"stock": int, "price": int}``.

The base is generated from ``data/catalog.json`` and rebuilt from scratch every
time. It does not follow later edits to the seed by itself: the build records the
catalog it came from in the storage manifest (``src/infra/manifest.py``), and the
assistant refuses to start on a base that no longer matches ``DATA_DIR``. The agent
opens it read-only; the read-only guarantee comes from the connection, not from a prompt.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE products (
    sku                TEXT PRIMARY KEY,
    type               TEXT NOT NULL,
    name               TEXT NOT NULL,
    color_name         TEXT NOT NULL,
    color_hex          TEXT NOT NULL,
    price              INTEGER NOT NULL CHECK (price >= 0),
    season             TEXT NOT NULL,
    image              TEXT NOT NULL DEFAULT '',
    occasions          TEXT NOT NULL DEFAULT ''
);
CREATE TABLE stock (
    sku   TEXT NOT NULL REFERENCES products (sku),
    size  TEXT NOT NULL,
    units INTEGER NOT NULL CHECK (units >= 0),
    PRIMARY KEY (sku, size)
) WITHOUT ROWID;
"""


class UnknownProductError(KeyError):
    """The sku is not in the catalog. It is never reported as price 0."""


def build_stock_db(db_path: Path, products: list[dict]) -> None:
    """(Re)create the base at ``db_path`` from the seed products.

    The file is written aside and swapped in, so a failed build leaves the
    previous base untouched.
    """
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    partial = db_path.with_name(db_path.name + ".partial")
    partial.unlink(missing_ok=True)
    connection = sqlite3.connect(partial)
    try:
        connection.executescript(SCHEMA)
        for product in products:
            connection.execute(
                "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    product["id"],
                    product["type"],
                    product["name"],
                    product["color_name"],
                    product["color"],
                    product["price"],
                    product["season"],
                    product.get("image") or "",
                    ",".join(product.get("occasions") or []),
                ),
            )
            connection.executemany(
                "INSERT INTO stock VALUES (?, ?, ?)",
                [(product["id"], str(size), units) for size, units in product["stock"].items()],
            )
        connection.commit()
    except BaseException:
        connection.close()
        partial.unlink(missing_ok=True)
        raise
    connection.close()
    os.replace(partial, db_path)


def _product_columns(connection: sqlite3.Connection) -> set[str]:
    return {row[1] for row in connection.execute("PRAGMA table_info(products)")}


def schema_is_current(db_path: Path) -> bool:
    """False for a base built by another version (its products columns differ from ``SCHEMA``'s): rebuild it.

    A column added since is missing, and a column dropped since is still there, next to data
    from the catalog of that version.
    """
    current = sqlite3.connect(":memory:")
    current.executescript(SCHEMA)
    expected = _product_columns(current)
    current.close()
    try:
        connection = sqlite3.connect(f"{Path(db_path).resolve().as_uri()}?mode=ro", uri=True)
        columns = _product_columns(connection)
        connection.close()
    except sqlite3.Error:
        return False
    return columns == expected


class StockDB:
    """Read-only access to the stock base."""

    def __init__(self, db_path: Path) -> None:
        """Open the base read-only, shared across threads.

        The API serves turns from a thread pool (``check_same_thread=False``); the connection is
        read-only, so sharing it across threads is safe.
        """
        db_path = Path(db_path).resolve()
        if not db_path.is_file():
            raise FileNotFoundError(f"stock base not found: {db_path} (build it with `python3 -m src.infra.build`)")
        if not schema_is_current(db_path):
            raise RuntimeError(f"stock base {db_path} was built by an older version: "
                               "rebuild it with `python -m src.infra.build` (or `python run.py --rebuild`)")
        self._connection = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True, check_same_thread=False)

    def check_stock(self, sku: str, size: Any) -> dict[str, int]:
        """Units available and unit price of a product in a size.

        A known product in a size it does not have gives ``stock`` 0. An unknown
        sku raises ``UnknownProductError``. ``size`` may be an int or a str.
        """
        row = self._connection.execute(
            "SELECT p.price, COALESCE(s.units, 0) FROM products p "
            "LEFT JOIN stock s ON s.sku = p.sku AND s.size = ? WHERE p.sku = ?",
            (str(size), sku),
        ).fetchone()
        if row is None:
            raise UnknownProductError(sku)
        price, units = row
        return {"stock": units, "price": price}

    def product(self, sku: str) -> dict[str, Any]:
        """The catalog facts of a product (no stock): type, name, color, price, season and occasions.

        The agent judges a candidate's constraints with these facts, read from the
        structured base rather than from the free text of the product sheet.
        """
        row = self._connection.execute(
            "SELECT sku, type, name, color_name, color_hex, price, season, image, occasions "
            "FROM products WHERE sku = ?",
            (sku,),
        ).fetchone()
        if row is None:
            raise UnknownProductError(sku)
        keys = ("id", "type", "name", "color_name", "color_hex", "price", "season", "image", "occasions")
        product = dict(zip(keys, row))
        product["occasions"] = [o for o in product["occasions"].split(",") if o]
        return product

    def colors(self) -> list[str]:
        """Every color name in the catalog (the rule reader learns them as color words)."""
        return [r[0] for r in self._connection.execute("SELECT DISTINCT color_name FROM products")]

    def sizes(self, sku: str) -> dict[str, int]:
        """Every size of a product with units in stock: ``{"48": 1, "50": 3}``.

        Used to tell the user which sizes exist when theirs is sold out.
        """
        rows = self._connection.execute(
            "SELECT size, units FROM stock WHERE sku = ? AND units > 0", (sku,)
        ).fetchall()
        return {size: units for size, units in rows}

    def describe(self) -> dict[str, int]:
        """Row counts, for health checks."""
        return {
            "products": self._connection.execute("SELECT COUNT(*) FROM products").fetchone()[0],
            "stock_rows": self._connection.execute("SELECT COUNT(*) FROM stock").fetchone()[0],
        }

    def close(self) -> None:
        self._connection.close()

    def __enter__(self) -> "StockDB":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()
