"""The admin over HTTP: a change the assistant cannot run with is refused, and nothing is kept.

The assistant runs on storage built without the embedding model (``tests/storage.py``) and
with no ``GROQ_API_KEY``. The fakes are the Groq SDK, for a model Groq does not serve, and,
for catalog saves, an embedder that fails on one marked text, as an offline model does, and a
stock base build that fails on one marked name, as SQLite does on a constraint. The validator
refuses the data that broke the stock base for real (a null name), so the failure is marked.
"""
import asyncio
import base64
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    import chromadb  # noqa: F401
    import langgraph  # noqa: F401
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    langgraph = None

from src.admin import settings as admin_settings
from src.api.scenarios import SCENARIOS
from src.infra.config import ROOT
from src.infra.stock_db import build_stock_db
from tests.groq_fakes import GroqUnreachable
from tests.storage import constant_embedding, model_download_fails, offline_storage, seed_copy

UNEMBEDDABLE = "Saco de prueba que el modelo no puede embeber."
"""A product description or guide text the fake embedder refuses."""
UNSTORABLE = "Saco de prueba que la base de stock rechaza"
"""A product name the fake stock base build refuses."""


def embed_unless_marked(_, texts: list[str]) -> list[list[float]]:
    """The constant embedder, except it fails as an offline model does on a text carrying ``UNEMBEDDABLE``."""
    if any(UNEMBEDDABLE in text for text in texts):
        return model_download_fails(texts)
    return constant_embedding(texts)


def build_stock_db_unless_marked(path: Path, products: list[dict]) -> None:
    """The real stock base build, except it fails as SQLite does on a product named ``UNSTORABLE``."""
    if any(product.get("name") == UNSTORABLE for product in products):
        raise sqlite3.IntegrityError("NOT NULL constraint failed: products.name")
    build_stock_db(path, products)


class GroqWithoutModels:
    """Stands in for groq.Groq: its model catalog is empty."""

    def __init__(self, **_):
        self.models = self

    def list(self):
        return SimpleNamespace(data=[])


