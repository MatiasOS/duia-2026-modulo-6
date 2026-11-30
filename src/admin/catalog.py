"""The catalog and the guides as the admin page edits them.

The admin edits ``data/full/`` (or whatever ``DATA_DIR`` points at). The benchmark seed
``data/`` is read-only for it (``SEED_DIR``): every save on it is refused with ``CatalogError``,
while reads and the CSV export keep working.

The data folder stays the source of truth: the admin writes ``catalog.json`` and
``guides.json`` there, after validating the result (``src/infra/validate.py``)
and keeping a copy of the previous files in ``storage/backups/<time to the microsecond>/``. Then the
stock base and the RAG index are rebuilt, as ``python -m src.infra.build`` does.
If that rebuild fails, the API puts the replaced files back from that copy
(``Catalog.restore_backup``).

A product's ``image`` is an http(s) URL or ``/images/<file>``, a file uploaded
from the admin and kept in ``storage/images/`` (served by the API). The image an upload replaces
goes to the same backup folder (``images/``), and a rollback puts it back.

CSV format (one product per row, UTF-8, comma separated)::

    id,type,name,color,color_name,price,stock,season,description,image,occasions
    SAC-0999,jacket,Saco lino negro,#111111,negro,199000,48:1;50:2,summer,"Saco de lino...",https://...,night_wedding;formal

``stock`` is ``size:units`` pairs separated by ``;``, and ``occasions`` the occasions
the product fits, also separated by ``;``.
"""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.infra.config import ROOT
from src.infra.validate import validate

CSV_COLUMNS = ("id", "type", "name", "color", "color_name", "price", "stock", "season", "description", "image",
               "occasions")
GROUP_BY_TYPE = {"jacket": "jackets", "shirt": "shirts", "trousers": "trousers", "shoes": "shoes"}
IMAGE_TYPES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024
SEED_DIR: Path = ROOT / "data"
"""The benchmark seed, which the admin reads but never writes. Tests patch this name."""
SEED_REFUSAL = ("data/ is the benchmark seed: the admin only reads it, because it changes by hand together with "
                "eval/fixtures/cases.json. To edit a catalog, start python run.py without --seed "
                "(it uses data/full/) or point DATA_DIR at another directory.")


class CatalogError(ValueError):
    """A change the admin refuses: it would leave the data invalid, or the data is the benchmark seed.

    Nothing was written; ``errors`` lists why.
    """

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def _new_backup_dir(backups: Path) -> Path:
    """Create and return a new empty folder in ``backups`` for one save, named by the time to the microsecond.

    If the name is taken (two saves on one clock reading) ``-1``, ``-2``, ... is appended, so no
    save overwrites the backup of an earlier one.
    """
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    name, attempt = stamp, 0
    while True:
        try:
            (backups / name).mkdir(parents=True, exist_ok=False)
        except FileExistsError:
            attempt += 1
            name = f"{stamp}-{attempt}"
        else:
            return backups / name


def _write_atomically(target: Path, content: bytes) -> None:
    """Write ``content`` to ``target`` so a reader sees the old file or the new one, never part of one.

    The bytes go to ``<name>.partial`` beside the target and ``os.replace`` swaps it in, as in
    ``SettingsStore._write`` and ``build_stock_db``. Any failure removes the partial and re-raises;
    a stale partial from a crash is overwritten.
    """
    partial = target.with_name(target.name + ".partial")
    try:
        partial.write_bytes(content)
        os.replace(partial, target)
    except BaseException:
        partial.unlink(missing_ok=True)
        raise


