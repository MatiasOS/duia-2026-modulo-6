"""The chat page (src/ui/app.py) stores a conversation only once it has a message.

The page runs under Streamlit's ``AppTest`` against a fake API (``requests.request`` is patched),
so each test reads what the page asked the API for: which sessions it created and where it sent
each message.
"""
import json
import re
import time
import unittest
from unittest import mock
from urllib.parse import urlsplit

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from src.infra.config import ROOT

PAGE = str(ROOT / "src" / "ui" / "app.py")
NEW_USER_OPTION = 0
"""The profile selector lists the customer without history first."""
PROFILE = {"id": "U-2041", "purchases": 3, "colors": ["azul"], "price_range": [100000, 300000]}


def turn_record(turn_id: int, message: str) -> dict:
    """What ``POST /sessions/{id}/messages`` answers: the contract ``Turn`` plus display details."""
    turn = {
        "turn_id": turn_id, "user_input": message, "retrieved_contexts": [], "tool_calls": [],
        "response": "¿Qué talle usás?", "recommendation": None, "rankings": None, "decision": "clarify",
        "stages": [], "total_duration_ms": 1.0, "context": {}, "missing": ["sizes"], "citations": [],
        "retrieval_query": "", "candidates": [], "usage": {}, "measured_duration_ms": None,
    }
    return {"turn": turn, "details": {}}


class FakeResponse:
    def __init__(self, status_code: int, payload) -> None:
        self.status_code = status_code
        self.content = json.dumps(payload).encode()
        self._payload = payload

    def json(self):
        return self._payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} from the fake API", response=self)


class FakeApi:
    """The API in memory: it records every request and answers like ``src/api/server.py``."""

    def __init__(self) -> None:
        self.requests = []
        self.scenarios = []
        self.sessions = {}

    def __call__(self, method, url, timeout=None, json=None, **kwargs) -> FakeResponse:
        path = urlsplit(url).path
        self.requests.append((method, path, json))
        return FakeResponse(*self.answer(method, path, json))

    def answer(self, method: str, path: str, body):
        if (method, path) == ("GET", "/health"):
            return 200, {"status": "ok", "assistant": {}, "llm": None, "embedding_model": "fake"}
        if (method, path) == ("GET", "/users"):
            return 200, [PROFILE]
        if (method, path) == ("GET", "/scenarios"):
            return 200, self.scenarios
        if (method, path) == ("POST", "/sessions"):
            session_id = f"s{len(self.sessions) + 1}"
            self.sessions[session_id] = {"user_id": body["user_id"], "turns": [], "updated_at": time.time()}
            return 201, {"session_id": session_id, "user_id": body["user_id"]}
        if (method, path) == ("GET", "/sessions"):
            return 200, self.saved_conversations()
        sent = re.fullmatch(r"/sessions/(\w+)/messages", path)
        if method == "POST" and sent and sent[1] in self.sessions:
            session = self.sessions[sent[1]]
            record = turn_record(len(session["turns"]) + 1, body["message"])
            session["turns"].append(record)
            session["updated_at"] = time.time()
            return 200, record
        opened = re.fullmatch(r"/sessions/(\w+)", path)
        if method == "GET" and opened and opened[1] in self.sessions:
            session = self.sessions[opened[1]]
            return 200, {"session_id": opened[1], "user_id": session["user_id"], "context": {},
                         "own_descriptions": {}, "turns": session["turns"]}
        return 404, {"detail": f"unknown {method} {path}"}

    def saved_conversations(self) -> list:
        saved = [
            {"session_id": session_id, "user_id": s["user_id"], "updated_at": s["updated_at"],
             "turns": len(s["turns"]), "title": s["turns"][0]["turn"]["user_input"]}
            for session_id, s in self.sessions.items() if s["turns"]
        ]
        return sorted(saved, key=lambda c: c["updated_at"], reverse=True)