@unittest.skipIf(langgraph is None, "langgraph, chromadb or fastapi's test client is not installed")
class AdminSettingsSaveTest(unittest.TestCase):
    def setUp(self):
        from src.api.admin import build_router

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": "", "ADMIN_PASSWORD": ""}))
        self.settings = offline_storage(Path(tmp.name))
        self.assistant = self.start()
        app = FastAPI()
        app.include_router(build_router(lambda: self.assistant))
        self.client = TestClient(app)
        self.file = self.settings.storage_dir / "admin_settings.json"

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def start(self):
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings)
        self.addCleanup(assistant.close)
        return assistant

    def save_llm(self, **changes):
        """PUT the LLM form as the admin page sends it: the four fields, with ``changes`` on top."""
        return self.client.put("/admin/settings/llm", json={**self.assistant.admin.effective()["llm"], **changes})

    def errors(self, response) -> list[str]:
        return response.json()["detail"]["errors"]

    def test_saving_only_the_temperature_with_agent_llm_off_starts_next_on_auto(self):
        default = admin_settings.defaults()["llm"]["temperature"]
        temperature = 1.1 if default != 1.1 else 1.2
        with mock.patch.dict(os.environ, {"AGENT_LLM": "off"}):
            self.assertEqual(self.save_llm(temperature=temperature).status_code, 200)
        self.assertEqual(json.loads(self.file.read_text(encoding="utf-8")), {"llm": {"temperature": temperature}})
        self.assertEqual(self.start().describe()["llm_mode"], "auto")

    def test_a_temperature_that_is_not_a_number_is_refused_with_400_naming_it(self):
        response = self.save_llm(temperature="abc")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("llm.temperature" in e for e in self.errors(response)), self.errors(response))
        self.assertFalse(self.file.exists())

    def test_saving_on_without_a_key_is_refused_and_names_the_key(self):
        response = self.save_llm(mode="on")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("GROQ_API_KEY" in e for e in self.errors(response)), self.errors(response))

    def test_a_refused_save_without_earlier_changes_leaves_no_file(self):
        before = self.assistant.describe()
        self.assertEqual(self.save_llm(mode="on").status_code, 400)
        self.assertFalse(self.file.exists())
        self.assertEqual(self.assistant.describe()["llm_mode"], before["llm_mode"])
        self.assertEqual(self.start().describe()["llm_mode"], before["llm_mode"])

    def test_a_refused_save_keeps_earlier_changes_byte_for_byte(self):
        self.assertEqual(self.save_llm(temperature=0.4).status_code, 200)
        text, mode = self.file.read_text(encoding="utf-8"), self.assistant.describe()["llm_mode"]
        self.assertEqual(self.save_llm(mode="on").status_code, 400)
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)
        running = self.assistant.describe()
        self.assertEqual((running["temperature"], running["llm_mode"]), (0.4, mode))

    def test_a_rules_vocabulary_that_is_not_a_dict_is_refused_with_400_and_the_file_kept(self):
        self.assertEqual(self.save_llm(temperature=0.4).status_code, 200)
        text = self.file.read_text(encoding="utf-8")
        response = self.client.put("/admin/settings/rules", json={"color_words": ["azul"]})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("rules.color_words" in e for e in self.errors(response)), self.errors(response))
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)

    def test_saving_on_with_a_model_groq_does_not_serve_is_refused(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), mock.patch("groq.Groq", GroqWithoutModels):
            response = self.save_llm(mode="on", model="retired/model")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("retired/model" in e for e in self.errors(response)), self.errors(response))
        self.assertFalse(self.file.exists())

    def test_saving_on_while_groq_is_unreachable_is_refused_with_the_cause(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), mock.patch("groq.Groq", GroqUnreachable):
            response = self.save_llm(mode="on")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("APIConnectionError" in e for e in self.errors(response)), self.errors(response))
        self.assertFalse(self.file.exists())
        self.assertEqual(self.assistant.describe()["llm"], "offline")

    def test_saving_the_temperature_while_groq_is_unreachable_applies_it_offline(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), mock.patch("groq.Groq", GroqUnreachable):
            response = self.save_llm(temperature=0.4)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(self.file.exists())
        running = self.assistant.describe()
        self.assertEqual((running["llm"], running["temperature"]), ("offline", 0.4))
        self.assertIn("APIConnectionError", running["llm_unavailable"])

    def test_with_an_admin_on_offline_other_sections_save_but_the_llm_form_explains(self):
        self.assistant.admin.update("llm", {"mode": "on"})
        self.assistant.reload()
        response = self.client.put("/admin/settings/assistant", json={"name": "Asistente de prueba"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("GROQ_API_KEY", self.assistant.describe()["llm_unavailable"])
        response = self.save_llm(temperature=0.4)
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("GROQ_API_KEY" in e for e in self.errors(response)), self.errors(response))

    def test_a_reset_the_assistant_cannot_run_with_writes_nothing(self):
        self.assertEqual(self.save_llm(temperature=0.4).status_code, 200)
        text = self.file.read_text(encoding="utf-8")
        with mock.patch.dict(os.environ, {"AGENT_LLM": "on"}):
            response = self.client.delete("/admin/settings/llm")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.file.read_text(encoding="utf-8"), text)

