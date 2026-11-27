"""Admin settings over HTTP: a change the assistant cannot run with is refused, and nothing is written.

The assistant runs on storage built without the embedding model (``tests/storage.py``) and
with no ``GROQ_API_KEY``; the only fake is the Groq SDK, for a model Groq does not serve.
"""
import os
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
from tests.storage import offline_storage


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

        self._tmp = tempfile.TemporaryDirectory()
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": "", "ADMIN_PASSWORD": ""}))
        self.settings = offline_storage(Path(self._tmp.name))
        self.assistant = self.start()
        app = FastAPI()
        app.include_router(build_router(lambda: self.assistant))
        self.client = TestClient(app)
        self.file = self.settings.storage_dir / "admin_settings.json"

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())
        self._tmp.cleanup()

    def start(self):
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings)
        self.addCleanup(assistant.stock_db.close)
        self.addCleanup(assistant.retriever.index.close)
        return assistant

    def save_llm(self, **changes):
        """PUT the LLM form as the admin page sends it: the four fields, with ``changes`` on top."""
        return self.client.put("/admin/settings/llm", json={**self.assistant.admin.effective()["llm"], **changes})

    def errors(self, response) -> list[str]:
        return response.json()["detail"]["errors"]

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

    def test_saving_on_with_a_model_groq_does_not_serve_is_refused(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), mock.patch("groq.Groq", GroqWithoutModels):
            response = self.save_llm(mode="on", model="retired/model")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any("retired/model" in e for e in self.errors(response)), self.errors(response))
        self.assertFalse(self.file.exists())

    def test_with_an_admin_on_offline_other_sections_save_but_the_llm_form_explains(self):
        self.assistant.admin.update("llm", {"mode": "on"})
        self.assistant.reload()
        response = self.client.put("/admin/settings/assistant", json={"name": "Asistente de prueba"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("GROQ_API_KEY", self.assistant.describe()["llm_error"])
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


if __name__ == "__main__":
    unittest.main()
