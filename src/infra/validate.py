"""Checks ``data/`` before it is loaded: ``python -m src.infra.validate``.

Adding a product or a guide is editing a JSON file; a typo there (a size with no
stock count, a season the agent does not know, a repeated id) would otherwise
surface as a wrong answer much later. ``src.infra.build`` runs these checks
first and refuses to build on an error. Warnings do not stop the build.

What it checks:

* Every file: the root is a JSON object.
* ``catalog.json``: each group is a list of objects; unique ids with the store's
  prefixes (``SAC-``, ``CAM-``), a known garment type, a non-empty name, a
  positive integer price, stock as ``{size: units >= 0}``, a known season,
  occasions from ``OCCASIONS``, a ``#RRGGBB`` color, a lowercase color name and
  a non-empty description (it is what the RAG indexes).
* ``guides.json``: a non-empty ``"guides"`` list of objects with unique ``GUIA-``
  ids and a non-empty text; without guides no event has evidence.
* ``popularity.json``: ``units_sold`` is an object of counts (integers >= 0);
  it only names products that exist.
* ``profiles.json``: ``users`` is a list of objects, each with an ``id``, a
  ``purchases`` count, a ``price_range`` of two numbers ``[min, max]`` and
  ``colors``, a list of names in the catalog: what the assistant, the ranking
  and the chat page read.

A file that is missing, not UTF-8 or not JSON is an error too. Malformed data
is reported, never raised: the admin shows the errors of a refused save, and
the build prints them.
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
OCCASIONS = ("night_wedding", "day_wedding", "cocktail", "office", "outdoor", "casual", "formal")
"""The occasions a product can declare in its ``occasions`` list: the only source of which events it fits.

The contract's events stay ``night_wedding`` / ``other``; for ``other`` the agent finds the occasion
in the user's words (``src.agent.rules.OCCASION_PATTERNS``). ADR-0010.
"""
ID_PREFIX = {"jacket": "SAC-", "shirt": "CAM-", "trousers": "PAN-", "shoes": "ZAP-"}
GUIDE_ID = re.compile(r"^GUIA-\d+$")
PRODUCT_ID = re.compile(r"^[A-Z]{3}-\d{3,}$")
HEX_COLOR = re.compile(r"^#[0-9A-Fa-f]{6}$")
SHIRT_SIZES = {"XS", "S", "M", "L", "XL", "XXL"}
REQUIRED = ("id", "type", "name", "color", "color_name", "price", "stock", "season", "description")


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _read_object(path: Path, report: Report) -> dict | None:
    """The JSON object in ``path``, or ``None`` once the reason it is not one is in ``report``."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except FileNotFoundError:
        report.errors.append(f"{path.name}: missing")
        return None
    except UnicodeDecodeError:
        report.errors.append(f"{path.name}: not UTF-8 text; save it again as UTF-8")
        return None
    except json.JSONDecodeError as e:
        report.errors.append(f"{path.name}: invalid JSON at line {e.lineno}: {e.msg}")
        return None
    except ValueError as e:
        report.errors.append(f"{path.name}: unreadable JSON: {e}")
        return None
    if not isinstance(data, dict):
        report.errors.append(f"{path.name}: the root must be a JSON object")
        return None
    return data


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_price_range(value: object) -> bool:
    """``[min, max]``: two numbers, the lowest first."""
    if not isinstance(value, list) or len(value) != 2:
        return False
    if not all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in value):
        return False
    return value[0] <= value[1]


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
    color = product["color"]
    if not isinstance(color, str) or not HEX_COLOR.match(color):
        report.errors.append(f"{pid}: color must be #RRGGBB")
    color_name = product["color_name"]
    if not _is_text(color_name) or color_name != color_name.lower():
        report.errors.append(f"{pid}: color_name must be a lowercase Spanish color (azul, verde...)")
    occasions = product.get("occasions", [])
    if not isinstance(occasions, list) or any(o not in OCCASIONS for o in occasions):
        report.errors.append(f"{pid}: occasions must be a list of {list(OCCASIONS)}")
    image = product.get("image")
    if image not in (None, "") and not re.match(r"^(https?://\S+|/images/[\w.-]+)$", str(image)):
        report.errors.append(f"{pid}: image must be an http(s) URL or an uploaded /images/<file>")
    description = product["description"]
    if _is_text(description) and len(description.strip()) < 20:
        report.warnings.append(f"{pid}: a short description gives the RAG little to match")


def validate(data_dir: Path) -> Report:
    report = Report()
    catalog = _read_object(data_dir / "catalog.json", report)
    guides = _read_object(data_dir / "guides.json", report)
    popularity = _read_object(data_dir / "popularity.json", report)
    profiles = _read_object(data_dir / "profiles.json", report)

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
        entries = guides.get("guides")
        if not isinstance(entries, list):
            report.errors.append('guides.json: needs a "guides" list')
            entries = []
        elif not entries:
            report.errors.append("guides.json: no guide; the agent needs guides as evidence for an event")
        for position, guide in enumerate(entries, 1):
            if not isinstance(guide, dict):
                report.errors.append(f'guides.json: item {position} of "guides" must be an object')
                continue
            gid = guide.get("id", "<no id>")
            if not GUIDE_ID.match(str(gid)):
                report.errors.append(f"{gid}: guide id must look like GUIA-07")
            if isinstance(gid, str):
                if gid in guide_ids:
                    report.errors.append(f"{gid}: repeated id")
                guide_ids.add(gid)
            text = guide.get("text")
            if not isinstance(text, str):
                report.errors.append(f"{gid}: text must be a string")
            elif not text.strip():
                report.errors.append(f"{gid}: empty text")
        if guide_ids & set(products):
            report.errors.append(f"ids shared by a guide and a product: {sorted(guide_ids & set(products))}")

    if isinstance(popularity, dict):
        units_sold = popularity.get("units_sold")
        if not isinstance(units_sold, dict):
            report.errors.append("popularity.json: units_sold must be an object {sku: units}")
        else:
            uncounted = sorted(sku for sku, units in units_sold.items() if not _is_count(units))
            if uncounted:
                report.errors.append(f"popularity.json: units_sold of {uncounted} must be integers >= 0")
            unknown = sorted(set(units_sold) - set(products))
            if unknown:
                report.warnings.append(f"popularity.json: unknown products {unknown}")
            unranked = sorted(set(products) - set(units_sold))
            if unranked:
                report.warnings.append(f"popularity.json: no sales for {unranked} (they count as 0 for new users)")

    if isinstance(profiles, dict):
        colors = {p["color_name"] for p in products.values() if isinstance(p.get("color_name"), str)}
        users = profiles.get("users")
        if not isinstance(users, list):
            report.errors.append("profiles.json: users must be a list")
            users = []
        for position, user in enumerate(users, 1):
            if not isinstance(user, dict):
                report.errors.append(f"profiles.json: user {position} must be an object")
                continue
            uid = user.get("id")
            if not _is_text(uid):
                uid = f"profiles.json: user {position}"
                report.errors.append(f"{uid} needs an id")
            if not _is_price_range(user.get("price_range")):
                report.errors.append(f"{uid}: price_range must be [min, max]")
            if not _is_count(user.get("purchases")):
                report.errors.append(f"{uid}: purchases must be an integer >= 0")
            user_colors = user.get("colors")
            if not isinstance(user_colors, list) or not all(isinstance(c, str) for c in user_colors):
                report.errors.append(f"{uid}: colors must be a list of color names")
                continue
            unknown_colors = sorted(set(user_colors) - colors)
            if unknown_colors:
                report.warnings.append(f"{uid}: colors not in the catalog {unknown_colors}")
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