@unittest.skipIf(langgraph is None, "langgraph, chromadb or fastapi's test client is not installed")
class AdminCatalogSaveTest(unittest.TestCase):
    """A catalog save the storage cannot be rebuilt from: 400, data/ as it was, and the chat on the previous catalog."""

    def setUp(self):
        from src.agent import OutfitAssistant
        from src.api.admin import build_router

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": "", "ADMIN_PASSWORD": ""}))
        self.enterContext(mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__", embed_unless_marked))
        self.enterContext(mock.patch("src.infra.stock_db.build_stock_db", build_stock_db_unless_marked))
        self.data = seed_copy(Path(tmp.name) / "data")
        self.assistant = OutfitAssistant(settings=offline_storage(Path(tmp.name) / "storage", data_dir=self.data))
        self.addCleanup(self.assistant.close)
        app = FastAPI()
        app.include_router(build_router(lambda: self.assistant))
        self.client = TestClient(app)

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def errors(self, response) -> list[str]:
        return response.json()["detail"]["errors"]

    def products(self) -> list[dict]:
        return self.client.get("/admin/catalog").json()["products"]

    def new_jacket(self, **changes) -> dict:
        jacket = {"id": "SAC-0999", "type": "jacket", "name": "Saco lino negro", "color": "#111111",
                  "color_name": "negro", "price": 199000, "stock": {"50": 2}, "occasions": ["night_wedding"],
                  "season": "summer", "description": "Saco de lino negro, liviano y formal, para casamiento de noche."}
        jacket.update(changes)
        return jacket

    def test_settings_say_whether_the_api_runs_on_the_seed(self):
        self.assertIs(self.client.get("/admin/settings").json()["data_is_seed"], False)
        with mock.patch("src.admin.catalog.SEED_DIR", self.data):
            self.assertIs(self.client.get("/admin/settings").json()["data_is_seed"], True)

    def test_every_admin_save_on_the_seed_answers_400_naming_it_and_data_is_kept(self):
        before = {p.name: p.read_bytes() for p in self.data.glob("*.json")}
        products, guides = self.products(), self.client.get("/admin/catalog").json()["guides"]
        with_url = [dict(products[0], image="https://example.com/saco.jpg")] + products[1:]
        png = base64.b64encode(b"png").decode()
        saves = {
            "products": ("PUT", "/admin/catalog/products", {"products": products}),
            "image url": ("PUT", "/admin/catalog/products", {"products": with_url}),
            "guides": ("PUT", "/admin/catalog/guides", {"guides": guides}),
            "csv": ("POST", "/admin/catalog/import",
                    {"csv": self.client.get("/admin/catalog/export").text, "mode": "replace"}),
            "image": ("POST", "/admin/catalog/products/SAC-0388/image",
                      {"content_type": "image/png", "data_base64": png}),
        }
        with mock.patch("src.admin.catalog.SEED_DIR", self.data):
            for name, (method, path, body) in saves.items():
                with self.subTest(save=name):
                    response = self.client.request(method, path, json=body)
                    self.assertEqual(response.status_code, 400)
                    self.assertTrue(any("seed" in e for e in self.errors(response)), self.errors(response))
            self.assertEqual(self.client.get("/admin/catalog/export").status_code, 200)
            self.assertEqual(len(self.products()), 17)
        self.assertEqual({p.name: p.read_bytes() for p in self.data.glob("*.json")}, before)
        self.assertEqual(list((self.assistant.settings.storage_dir / "images").glob("SAC-0388.*")), [])

    def test_an_upload_whose_rebuild_fails_keeps_the_previous_image(self):
        images = self.assistant.settings.storage_dir / "images"
        upload = "/admin/catalog/products/SAC-0388/image"
        first = {"content_type": "image/png", "data_base64": base64.b64encode(b"first").decode()}
        self.assertEqual(self.client.post(upload, json=first).status_code, 200)
        real_reload, failures = self.assistant.reload, [RuntimeError("the index could not be rebuilt")]

        def reload_failing_once(**kwargs):
            if failures:
                raise failures.pop()
            return real_reload(**kwargs)

        second = {"content_type": "image/jpeg", "data_base64": base64.b64encode(b"second").decode()}
        with mock.patch.object(self.assistant, "reload", side_effect=reload_failing_once):
            self.assertEqual(self.client.post(upload, json=second).status_code, 400)
        self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.png"])
        self.assertEqual((images / "SAC-0388.png").read_bytes(), b"first")
        self.assertEqual(next(p["image"] for p in self.products() if p["id"] == "SAC-0388"), "/images/SAC-0388.png")

    def test_the_export_downloads_as_catalog_csv(self):
        reply = self.client.get("/admin/catalog/export")
        self.assertEqual(reply.headers["content-disposition"], "attachment; filename=catalog.csv")

    def test_a_catalog_that_breaks_the_stock_base_is_refused_and_data_is_kept(self):
        before = (self.data / "catalog.json").read_bytes()
        products = self.products()
        products[0]["name"] = UNSTORABLE
        response = self.client.put("/admin/catalog/products", json={"products": products})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("products.name" in e for e in self.errors(response)), self.errors(response))
        self.assertEqual((self.data / "catalog.json").read_bytes(), before)

    def test_after_a_refused_catalog_the_chat_answers_from_the_previous_one(self):
        """What /health reads works, and a turn that reaches the stock stage runs on the previous catalog."""
        products = self.products()
        first = dict(products[0])
        products[0]["name"] = UNSTORABLE
        self.assertEqual(self.client.put("/admin/catalog/products", json={"products": products}).status_code, 400)
        self.assistant.describe()
        self.assertEqual(self.assistant.stock_db.describe()["products"], 17)
        self.assertEqual(self.assistant.stock_db.product(first["id"])["name"], first["name"])
        message = next(s for s in SCENARIOS if s["id"] == "optional_shirt")["messages"][0]
        _, turn = self.assistant.run_turn(self.assistant.new_state(None), message)
        self.assertIn("stock", [stage.name for stage in turn.stages])

    def test_a_product_the_index_cannot_embed_is_refused_and_the_stock_base_rolled_back(self):
        before = (self.data / "catalog.json").read_bytes()
        response = self.client.put("/admin/catalog/products",
                                   json={"products": self.products() + [self.new_jacket(description=UNEMBEDDABLE)]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((self.data / "catalog.json").read_bytes(), before)
        self.assertEqual(self.assistant.stock_db.describe()["products"], 17)

    def test_a_guide_the_index_cannot_embed_is_refused_and_guides_are_kept(self):
        before = (self.data / "guides.json").read_bytes()
        guides = self.client.get("/admin/catalog").json()["guides"]
        response = self.client.put("/admin/catalog/guides",
                                   json={"guides": guides + [{"id": "GUIA-20", "text": UNEMBEDDABLE}]})
        self.assertEqual(response.status_code, 400)
        self.assertEqual((self.data / "guides.json").read_bytes(), before)

    def test_after_a_refused_save_a_valid_one_goes_through(self):
        products = self.products()
        broken = [dict(products[0], name=UNSTORABLE)] + products[1:]
        self.assertEqual(self.client.put("/admin/catalog/products", json={"products": broken}).status_code, 400)
        response = self.client.put("/admin/catalog/products", json={"products": products + [self.new_jacket()]})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.assistant.stock_db.describe()["products"], 18)

    def test_a_csv_import_still_reports_how_many_rows_it_imported(self):
        exported = self.client.get("/admin/catalog/export").text
        response = self.client.post("/admin/catalog/import", json={"csv": exported, "mode": "replace"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["ok"], response.json()["imported"]), (True, 17))

    def test_an_image_upload_still_reports_the_image_path(self):
        png = base64.b64encode((ROOT / "docs" / "img" / "logo-unicen.png").read_bytes()).decode()
        response = self.client.post("/admin/catalog/products/SAC-0388/image",
                                    json={"content_type": "image/png", "data_base64": png})
        self.assertEqual(response.status_code, 200)
        self.assertEqual((response.json()["ok"], response.json()["image"]), (True, "/images/SAC-0388.png"))

    def test_an_image_that_is_not_base64_is_refused_with_400_and_nothing_written(self):
        before = (self.data / "catalog.json").read_bytes()
        response = self.client.post("/admin/catalog/products/SAC-0388/image",
                                    json={"content_type": "image/png", "data_base64": "abc"})
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("base64" in e for e in self.errors(response)), self.errors(response))
        self.assertEqual((self.data / "catalog.json").read_bytes(), before)
        self.assertEqual(list((self.assistant.settings.storage_dir / "images").glob("SAC-0388.*")), [])


