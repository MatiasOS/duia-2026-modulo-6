"""The chat API (src/api/server.py) over HTTP, with the assistant and the conversation store replaced by doubles.

``src.api.server`` creates ``<STORAGE_DIR>/images`` when it is imported, so ``setUpClass`` imports it
with ``STORAGE_DIR`` pointing at a temporary folder and ``.env`` (``config.ENV_FILE``) replaced by a
missing file. ``TestClient`` is used without ``with``, so the app's lifespan never starts the real assistant.
"""
import importlib
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

try:
    from fastapi.testclient import TestClient
except ImportError:  # pragma: no cover
    TestClient = None

from src.infra import config


def closed_base() -> dict:
    """``StockDB.describe`` on a base a catalog rebuild has closed."""
    raise sqlite3.ProgrammingError("Cannot operate on a closed database.")


class RebuildingAssistant:
    """An assistant in the middle of a catalog rebuild: its stock base is closed, its kept counts are not."""

    effective = {"assistant": {"name": "Asistente"}}
    stock_counts = {"products": 17, "stock_rows": 53}
    rebuilding = True
    stock_db = SimpleNamespace(describe=closed_base)

    def describe(self) -> dict:
        return {"llm": "offline"}


class FakeStore:
    """The conversation store: it records the limits and the turns it is asked for and runs no turn."""

    def __init__(self):
        self.limits, self.turns = [], []

    def list(self, limit: int) -> list:
        self.limits.append(limit)
        return []

    def run_turn(self, session_id: str, step) -> dict:
        self.turns.append(session_id)
        return {"turn": {}, "details": {}}


@unittest.skipIf(TestClient is None, "fastapi's test client is not installed")
class ServerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        with mock.patch.dict(os.environ, {"STORAGE_DIR": folder.name}), \
                mock.patch.object(config, "ENV_FILE", Path(folder.name) / ".env"):
            cls.server = importlib.import_module("src.api.server")

    def setUp(self):
        self.store = FakeStore()
        self.enterContext(mock.patch.object(self.server, "get_assistant", RebuildingAssistant))
        self.enterContext(mock.patch.object(self.server, "get_store", lambda: self.store))
        self.client = TestClient(self.server.app)

    def test_health_answers_200_from_the_kept_counts_while_the_base_is_closed(self):
        reply = self.client.get("/health")
        self.assertEqual(reply.status_code, 200)
        self.assertEqual((reply.json()["stock"], reply.json()["rebuilding"]),
                         ({"products": 17, "stock_rows": 53}, True))

    def test_the_api_metadata_is_in_english(self):
        schema = self.client.get("/openapi.json").json()
        self.assertEqual(schema["info"]["title"], "Outfit assistant · Module 6 project")
        self.assertIn("Flow: `POST /sessions`", schema["info"]["description"])
        self.assertEqual(schema["components"]["schemas"]["NewSession"]["properties"]["user_id"]["description"],
                         "U-2041, U-3187 or null for a new user")

    def test_a_message_over_2000_characters_is_refused_with_422_before_any_turn(self):
        reply = self.client.post("/sessions/s1/messages", json={"message": "x" * 2001})
        self.assertEqual(reply.status_code, 422)
        self.assertEqual(self.store.turns, [])
        self.assertEqual(self.client.post("/sessions/s1/messages", json={"message": "x" * 2000}).status_code, 200)
        self.assertEqual(self.store.turns, ["s1"])

    def test_a_sessions_limit_outside_1_to_200_is_refused_with_422(self):
        for limit in (-1, 0, 201, 100000):
            with self.subTest(limit=limit):
                self.assertEqual(self.client.get("/sessions", params={"limit": limit}).status_code, 422)
        self.assertEqual(self.store.limits, [])
        for params in ({"limit": 1}, {"limit": 200}, {}):
            self.assertEqual(self.client.get("/sessions", params=params).status_code, 200)
        self.assertEqual(self.store.limits, [1, 200, 50])
