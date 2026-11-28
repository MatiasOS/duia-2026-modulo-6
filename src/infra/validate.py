"""Checks ``data/`` before it is loaded: ``python -m src.infra.validate``.

Adding a product or a guide is editing a JSON file; a typo there (a size with no
stock count, a season the agent does not know, a repeated id) would otherwise
surface as a wrong answer much later. ``src.infra.build`` runs these checks
first and refuses to build on an error. Warnings do not stop the build.

What it checks:

* ``catalog.json``: unique ids with the store's prefixes (``SAC-``, ``CAM-``),
  a known garment type, a positive integer price, stock as ``{size: units >= 0}``,
  a known season, a boolean occasion flag, a ``#RRGGBB`` color and a description
  (it is what the RAG indexes).
* ``guides.json``: unique ``GUIA-`` ids and a non-empty text.
* ``popularity.json`` and ``profiles.json``: they only name products and colors
  that exist.
"""
from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

GARMENT_TYPES = ("jacket", "shirt", "trousers", "shoes")
"""The same as ``eval.contract.GARMENTS``."""
SEASONS = ("summer", "winter", "all")
"""``eval.contract.SEASONS``, plus ``"all"`` for all-year footwear."""
ID_PREFIX = {"jacket": "SAC-", "shirt": "CAM-", "trousers": "PAN-", "shoes": "ZAP-"}
GUIDE_ID = re.compile(r"^GUIA-\d+$")
PRODUCT_ID = re.compile(r"^[A-Z]{3}-\d{3,}$")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
SHIRT_SIZES = {"XS", "S", "M", "L", "XL", "XXL"}
REQUIRED = ("id", "type", "name", "color", "color_name", "price", "stock", "fits_night_wedding", "season",
            "description")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _read(path: Path, report: Report):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        report.errors.append(f"{path.name}: missing")
    except json.JSONDecodeError as e:
        report.errors.append(f"{path.name}: invalid JSON at line {e.lineno}: {e.msg}")
    return None


def _is_text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _check_product(product: dict, report: Report) -> None:
    pid = product.get("id", "<no id>")
    missing = [key for key in REQUIRED if key not in product]
    if missing:
        report.errors.append(f"{pid}: missing fields {missing}")
        return
    for text_field in ("name", "description"):
        if not _is_text(product[text_field]):
            report.errors.append(f"{pid}: {text_field} must be a non-empty string")
    if not PRODUCT_ID.match(str(pid)):
        report.errors.append(f"{pid}: id must look like SAC-0123")
    garment = product["type"]
    if garment not in GARMENT_TYPES:
        report.errors.append(f"{pid}: type {garment!r} not in {GARMENT_TYPES}")
    elif garment in ID_PREFIX and not str(pid).startswith(ID_PREFIX[garment]):
        report.warnings.append(f"{pid}: a {garment} usually has the prefix {ID_PREFIX[garment]}")
    if not isinstance(product["price"], int) or isinstance(product["price"], bool) or product["price"] <= 0:
        report.errors.append(f"{pid}: price must be a positive integer (pesos, no separators)")
    stock = product["stock"]
    if not isinstance(stock, dict) or not stock:
        report.errors.append(f"{pid}: stock must be a non-empty object {{size: units}}")
    else:
        for size, units in stock.items():
            if not isinstance(units, int) or isinstance(units, bool) or units < 0:
                report.errors.append(f"{pid}: stock of size {size!r} must be an integer >= 0")
            if garment in ("jacket", "trousers", "shoes") and not str(size).isdigit():
                report.errors.append(f"{pid}: {garment} size {size!r} must be a number such as \"50\"")
            if garment == "shirt" and str(size) not in SHIRT_SIZES:
                report.errors.append(f"{pid}: shirt size {size!r} must be one of {sorted(SHIRT_SIZES)}")
    if product["season"] not in SEASONS:
        report.errors.append(f"{pid}: season {product['season']!r} not in {SEASONS}")
    if not isinstance(product["fits_night_wedding"], bool):
        report.errors.append(f"{pid}: fits_night_wedding must be true or false")
    color = product["color"]
    if not isinstance(color, str) or not HEX_COLOR.match(color):
        report.errors.append(f"{pid}: color must be #RRGGBB")
    color_name = product["color_name"]
    if not _is_text(color_name) or color_name != color_name.lower():
        report.errors.append(f"{pid}: color_name must be a lowercase Spanish color (azul, verde...)")
    occasions = product.get("occasions", [])
    known = ("night_wedding", "day_wedding", "cocktail", "office", "outdoor", "casual", "formal")
    if not isinstance(occasions, list) or any(o not in known for o in occasions):
        report.errors.append(f"{pid}: occasions must be a list of {list(known)}")
    image = product.get("image")
    if image not in (None, "") and not re.match(r"^(https?://\S+|/images/[\w.-]+)$", str(image)):
        report.errors.append(f"{pid}: image must be an http(s) URL or an uploaded /images/<file>")
    description = product["description"]
    if _is_text(description) and len(description.strip()) < 20:
        report.warnings.append(f"{pid}: a short description gives the RAG little to match")


