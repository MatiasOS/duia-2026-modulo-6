"""Structured stock base (SQLite): the source of truth for size, stock and price.

``StockDB.check_stock(sku, size)`` is the stock tool of the contract
(docs/CONTRACT.md): ``(sku, size) -> {"stock": int, "price": int}``.

The base is generated from ``data/catalog.json`` and rebuilt from scratch every
time, so it never drifts from the seed. The agent opens it read-only; the
read-only guarantee comes from the connection, not from a prompt.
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
    fits_night_wedding INTEGER NOT NULL CHECK (fits_night_wedding IN (0, 1)),
    season             TEXT NOT NULL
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
                "INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    product["id"],
                    product["type"],
                    product["name"],
                    product["color_name"],
                    product["color"],
                    product["price"],
                    int(bool(product["fits_night_wedding"])),
                    product["season"],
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


class StockDB:
    """Read-only access to the stock base."""

    def __init__(self, db_path: Path) -> None:
        db_path = Path(db_path).resolve()
        if not db_path.is_file():
            raise FileNotFoundError(f"stock base not found: {db_path} (build it with `python3 -m src.infra.build`)")
        self._connection = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)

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
