"""The admin page (src/ui/pages/admin.py): its vocabulary, and how it behaves in Streamlit's ``AppTest``.

The page is an API client that imports nothing from ``src``. ``AdminPageVocabularyTest`` reads its
constants with ``ast``. ``AdminPageTest`` runs the page in memory with ``requests.request``
replaced by ``FakeAdminApi``, which answers like the admin API (``src/api/admin.py``) and fails on
purpose, and asserts what the reader sees or what the API received.
"""
import ast
import copy
import re
import unittest
from typing import Any
from unittest import mock
from urllib.parse import urlsplit

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.admin import settings as admin_settings
from src.infra.config import ROOT
from src.infra.validate import OCCASIONS
from tests.ui.test_app_api_errors import ERROR_BODIES, response

PAGE = ROOT / "src" / "ui" / "pages" / "admin.py"
PRODUCTS = [
    {"id": "SAC-0001", "type": "jacket", "name": "Saco azul", "color_name": "azul", "color": "#1F3A5F",
     "price": 120000, "stock": {"48": 2, "50": 3}, "season": "all", "image": "",
     "occasions": ["formal"], "description": "Saco azul para ocasiones formales."},
    {"id": "CAM-0001", "type": "shirt", "name": "Camisa blanca", "color_name": "blanco", "color": "#FFFFFF",
     "price": 40000, "stock": {"M": 5}, "season": "summer", "image": "",
     "occasions": ["office", "cocktail"], "description": "Camisa blanca de algodón."},
]
GUIDES = [{"id": "GUIA-01", "text": "Para un casamiento de noche, saco oscuro."}]
RUNNING = {"llm": "offline", "llm_mode": "auto", "llm_unavailable": None, "agent_model": "model",
           "temperature": 0.0, "max_tokens": 1024}

FAILURES = ((500, "La API respondió 500: Internal Server Error"), (422, "La API respondió 422"),
            (requests.ReadTimeout("read timed out"), "5 minutos"),
            (requests.ConnectionError("refused"), "No responde la API"),
            (requests.ConnectTimeout("connect timeout"), "No responde la API"))
ICON = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]")
"""Emoji and pictographic symbols."""


def page_constant(name: str):
    tree = ast.parse(PAGE.read_text(encoding="utf-8"))
    assignment = next(node for node in tree.body if isinstance(node, ast.Assign)
                      and any(isinstance(target, ast.Name) and target.id == name for target in node.targets))
    return ast.literal_eval(assignment.value)


class FakeAdminApi:
    """The admin API in memory: it checks the password, keeps a catalog and fails on purpose.

    ``failures`` maps ``(method, path)`` to a status (answered with ``ERROR_BODIES[status]``) or to
    an exception (raised). ``password_changes_at`` names the request on which the password becomes
    ``"cambiada"``, as if someone changed it meanwhile. ``sent`` records each request.
    """

    def __init__(self, password: str | None = None):
        self.password = password
        self.effective = admin_settings.defaults()
        self.products = copy.deepcopy(PRODUCTS)
        self.failures: dict[tuple[str, str], int | Exception] = {}
        self.password_changes_at: tuple[str, str] | None = None
        self.sent: list[tuple[str, str, Any]] = []
        self.data_is_seed = False
        self.changed: list[str] = []

    def request(self, method, url, headers=None, timeout=None, **kwargs) -> requests.Response:
        path = urlsplit(url).path
        self.sent.append((method, path, kwargs.get("json")))
        if (method, path) == self.password_changes_at:
            self.password = "cambiada"
        if self.password is not None and (headers or {}).get("X-Admin-Password") != self.password:
            return response(401, {"detail": "admin password required (X-Admin-Password)"})
        failure = self.failures.get((method, path))
        if isinstance(failure, int):
            return response(failure, ERROR_BODIES[failure])
        if failure is not None:
            raise failure
        if (method, path) == ("GET", "/admin/settings"):
            return response(200, {"effective": self.effective, "defaults": admin_settings.defaults(),
                                  "changed": self.changed, "running": RUNNING, "env_mode": None,
                                  "data_is_seed": self.data_is_seed})
        if (method, path) == ("GET", "/admin/catalog"):
            return response(200, {"products": self.products, "guides": GUIDES})
        if (method, path) == ("GET", "/admin/catalog/export"):
            return response(200, b"id,name\n")
        if (method, path) == ("PUT", "/admin/catalog/products"):
            self.products = [dict(p, stock=dict((size, int(units)) for size, units in
                                                 (pair.split(":") for pair in p["stock"].split(";") if pair)))
                             for p in kwargs["json"]["products"]]
        return response(200, {"ok": True, "warnings": []})