@unittest.skipIf(langgraph is None, "langgraph, chromadb or fastapi's test client is not installed")
class AdminPasswordTest(unittest.TestCase):
    """``ADMIN_PASSWORD`` with an ñ or an accent: the right one gets in, any other gets 401, never 500."""

    def test_password_rows(self):
        """The rows of the brief's snippet, plus None and an ñ against an ASCII password."""
        from fastapi import HTTPException

        from src.api.admin import require_admin

        rows = [("secreto", "secreto", None), ("secreto", "otra", 401),
                ("contraseña", "contraseña", None), ("contraseña", "", 401),
                ("contraseña", None, 401), ("secreto", "contraseña", 401)]
        for expected, sent, status in rows:
            with self.subTest(expected=expected, sent=sent), \
                    mock.patch.dict(os.environ, {"ADMIN_PASSWORD": expected}):
                if status is None:
                    self.assertIsNone(require_admin(sent))
                else:
                    with self.assertRaises(HTTPException) as caught:
                        require_admin(sent)
                    self.assertEqual(caught.exception.status_code, status)

    def test_page_header_with_enye_over_http(self):
        """The admin page's ``requests`` sends the header as Latin-1 bytes, and Starlette decodes it as Latin-1."""
        from fastapi import Depends

        from src.api.admin import require_admin

        app = FastAPI()
        app.get("/", dependencies=[Depends(require_admin)])(lambda: {"ok": True})
        with mock.patch.dict(os.environ, {"ADMIN_PASSWORD": "contraseña"}):
            right = status_for_raw_header(app, "contraseña".encode("latin-1"))
            wrong = status_for_raw_header(app, "contraseño".encode("latin-1"))
        self.assertEqual((right, wrong), (200, 401))


def status_for_raw_header(app, password: bytes) -> int:
    """The status ``app`` answers to ``GET /`` whose ``X-Admin-Password`` carries ``password`` off the wire.

    It calls the ASGI app as uvicorn does, with the header's raw bytes. Starlette's TestClient
    cannot stand in here: it re-encodes every header value as UTF-8 before the app sees it.
    """
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "GET",
             "scheme": "http", "path": "/", "raw_path": b"/", "query_string": b"", "root_path": "",
             "headers": [(b"x-admin-password", password)], "client": ("127.0.0.1", 50000),
             "server": ("127.0.0.1", 8000)}
    sent: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        sent.append(message)

    asyncio.run(app(scope, receive, send))
    return next(message["status"] for message in sent if message["type"] == "http.response.start")


if __name__ == "__main__":
    unittest.main()