class Catalog:
    def __init__(self, data_dir: Path, storage_dir: Path) -> None:
        self.data_dir = Path(data_dir)
        self.storage_dir = Path(storage_dir)
        self.images_dir = self.storage_dir / "images"
        self._last_backup: dict[Path, Optional[Path]] = {}
        """The files the last write replaced or created.

        Path -> its copy in ``storage/backups/``, or ``None`` when the write created it.
        """

    @property
    def is_seed(self) -> bool:
        """Whether this catalog's data folder is the benchmark seed itself (not a folder inside it).

        Compared by file identity, so a symlink, a ``..`` or a differently cased spelling on a
        case-insensitive disk all name the seed.
        """
        return self.data_dir.exists() and SEED_DIR.exists() and self.data_dir.samefile(SEED_DIR)

    def _refuse_seed(self) -> None:
        if self.is_seed:
            raise CatalogError([SEED_REFUSAL])

    def _read(self, name: str) -> dict:
        return json.loads((self.data_dir / name).read_text(encoding="utf-8"))

    def products(self) -> list[dict]:
        return [p for group in self._read("catalog.json").values() for p in group]

    def guides(self) -> list[dict]:
        return self._read("guides.json")["guides"]

    def save_products(self, products: list[dict]) -> list[str]:
        """Replace the whole catalog. Returns the validator's warnings."""
        groups: dict[str, list] = {}
        for product in products:
            clean = _clean_product(product)
            groups.setdefault(GROUP_BY_TYPE.get(clean.get("type"), f"{clean.get('type')}s"), []).append(clean)
        return self._write({"catalog.json": groups})

    def save_guides(self, guides: list[dict]) -> list[str]:
        clean = [{"id": _stripped(g.get("id")), "text": _stripped(g.get("text"))} for g in guides]
        return self._write({"guides.json": {"guides": clean}})

    def upsert_product(self, product: dict) -> list[str]:
        products = [p for p in self.products() if p["id"] != product.get("id")]
        return self.save_products(products + [product])

    def delete_product(self, sku: str) -> list[str]:
        products = self.products()
        if not any(p["id"] == sku for p in products):
            raise CatalogError([f"{sku}: not in the catalog"])
        return self.save_products([p for p in products if p["id"] != sku])

    def _write(self, files: dict[str, dict]) -> list[str]:
        """Validate the data with ``files`` replaced, back up the current ones, then write."""
        self._refuse_seed()
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("catalog.json", "guides.json", "popularity.json", "profiles.json"):
                shutil.copy(self.data_dir / name, Path(tmp) / name)
            texts = {name: json.dumps(content, ensure_ascii=False, indent=2) + "\n"
                     for name, content in files.items()}
            for name, text in texts.items():
                (Path(tmp) / name).write_text(text, encoding="utf-8")
            report = validate(Path(tmp))
        if not report.ok:
            raise CatalogError(report.errors)
        backup = _new_backup_dir(self.storage_dir / "backups")
        for name, text in texts.items():
            shutil.copy(self.data_dir / name, backup / name)
            _write_atomically(self.data_dir / name, text.encode("utf-8"))
        self._last_backup = {self.data_dir / name: backup / name for name in files}
        return report.warnings

    def restore_backup(self) -> None:
        """Put back the files this catalog's last write replaced, from their backup copies, atomically.

        Only those files: the ones in ``data/`` and, after ``save_image``, the product images it
        replaced. A file the write created (a first upload's image) is deleted. The API calls it
        when the storage cannot be rebuilt from a saved change.
        """
        for target, copy in self._last_backup.items():
            if copy is None:
                target.unlink(missing_ok=True)
            else:
                _write_atomically(target, copy.read_bytes())

    def export_csv(self) -> str:
        out = io.StringIO()
        writer = csv.DictWriter(out, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for p in self.products():
            row = {k: p.get(k, "") for k in CSV_COLUMNS}
            row["stock"] = ";".join(f"{size}:{units}" for size, units in p["stock"].items())
            row["occasions"] = ";".join(p.get("occasions", []))
            writer.writerow(row)
        return out.getvalue()

    def import_csv(self, text: str, mode: str = "upsert") -> tuple[int, list[str]]:
        """Load products from CSV. ``replace`` swaps the whole catalog; ``upsert`` adds or updates by id."""
        self._refuse_seed()
        if mode not in ("upsert", "replace"):
            raise CatalogError([f"mode must be upsert or replace, got {mode!r}"])
        rows, errors = parse_csv(text)
        if errors:
            raise CatalogError(errors)
        if mode == "replace":
            products = rows
        else:
            by_id = {p["id"]: p for p in self.products()}
            by_id.update({p["id"]: p for p in rows})
            products = list(by_id.values())
        ignored = ignored_columns(text)
        notes = [f"CSV columns ignored, the catalog does not have them: {ignored}"] if ignored else []
        return len(rows), notes + self.save_products(products)

    def save_image(self, sku: str, content_type: str, data_base64: str) -> str:
        """Store an uploaded image for ``sku`` and point the product at it. Returns the image path.

        The catalog never names a file that is not on disk, wherever the process stops. An image
        under a new name is in place before the catalog points at it, and removed if the catalog
        refuses it. An image under the current name is written as ``<sku><ext>.partial`` and swapped
        in after the catalog save. Only once the catalog accepts the upload do the previous
        ``<sku>.*`` images move into the save's backup folder (``<backup>/images/``), so a refused
        upload keeps the previous image. A partial left by an interrupted upload is removed by the
        next one. ``restore_backup`` puts the previous images back and deletes a new one.
        """
        self._refuse_seed()
        extension = IMAGE_TYPES.get(content_type)
        if extension is None:
            raise CatalogError([f"image type {content_type!r} not allowed; use {sorted(IMAGE_TYPES)}"])
        try:
            data = base64.b64decode(data_base64, validate=True)
        except ValueError:
            raise CatalogError([f"{sku}: the image is not valid base64"]) from None
        if not data:
            raise CatalogError([f"{sku}: the image is empty"])
        if len(data) > MAX_IMAGE_BYTES:
            raise CatalogError([f"image larger than {MAX_IMAGE_BYTES // (1024 * 1024)} MB"])
        product = next((p for p in self.products() if p["id"] == sku), None)
        if product is None:
            raise CatalogError([f"{sku}: not in the catalog"])
        if not re.fullmatch(r"[A-Z]{3}-\d{3,}", sku):
            raise CatalogError([f"{sku}: invalid id"])
        self.images_dir.mkdir(parents=True, exist_ok=True)
        for stale in self.images_dir.glob(f"{sku}.*.partial"):
            stale.unlink(missing_ok=True)
        old_images = [p for p in self.images_dir.glob(f"{sku}.*") if p.suffix in IMAGE_TYPES.values()]
        image = self.images_dir / f"{sku}{extension}"
        partial = image.with_name(image.name + ".partial")
        same_name = image in old_images
        product["image"] = f"/images/{sku}{extension}"
        try:
            partial.write_bytes(data)
            if not same_name:
                os.replace(partial, image)
            self.upsert_product(product)
        except BaseException:
            partial.unlink(missing_ok=True)
            if not same_name:
                image.unlink(missing_ok=True)
            raise
        try:
            if not same_name:
                self._last_backup[image] = None
            retired = self._last_backup[self.data_dir / "catalog.json"].parent / "images"
            retired.mkdir(exist_ok=True)
            for old in old_images:
                if old == image:
                    shutil.copy2(old, retired / old.name)
                else:
                    shutil.move(old, retired / old.name)
                self._last_backup[old] = retired / old.name
            if same_name:
                os.replace(partial, image)
        except BaseException:
            self.restore_backup()
            partial.unlink(missing_ok=True)
            raise
        return product["image"]


def _stripped(value: object) -> object:
    """A text without surrounding spaces; any other value as it came, for the validator to judge."""
    return value.strip() if isinstance(value, str) else value


def _clean_product(product: dict) -> dict:
    """Types as the seed has them (int price, dict stock, occasions list), dropping empty extras."""
    clean = {k: product[k] for k in CSV_COLUMNS if k in product}
    if isinstance(clean.get("stock"), str):
        clean["stock"] = parse_stock(clean["stock"])
    if isinstance(clean.get("price"), str) and clean["price"].strip().isdigit():
        clean["price"] = int(clean["price"])
    if not clean.get("image"):
        clean.pop("image", None)
    if isinstance(clean.get("occasions"), str):
        clean["occasions"] = [o.strip() for o in clean["occasions"].replace(",", ";").split(";") if o.strip()]
    if not clean.get("occasions"):
        clean.pop("occasions", None)
    return clean


def parse_stock(text: str) -> dict:
    """``"48:1;50:2"`` -> ``{"48": 1, "50": 2}``. A malformed pair is kept as text for the validator to reject."""
    stock: dict = {}
    for pair in filter(None, (p.strip() for p in str(text).split(";"))):
        size, _, units = pair.partition(":")
        size = size.strip().upper()
        stock[size] = int(units) if units.strip().lstrip("-").isdigit() else units.strip()
    return stock


def parse_csv(text: str) -> tuple[list[dict], list[str]]:
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    missing = [c for c in CSV_COLUMNS if c not in ("image", "occasions") and c not in (reader.fieldnames or [])]
    if missing:
        return [], [f"CSV without columns {missing}; expected {list(CSV_COLUMNS)}"]
    rows, errors = [], []
    for line, row in enumerate(reader, start=2):
        if not any((v or "").strip() for v in row.values()):
            continue
        product = _clean_product({k: (row.get(k) or "").strip() for k in CSV_COLUMNS})
        if isinstance(product.get("price"), str):
            errors.append(f"line {line}: price {product['price']!r} must be an integer")
        rows.append(product)
    return rows, errors


def ignored_columns(text: str) -> list[str]:
    """Header columns that are not in ``CSV_COLUMNS``: the import drops their values."""
    header = next(csv.reader(io.StringIO(text.lstrip("﻿"))), [])
    return [column for column in header if column.strip() and column not in CSV_COLUMNS]


def find_image(images_dir: Path, name: str) -> Optional[Path]:
    path = (images_dir / name).resolve()
    return path if path.parent == images_dir.resolve() and path.is_file() else None