def validate(data_dir: Path) -> Report:
    report = Report()
    catalog = _read(data_dir / "catalog.json", report)
    guides = _read(data_dir / "guides.json", report)
    popularity = _read(data_dir / "popularity.json", report)
    profiles = _read(data_dir / "profiles.json", report)

    products: dict[str, dict] = {}
    if isinstance(catalog, dict):
        for group, items in catalog.items():
            if not isinstance(items, list):
                report.errors.append(f"catalog.json: group {group!r} must be a list")
                continue
            for position, product in enumerate(items, 1):
                if not isinstance(product, dict):
                    report.errors.append(f"catalog.json: item {position} of group {group!r} must be an object")
                    continue
                _check_product(product, report)
                pid = product.get("id")
                if not isinstance(pid, str):
                    continue
                if pid in products:
                    report.errors.append(f"{pid}: repeated id")
                products[pid] = product
        if not any(p.get("type") == "jacket" for p in products.values()):
            report.errors.append("catalog.json: no jacket; the agent searches jackets")

    guide_ids: set[str] = set()
    if isinstance(guides, dict):
        for guide in guides.get("guides", []):
            gid = guide.get("id", "<no id>")
            if not GUIDE_ID.match(str(gid)):
                report.errors.append(f"{gid}: guide id must look like GUIA-07")
            if gid in guide_ids:
                report.errors.append(f"{gid}: repeated id")
            guide_ids.add(gid)
            if not str(guide.get("text", "")).strip():
                report.errors.append(f"{gid}: empty text")
        if guide_ids & set(products):
            report.errors.append(f"ids shared by a guide and a product: {sorted(guide_ids & set(products))}")

    if isinstance(popularity, dict):
        unknown = sorted(set(popularity.get("units_sold", {})) - set(products))
        if unknown:
            report.warnings.append(f"popularity.json: unknown products {unknown}")
        unranked = sorted(set(products) - set(popularity.get("units_sold", {})))
        if unranked:
            report.warnings.append(f"popularity.json: no sales for {unranked} (they count as 0 for new users)")

    if isinstance(profiles, dict):
        colors = {p["color_name"] for p in products.values() if isinstance(p.get("color_name"), str)}
        for user in profiles.get("users", []):
            lowest, highest = (user.get("price_range") or [0, 0])[:2]
            if lowest > highest:
                report.errors.append(f"{user.get('id')}: price_range must be [min, max]")
            unknown_colors = sorted(set(user.get("colors", [])) - colors)
            if unknown_colors:
                report.warnings.append(f"{user.get('id')}: colors not in the catalog {unknown_colors}")
    return report


def main(argv: list[str] | None = None) -> int:
    from src.infra.config import load_settings

    data_dir = Path(argv[0]) if argv else load_settings().data_dir
    report = validate(data_dir)
    for warning in report.warnings:
        print(f"warning: {warning}")
    for error in report.errors:
        print(f"error: {error}", file=sys.stderr)
    print("data ok" if report.ok else f"{len(report.errors)} error(s) in {data_dir}")
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