class ChatPageSessionTest(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        self.api = FakeApi()
        patcher = mock.patch("requests.request", side_effect=self.api)
        patcher.start()
        self.addCleanup(patcher.stop)

    def open_page(self, chat=None) -> AppTest:
        """A new browser tab; with ``chat``, the address carries ``?chat=<id>`` (a reload)."""
        page = AppTest.from_file(PAGE, default_timeout=30)
        if chat is not None:
            page.query_params["chat"] = chat
        page.run()
        self.assertFalse(page.exception)
        return page

    def send(self, page: AppTest, message: str) -> AppTest:
        page.chat_input[0].set_value(message).run()
        self.assertFalse(page.exception)
        return page

    def created(self) -> list:
        return [request for request in self.api.requests if request[:2] == ("POST", "/sessions")]

    def messages(self) -> list:
        return [(path.split("/")[2], body["message"]) for method, path, body in self.api.requests
                if method == "POST" and path.endswith("/messages")]

    def test_opening_the_page_stores_no_conversation(self):
        page = self.open_page()
        self.assertEqual(self.created(), [])
        self.assertNotIn("chat", page.query_params)

    def test_an_unknown_address_falls_back_to_an_unstored_conversation(self):
        page = self.open_page(chat="missing")
        self.assertEqual(len(page.warning), 1)
        self.assertEqual(self.created(), [])
        self.assertNotIn("chat", page.query_params)

    def test_changing_the_profile_and_starting_a_new_conversation_store_nothing(self):
        page = self.send(self.open_page(), "hola")
        self.assertEqual(len(self.created()), 1)
        page.selectbox(key="profile").select_index(NEW_USER_OPTION).run()
        next(button for button in page.sidebar.button if button.label == "Nueva conversación").click().run()
        self.assertFalse(page.exception)
        self.assertEqual(len(self.created()), 1)
        self.assertNotIn("chat", page.query_params)

    def test_a_new_conversation_leaves_the_stored_one_and_its_address_behind(self):
        """With the same profile, «Nueva conversación» is what starts the next conversation."""
        page = self.send(self.open_page(), "hola")
        next(button for button in page.sidebar.button if button.label == "Nueva conversación").click().run()
        self.assertFalse(page.exception)
        self.assertNotIn("chat", page.query_params)
        self.assertEqual([m for m in page.chat_message if m.name == "user"], [])
        self.send(page, "chau")
        self.assertEqual([body for _, _, body in self.created()], [{"user_id": "U-2041"}, {"user_id": "U-2041"}])
        self.assertEqual(self.messages(), [("s1", "hola"), ("s2", "chau")])
        self.assertEqual(page.query_params["chat"], "s2")

    def test_the_first_message_stores_the_conversation_and_puts_it_in_the_address(self):
        page = self.open_page()
        self.assertEqual(self.created(), [])
        self.send(page, "hola")
        self.send(page, "talle 50")
        self.assertEqual(self.created(), [("POST", "/sessions", {"user_id": "U-2041"})])
        self.assertEqual(page.query_params["chat"], "s1")
        self.assertEqual(self.messages(), [("s1", "hola"), ("s1", "talle 50")])

    def test_reloading_the_address_restores_the_conversation(self):
        chat = self.send(self.open_page(), "hola").query_params["chat"]
        before = len(self.created())
        reloaded = self.open_page(chat=chat)
        self.assertEqual([m.markdown[0].value for m in reloaded.chat_message if m.name == "user"], ["hola"])
        self.assertEqual(len(self.created()), before)

    def test_a_new_profile_after_a_stored_conversation_stores_a_new_one(self):
        page = self.send(self.open_page(), "hola")
        page.selectbox(key="profile").select_index(NEW_USER_OPTION).run()
        self.send(page, "chau")
        self.assertEqual([body for _, _, body in self.created()], [{"user_id": "U-2041"}, {"user_id": None}])
        self.assertEqual(self.messages(), [("s1", "hola"), ("s2", "chau")])
        self.assertEqual(page.query_params["chat"], "s2")

    def test_a_prepared_conversation_is_stored_once(self):
        self.api.scenarios = [{"id": "S1", "title": "Caso", "user_id": None, "messages": ["hola", "talle 50"]}]
        page = self.open_page()
        page.button(key="scenario-S1").click().run()
        self.assertFalse(page.exception)
        self.assertEqual(self.created(), [("POST", "/sessions", {"user_id": None})])
        self.assertEqual(self.messages(), [("s1", "hola"), ("s1", "talle 50")])
        self.assertEqual(page.query_params["chat"], "s1")
        self.assertEqual([m.markdown[0].value for m in page.chat_message if m.name == "user"], ["hola", "talle 50"])


if __name__ == "__main__":
    unittest.main()
