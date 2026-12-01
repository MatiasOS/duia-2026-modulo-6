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

from eval.contract import Turn
from src.api.sessions import SessionStore
from src.infra import config
from tests.api.test_sessions import new_state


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


class EchoAssistant:
    """An assistant whose turn echoes the message; ``before_turn``, when set, runs once inside the next turn."""

    def __init__(self):
        self.calls, self.before_turn = [], None

    def run_turn(self, state: dict, message: str):
        self.calls.append(message)
        if self.before_turn is not None:
            hook, self.before_turn = self.before_turn, None
            hook()
        state = {**state, "turn": state["turn"] + 1, "details": {}}
        return state, Turn(turn_id=state["turn"], user_input=message, response="ok",
                           decision="clarify", missing=["sizes"])


class FakeStore:
    """The conversation store: it records the limits and the turns it is asked for and runs no turn."""

    def __init__(self):
        self.limits, self.turns, self.expected = [], [], []

    def list(self, limit: int) -> list:
        self.limits.append(limit)
        return []

    def run_turn(self, session_id: str, step, expected_turns=None) -> dict:
        self.turns.append(session_id)
        self.expected.append(expected_turns)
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

    def real_store(self) -> tuple[SessionStore, EchoAssistant]:
        """A real store in a temporary folder and an echo assistant, both served by the app."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        store, assistant = SessionStore(Path(folder.name) / "sessions.db"), EchoAssistant()
        self.enterContext(mock.patch.object(self.server, "get_store", lambda: store))
        self.enterContext(mock.patch.object(self.server, "get_assistant", lambda: assistant))
        return store, assistant

    def post(self, session: str, body: dict):
        return self.client.post(f"/sessions/{session}/messages", json=body)

    def test_a_message_sent_after_turns_the_tab_never_showed_answers_409_and_runs_no_turn(self):
        store, assistant = self.real_store()
        session = store.create(None, new_state())
        for seen, message in enumerate(("casamiento de noche", "talle 50")):
            self.assertEqual(self.post(session, {"message": message, "expected_turns": seen}).status_code, 200)
        reply = self.post(session, {"message": "que sea gris", "expected_turns": 1})
        self.assertEqual(reply.status_code, 409)
        self.assertEqual(assistant.calls, ["casamiento de noche", "talle 50"])
        self.assertEqual([t["turn"]["user_input"] for t in store.history(session)["turns"]],
                         ["casamiento de noche", "talle 50"])

    def test_a_message_without_a_turn_count_is_saved_after_the_latest_turn(self):
        store, _ = self.real_store()
        session = store.create(None, new_state())
        replies = [self.post(session, {"message": message}) for message in ("hola", "chau")]
        self.assertEqual([r.status_code for r in replies], [200, 200])
        self.assertEqual([r.json()["turn"]["turn_id"] for r in replies], [1, 2])

    def test_a_stale_tab_and_a_conversation_deleted_mid_turn_get_different_409_texts(self):
        store, assistant = self.real_store()
        session = store.create(None, new_state())
        stale = self.post(session, {"message": "que sea gris", "expected_turns": 3})
        assistant.before_turn = lambda: store.delete(session)
        deleted = self.post(session, {"message": "late"})
        self.assertEqual((stale.status_code, deleted.status_code), (409, 409))
        self.assertIn("reload", stale.json()["detail"])
        self.assertNotIn("reload", deleted.json()["detail"])
        self.assertIn("deleted", deleted.json()["detail"])
        self.assertEqual(self.client.get(f"/sessions/{session}").status_code, 404)

    def test_a_negative_turn_count_is_refused_with_422_before_any_turn(self):
        self.assertEqual(self.post("s1", {"message": "hola", "expected_turns": -1}).status_code, 422)
        self.assertEqual(self.store.turns, [])
        self.assertEqual(self.post("s1", {"message": "hola", "expected_turns": 0}).status_code, 200)
        self.assertEqual(self.store.expected, [0])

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

    def test_the_interactive_docs_page_is_served_at_docs(self):
        reply = self.client.get("/docs")
        self.assertEqual(reply.status_code, 200)
        self.assertIn("text/html", reply.headers["content-type"])
        self.assertIn("Outfit assistant · Module 6 project", reply.text)
        self.assertIn("/openapi.json", reply.text)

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