def click(at: AppTest, label: str) -> AppTest:
    return next(b for b in at.button if b.label == label).click().run()


def notices(at: AppTest) -> str:
    return "\n".join(e.value for e in at.error)


def warnings(block) -> str:
    return "\n".join(w.value for w in block.warning)


def editor_calls(data_editor: mock.Mock, key: str) -> list:
    """The calls to the wrapped ``st.data_editor`` that drew the editor ``key``, oldest first."""
    return [call for call in data_editor.call_args_list if call.kwargs.get("key") == key]


def saved_products(api: FakeAdminApi) -> list[str]:
    """The ids the page sent in its last catalog save."""
    body = [body for method, path, body in api.sent if (method, path) == ("PUT", "/admin/catalog/products")][-1]
    return [product["id"] for product in body["products"]]


def rules_tab_drawn(at: AppTest) -> bool:
    """The Reglas tab is the last thing the page draws: it shows the page ran to the end."""
    return any(area.label.startswith("Palabras de otros eventos") for area in at.text_area)


class AdminPageVocabularyTest(unittest.TestCase):
    def test_the_occasions_column_offers_exactly_the_occasions_the_validator_accepts(self):
        self.assertEqual(tuple(page_constant("OCCASION_LABEL")), OCCASIONS)


class AdminPageTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeAdminApi()
        self.enterContext(mock.patch("requests.request", side_effect=self.api.request))

    def open_page(self, editor_state: dict | None = None) -> AppTest:
        at = AppTest.from_file(str(PAGE), default_timeout=30)
        if editor_state is not None:
            at.session_state["products_editor"] = editor_state
        return at.run()

    def test_the_export_downloads_as_catalog_csv(self):
        with mock.patch.object(st, "download_button", wraps=st.download_button) as button:
            at = self.open_page()
        self.assertFalse(at.exception)
        self.assertEqual(button.call_args.kwargs["file_name"], "catalog.csv")

    def test_values_validate_accepts_render_unchanged_in_their_widgets(self):
        self.api.effective = admin_settings.merge(admin_settings.defaults(), {
            "llm": {"temperature": 2.0, "max_tokens": 16384},
            "retrieval": {"evidence_threshold": -1.0, "facet_threshold": -0.5, "sheets_per_garment": 500,
                          "guides_per_query": 100},
            "ranking": {"weights_new_user": {"context": 5.0, "profile": 0.0, "popularity": 0.0}}})
        admin_settings.validate(self.api.effective)
        at = self.open_page()
        self.assertFalse(at.exception)
        self.assertTrue(rules_tab_drawn(at))
        self.assertNotIn("fuera del rango", warnings(at))
        tokens = next(n for n in at.number_input if n.label == "Máximo de tokens de salida")
        self.assertEqual((tokens.value, tokens.min, tokens.max), (16384, 64, None))
        temperature = next(s for s in at.slider if s.label == "Temperatura")
        self.assertEqual((temperature.value, temperature.min, temperature.max), (2.0, 0.0, 2.0))
        evidence = next(s for s in at.slider if s.label.startswith("Umbral de evidencia"))
        self.assertEqual((evidence.value, evidence.min, evidence.max), (-1.0, -1.0, 1.0))
        sheets = next(n for n in at.number_input if n.label == "Fichas recuperadas por prenda")
        self.assertEqual((sheets.value, sheets.max), (500, None))
        self.assertEqual(at.number_input(key="weights_new_user-context").value, 5.0)

    def test_the_page_warns_above_the_tabs_when_the_api_runs_on_the_seed(self):
        self.api.data_is_seed = True
        at = self.open_page()
        self.assertFalse(at.exception)
        children = list(at.main.children.values())
        seed = next(i for i, node in enumerate(children) if node.type == "warning" and "seed del benchmark" in node.value)
        tabs = next(i for i, node in enumerate(children) if node.type == "tab_container")
        self.assertLess(seed, tabs)
        self.assertIn("DATA_DIR", children[seed].value)
        for scope in ("catálogo", "imágenes", "guías", "la configuración y las reglas sí se guardan"):
            self.assertIn(scope, children[seed].value)
        self.assertNotIn("cada guardado", children[seed].value)
        self.assertTrue(rules_tab_drawn(at))

    def test_no_seed_warning_on_other_data(self):
        self.assertNotIn("seed del benchmark", warnings(self.open_page()))

    def test_a_large_max_tokens_can_be_corrected_from_the_page(self):
        self.api.effective["llm"]["max_tokens"] = 16384
        at = self.open_page()
        next(n for n in at.number_input if n.label == "Máximo de tokens de salida").set_value(2048)
        at = click(at, "Guardar")
        self.assertFalse(at.exception)
        body = next(json for method, path, json in self.api.sent if (method, path) == ("PUT", "/admin/settings/llm"))
        self.assertEqual(body["max_tokens"], 2048)

    def test_a_value_validate_refuses_is_moved_into_range_and_named(self):
        self.api.effective["llm"]["max_tokens"] = 32
        self.api.effective["recommendations"]["count"] = 9
        self.api.effective["ranking"]["weights_with_history"]["profile"] = -0.5
        at = self.open_page()
        self.assertFalse(at.exception)
        self.assertTrue(rules_tab_drawn(at))
        self.assertEqual(next(n for n in at.number_input if n.label == "Máximo de tokens de salida").value, 64)
        self.assertEqual(next(n for n in at.number_input if n.label.startswith("Cantidad de opciones")).value, 6)
        self.assertEqual(at.number_input(key="weights_with_history-profile").value, 0.0)
        for stored in ("32", "9", "-0.5"):
            self.assertIn(f"valor guardado {stored} está fuera del rango", warnings(at))

    def test_a_failed_save_shows_a_notice_instead_of_a_traceback(self):
        for failure, notice in FAILURES:
            with self.subTest(failure=failure):
                self.api.failures = {}
                at = self.open_page()
                self.api.failures[("PUT", "/admin/settings/llm")] = failure
                at = click(at, "Guardar")
                self.assertFalse(at.exception)
                self.assertIn(notice, notices(at))

    def test_a_failed_catalog_read_shows_a_notice_instead_of_a_traceback(self):
        for failure, notice in FAILURES[:3]:
            with self.subTest(failure=failure):
                self.api.failures = {("GET", "/admin/catalog"): failure}
                at = self.open_page()
                self.assertFalse(at.exception)
                self.assertIn(notice, notices(at))

    def test_a_failed_export_shows_a_notice_and_keeps_the_rest_of_the_page(self):
        for failure, notice in FAILURES[:3]:
            with self.subTest(failure=failure):
                self.api.failures = {("GET", "/admin/catalog/export"): failure}
                at = self.open_page()
                self.assertFalse(at.exception)
                self.assertIn(notice, notices(at))
                self.assertEqual(len(at.download_button), 0)
                self.assertTrue(rules_tab_drawn(at))

    def test_a_wrong_password_shows_an_error_next_to_the_form(self):
        self.api.password = "secreta"
        at = self.open_page()
        self.assertEqual(notices(at), "")
        at.text_input[0].set_value("otra")
        at = click(at, "Entrar")
        self.assertFalse(at.exception)
        self.assertIn("Contraseña incorrecta", notices(at))
        self.assertNotIn("admin_password", at.session_state)
        at.text_input[0].set_value("secreta")
        at = click(at, "Entrar")
        self.assertEqual(notices(at), "")
        self.assertTrue(rules_tab_drawn(at))

    def test_a_password_refused_during_a_save_returns_to_the_form(self):
        self.api.password = "secreta"
        at = self.open_page()
        at.text_input[0].set_value("secreta")
        at = click(at, "Entrar")
        self.api.password_changes_at = ("PUT", "/admin/settings/llm")
        at = click(at, "Guardar")
        self.assertFalse(at.exception)
        self.assertIn("Contraseña incorrecta", notices(at))
        self.assertFalse(rules_tab_drawn(at))

    def test_a_password_refused_while_fetching_the_catalog_or_the_export_returns_to_the_form(self):
        for path in ("/admin/catalog", "/admin/catalog/export"):
            with self.subTest(path=path):
                self.api.password = "secreta"
                self.api.password_changes_at = None
                at = self.open_page()
                at.text_input[0].set_value("secreta")
                at = click(at, "Entrar")
                self.api.password_changes_at = ("GET", path)
                at = at.run()
                self.assertFalse(at.exception)
                self.assertIn("Contraseña incorrecta", notices(at))
                self.assertFalse(rules_tab_drawn(at))

    def test_a_password_typed_with_surrounding_spaces_is_used_without_them(self):
        self.api.password = "secreta"
        at = self.open_page()
        at.text_input[0].set_value("  otra  ")
        at = click(at, "Entrar")
        self.assertFalse(at.exception)
        self.assertIn("Contraseña incorrecta", notices(at))
        at.text_input[0].set_value(" secreta ")
        at = click(at, "Entrar")
        self.assertFalse(at.exception)
        self.assertEqual(notices(at), "")
        self.assertTrue(rules_tab_drawn(at))

    def upload_csv(self, content: bytes) -> AppTest:
        at = self.open_page()
        next(u for u in at.file_uploader if u.label == "Archivo CSV").set_value(("catalogo.csv", content, "text/csv"))
        return at.run()

    def test_a_csv_that_is_not_utf8_asks_for_csv_utf8(self):
        at = self.upload_csv("id,name\nSAC-0999,Saco bordó\n".encode("cp1252"))
        self.assertFalse(at.exception)
        self.assertIn("CSV UTF-8", notices(at))
        self.assertNotIn("Importar", [b.label for b in at.button])

    def test_a_csv_pandas_cannot_parse_shows_a_notice_and_still_offers_the_import(self):
        for name, content in (("ragged", b"id,name\nSAC-0001,Saco\nSAC-0002,Saco, azul, de lana\n"), ("empty", b"")):
            with self.subTest(name=name):
                at = self.upload_csv(content)
                self.assertFalse(at.exception)
                self.assertIn("No se pudo mostrar la vista previa", notices(at))
                self.assertIn("Importar", [b.label for b in at.button])
                self.assertTrue(rules_tab_drawn(at))

    def test_a_utf8_csv_with_a_bom_previews_and_imports_without_it(self):
        at = self.upload_csv("\ufeffid,name\nSAC-0999,Saco bordó\n".encode("utf-8"))
        self.assertEqual(list(at.tabs[3].dataframe[0].value.columns), ["id", "name"])
        at = click(at, "Importar")
        body = next(json for method, path, json in self.api.sent if path == "/admin/catalog/import")
        self.assertEqual(body, {"csv": "id,name\nSAC-0999,Saco bordó\n", "mode": "upsert"})

    def test_pending_table_edits_are_warned_in_the_images_and_import_tabs(self):
        pending = ({"edited_rows": {0: {"name": "Editado"}}, "added_rows": [], "deleted_rows": []},
                   {"edited_rows": {}, "added_rows": [{"id": "SAC-0999", "name": "Nuevo"}], "deleted_rows": []},
                   {"edited_rows": {}, "added_rows": [], "deleted_rows": [1]})
        for state in pending:
            with self.subTest(state=state):
                at = self.open_page(editor_state=state)
                self.assertFalse(at.exception)
                for tab in (1, 3):
                    self.assertIn("cambios sin guardar", warnings(at.tabs[tab]))
                for tab in (0, 2):
                    self.assertNotIn("cambios sin guardar", warnings(at.tabs[tab]))

    def test_every_editable_table_sorts_by_its_header(self):
        with mock.patch.object(st, "data_editor", wraps=st.data_editor) as editor:
            self.open_page()
        self.assertEqual(sorted(call.kwargs["key"] for call in editor.call_args_list),
                         ["colors", "guides_editor", "months", "products_editor", "sizes"])
        self.assertEqual({call.kwargs["num_rows"] for call in editor.call_args_list}, {"delete"})

    def test_add_row_adds_a_blank_products_row(self):
        with mock.patch.object(st, "data_editor", wraps=st.data_editor) as editor:
            at = self.open_page()
            at.button(key="add-row-products_editor").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(len(editor_calls(editor, "products_editor")[-1].args[0]), len(PRODUCTS) + 1)

    def test_add_row_waits_for_unsaved_edits(self):
        self.assertFalse(self.open_page().button(key="add-row-products_editor").disabled)
        pending = {"edited_rows": {0: {"name": "Otro"}}, "added_rows": [], "deleted_rows": []}
        self.assertTrue(self.open_page(pending).button(key="add-row-products_editor").disabled)

    def test_a_blank_row_is_not_saved_and_the_table_resets_after_saving(self):
        with mock.patch.object(st, "data_editor", wraps=st.data_editor) as editor:
            at = self.open_page()
            at.button(key="add-row-products_editor").click().run()
            at = click(at, "Guardar catálogo y reconstruir")
        self.assertFalse(at.exception)
        self.assertEqual(saved_products(self.api), [p["id"] for p in PRODUCTS])
        self.assertEqual(len(editor_calls(editor, "products_editor")[-1].args[0]), len(PRODUCTS))

    def test_only_the_filled_one_of_two_added_rows_is_saved(self):
        at = self.open_page()
        at.button(key="add-row-products_editor").click().run()
        at.button(key="add-row-products_editor").click().run()
        at.session_state["products_editor"] = {
            "edited_rows": {0: {"id": "SAC-0002", "type": "jacket", "name": "Saco gris"}},
            "added_rows": [], "deleted_rows": []}
        at = click(at.run(), "Guardar catálogo y reconstruir")
        self.assertFalse(at.exception)
        self.assertEqual(saved_products(self.api), ["SAC-0001", "CAM-0001", "SAC-0002"])

    def test_an_added_row_shows_first(self):
        with mock.patch.object(st, "data_editor", wraps=st.data_editor) as editor:
            at = self.open_page()
            at.button(key="add-row-products_editor").click().run()
        first = editor_calls(editor, "products_editor")[-1].args[0].iloc[0].drop("preview")
        self.assertTrue(first.isna().all(), first.to_dict())

    def test_saving_another_table_keeps_the_rows_added_here(self):
        with mock.patch.object(st, "data_editor", wraps=st.data_editor) as editor:
            at = self.open_page()
            at.button(key="add-row-products_editor").click().run()
            at = click(at, "Guardar reglas")
        self.assertFalse(at.exception)
        self.assertEqual(len(editor_calls(editor, "products_editor")[-1].args[0]), len(PRODUCTS) + 1)

    def test_no_warning_without_pending_table_edits(self):
        for state in (None, {"edited_rows": {}, "added_rows": [], "deleted_rows": []}):
            with self.subTest(state=state):
                self.assertNotIn("cambios sin guardar", warnings(self.open_page(editor_state=state)))


if __name__ == "__main__":
    unittest.main()


class AdminPageLookTest(unittest.TestCase):
    def setUp(self):
        self.api = FakeAdminApi()
        self.enterContext(mock.patch("requests.request", side_effect=self.api.request))

    def open_page(self) -> AppTest:
        at = AppTest.from_file(str(PAGE), default_timeout=30).run()
        self.assertFalse(at.exception)
        return at

    def test_the_page_shows_no_icon(self):
        with mock.patch.object(st, "download_button", wraps=st.download_button) as download:
            at = self.open_page()
        self.assertEqual(at.title[0].value, "Administración")
        self.assertEqual([b.label for b in at.button if b.proto.icon or ICON.search(b.label)], [])
        self.assertIsNone(download.call_args.kwargs.get("icon"))
        self.assertEqual(download.call_args.args[0], "Descargar catálogo actual (CSV)")

    def test_a_changed_section_shows_a_changed_badge(self):
        self.api.changed = ["llm"]
        at = self.open_page()
        self.assertIn("#### Modelo de lenguaje :orange-badge[modificado]", [m.value for m in at.markdown])
