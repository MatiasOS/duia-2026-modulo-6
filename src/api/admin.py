"""Admin endpoints: catalog, guides, images and settings (``/admin/...``).

If ``ADMIN_PASSWORD`` is set in ``.env``, every call needs it in the
``X-Admin-Password`` header; without it the admin is open (a local demo).
Every change is validated before it is written; a catalog change rebuilds the
stock base and the RAG index, and the running assistant picks it up at once.
A settings change the assistant cannot run with (the LLM mode ``on`` without
``GROQ_API_KEY``, say) is put back and answered with 400: the file and the
running assistant stay as they were.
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
    expected = os.environ.get("ADMIN_PASSWORD")
    if expected and not secrets.compare_digest(x_admin_password or "", expected):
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

    def changed(warnings: list[str], rebuild: bool = True, **extra) -> dict:
        get_assistant().reload(rebuild=rebuild)
        return {"ok": True, "warnings": warnings, **extra}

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
        return guarded(lambda: changed(catalog().save_products(body.products)))

    @router.put("/catalog/guides")
    def save_guides(body: Guides) -> dict:
        return guarded(lambda: changed(catalog().save_guides(body.guides)))

    @router.post("/catalog/import")
    def import_csv(body: CsvImport) -> dict:
        def run():
            count, warnings = catalog().import_csv(body.csv, body.mode)
            return changed(warnings, imported=count)
        return guarded(run)

    @router.get("/catalog/export")
    def export_csv() -> Response:
        return Response(catalog().export_csv(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=catalogo.csv"})

    @router.post("/catalog/products/{sku}/image")
    def upload_image(sku: str, body: Image) -> dict:
        def run():
            path = catalog().save_image(sku, body.content_type, body.data_base64)
            return changed([], image=path)
        return guarded(run)

    @router.get("/settings")
    def read_settings() -> dict:
        assistant = get_assistant()
        return {"effective": assistant.admin.effective(), "defaults": defaults(),
                "changed": assistant.admin.changed_sections(), "running": assistant.describe(),
                "env_mode": os.environ.get("AGENT_LLM")}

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
