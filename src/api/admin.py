"""Admin endpoints: catalog, guides, images and settings (``/admin/...``).

If ``ADMIN_PASSWORD`` is set in ``.env``, every call needs it in the
``X-Admin-Password`` header; without it the admin is open (a local demo), and
``run.py`` refuses a ``--host`` other than this machine.
Every change is validated before it is written; a catalog change rebuilds the
stock base and the RAG index, and the running assistant picks it up at once.
A settings change the assistant cannot run with (the LLM mode ``on`` without
``GROQ_API_KEY``, say) is put back and answered with 400: the file and the
running assistant stay as they were. So is a catalog change the storage cannot be
rebuilt from: ``data/`` gets back the files it replaced, the storage is rebuilt
from them, and the 400 names the error.
Every catalog save on the benchmark seed ``data/`` answers 400 as well: the admin only reads it.
"""
from __future__ import annotations

import os
import secrets
import threading
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel

from src.admin.catalog import Catalog, CatalogError
from src.admin.settings import SECTIONS, SettingsError, defaults
from src.rag.generator import LLMConfigurationError


def require_admin(x_admin_password: Optional[str] = Header(None)) -> None:
    """Answer 401 unless the ``X-Admin-Password`` header matches ``ADMIN_PASSWORD`` (open when it is unset).

    The two sides are compared as UTF-8 bytes: ``secrets.compare_digest`` raises ``TypeError``
    on a ``str`` with an ñ or an accent instead of answering. The header arrives decoded as
    Latin-1, which is how the admin page's ``requests`` encodes it, so those passwords match.
    """
    expected = os.environ.get("ADMIN_PASSWORD")
    if expected and not secrets.compare_digest((x_admin_password or "").encode(), expected.encode()):
        raise HTTPException(401, "admin password required (X-Admin-Password)")


class Products(BaseModel):
    products: list[dict]


class Guides(BaseModel):
    guides: list[dict]


class CsvImport(BaseModel):
    csv: str
    mode: str = "upsert"


class Image(BaseModel):
    content_type: str
    data_base64: str


def build_router(get_assistant: Callable[[], Any]) -> APIRouter:
    router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin)])

    def catalog() -> Catalog:
        settings = get_assistant().settings
        return Catalog(settings.data_dir, settings.storage_dir)

    settings_lock = threading.Lock()
    catalog_lock = threading.Lock()

    def rebuilt(write: Callable[[Catalog], dict]) -> dict:
        """Write a catalog change and rebuild the storage from it; if the rebuild fails, put data/ back.

        ``write`` saves through the given ``Catalog`` and returns the answer's fields. When the
        rebuild raises, the files the write replaced are restored and the storage is rebuilt from
        them, so data/, the stock base and the index agree again; then a ``CatalogError`` (400)
        names the error. If that second rebuild fails too, its error propagates: the cause is
        not the change, and the stock base stays open anyway. One change at a time, so a restore
        never puts files back over another tab's save.
        """
        with catalog_lock:
            assistant, edited = get_assistant(), catalog()
            fields = write(edited)
            try:
                assistant.reload(rebuild=True)
            except Exception as error:
                edited.restore_backup()
                assistant.reload(rebuild=True)
                raise CatalogError([f"the catalog was not saved: rebuilding the stock base and the index failed "
                                    f"({type(error).__name__}: {error})"]) from error
            return {"ok": True, **fields}

    def applied(change: Callable[[], Any], strict_llm: bool = False) -> dict:
        """Write a settings change and apply it; if the assistant cannot run with it, put the file back.

        One change at a time (sync endpoints run in a thread pool), so a rollback never restores
        an older snapshot over another tab's save.
        """
        with settings_lock:
            assistant = get_assistant()
            before = assistant.admin.overrides()
            change()
            try:
                assistant.reload(strict_llm=strict_llm)
            except Exception:
                assistant.admin.restore(before)
                assistant.reload()
                raise
            return {"ok": True, "warnings": []}

    def guarded(action: Callable[[], dict]) -> dict:
        try:
            return action()
        except (CatalogError, SettingsError, LLMConfigurationError) as e:
            raise HTTPException(400, {"errors": getattr(e, "errors", [str(e)])}) from None

    @router.get("/catalog")
    def read_catalog() -> dict:
        c = catalog()
        return {"products": c.products(), "guides": c.guides()}

    @router.put("/catalog/products")
    def save_products(body: Products) -> dict:
        return guarded(lambda: rebuilt(lambda c: {"warnings": c.save_products(body.products)}))

    @router.put("/catalog/guides")
    def save_guides(body: Guides) -> dict:
        return guarded(lambda: rebuilt(lambda c: {"warnings": c.save_guides(body.guides)}))

    @router.post("/catalog/import")
    def import_csv(body: CsvImport) -> dict:
        def write(c: Catalog) -> dict:
            count, warnings = c.import_csv(body.csv, body.mode)
            return {"warnings": warnings, "imported": count}
        return guarded(lambda: rebuilt(write))

    @router.get("/catalog/export")
    def export_csv() -> Response:
        return Response(catalog().export_csv(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=catalogo.csv"})

    @router.post("/catalog/products/{sku}/image")
    def upload_image(sku: str, body: Image) -> dict:
        def write(c: Catalog) -> dict:
            return {"warnings": [], "image": c.save_image(sku, body.content_type, body.data_base64)}
        return guarded(lambda: rebuilt(write))

    @router.get("/settings")
    def read_settings() -> dict:
        assistant = get_assistant()
        return {"effective": assistant.admin.effective(), "defaults": defaults(),
                "changed": assistant.admin.changed_sections(), "running": assistant.describe(),
                "env_mode": os.environ.get("AGENT_LLM"), "data_is_seed": catalog().is_seed}

    @router.put("/settings/{section}")
    def save_settings(section: str, values: dict) -> dict:
        return guarded(lambda: applied(lambda: get_assistant().admin.update(section, values),
                                       strict_llm=section == "llm"))

    @router.delete("/settings/{section}")
    def reset_settings(section: str) -> dict:
        if section != "all" and section not in SECTIONS:
            raise HTTPException(404, f"unknown section {section!r}")
        return guarded(lambda: applied(lambda: get_assistant().admin.reset(None if section == "all" else section)))

    return router
