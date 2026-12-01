"""The chat page (src/ui/app.py) survives a failing API: a notice instead of a traceback, and the
message the person typed stays on screen to resend.

The page runs in memory with Streamlit's ``AppTest``. ``requests.request`` is replaced by
``FakeApi``, which answers like the real API (``src/api/server.py``), refuses a message sent
after a different number of turns than it holds, and fails on purpose.
"""
import json
import threading
import time
import unittest
from dataclasses import asdict
from http import HTTPStatus
from unittest import mock
from urllib.parse import urlsplit

import requests
import streamlit as st
from streamlit.testing.v1 import AppTest

from eval.contract import Turn
from src.infra.config import ROOT

PAGE = ROOT / "src" / "ui" / "app.py"
MESSAGE = "Casamiento a la noche, talle 50"
SCENARIO = {"id": "demo", "title": "Demo", "user_id": None, "messages": ["uno", "dos", "tres"]}
SAVE_THEN_TIME_OUT = "save-then-time-out"
"""A ``message_failures`` entry: the API saves the turn, but the page stops waiting first."""
DELETE_THEN_409 = "delete-then-409"
"""A ``message_failures`` entry: the conversation is deleted while its turn runs, and the API answers 409."""
ERROR_BODIES = {
    500: b"Internal Server Error",
    404: {"detail": "unknown session 's1'"},
    409: {"detail": "the conversation was deleted or changed elsewhere while this turn ran; the turn was not saved"},
    422: {"detail": [{"type": "missing", "loc": ["body", "message"], "msg": "Field required"}]},
}
"""What the API answers for each status: FastAPI's own 500 is plain text, the rest JSON."""


def response(status: int, body) -> requests.Response:
    reply = requests.Response()
    reply.status_code = status
    reply.reason = HTTPStatus(status).phrase
    reply.url = "http://localhost:8000"
    if isinstance(body, bytes):
        reply._content = body
        reply.headers["Content-Type"] = "text/plain; charset=utf-8"
    else:
        reply._content = json.dumps(body).encode()
        reply.headers["Content-Type"] = "application/json"
    return reply


def record(turn_id: int, message: str) -> dict:
    """A saved turn, as ``POST /sessions/{id}/messages`` returns it."""
    turn = Turn(turn_id=turn_id, user_input=message, response=f"Respuesta a {message}",
                decision="clarify", missing=["sizes"])
    return {"turn": asdict(turn), "details": {}}


class FakeApi:
    """The API the page talks to, in memory: it saves turns like the real one and fails on purpose.

    ``message_failures`` is consumed one entry per message received: ``None`` answers normally,
    a status answers with ``ERROR_BODIES[status]``, an exception is raised and
    ``SAVE_THEN_TIME_OUT`` saves the turn and then raises ``requests.ReadTimeout``,
    ``DELETE_THEN_409`` deletes the conversation and answers 409. A message whose ``expected_turns``
    differs from the turns saved is refused with 409 and saved nowhere, like the real API.
    ``health`` is what ``GET /health`` answers. With ``list_sessions`` the sidebar lists the
    conversations with turns; otherwise it lists none.
    """

    def __init__(self):
        self.saved: dict[str, list[dict]] = {}
        self.created = 0
        self.posted: list[str] = []
        self.bodies: list[dict] = []
        self.message_failures: list = []
        self.fail_new_session = False
        self.fail_history = False
        self.fail_health = False
        self.list_sessions = False
        self.health = {"status": "ok", "llm": None, "embedding_model": "fake", "assistant": {"name": "Asistente"}}

    def save(self, session_id: str, message: str) -> dict:
        """Add a turn on the server side, as another tab would."""
        turns = self.saved[session_id]
        turns.append(record(len(turns) + 1, message))
        return turns[-1]

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        path = urlsplit(url).path
        parts = path.strip("/").split("/")
        body = kwargs.get("json") or {}
        if method == "GET" and path == "/health":
            if self.fail_health:
                raise requests.ConnectionError("connection refused")
            return response(200, self.health)
        if method == "GET" and path == "/sessions" and self.list_sessions:
            return response(200, [{"session_id": session_id, "user_id": None, "updated_at": time.time(),
                                   "turns": len(turns), "title": turns[0]["turn"]["user_input"]}
                                  for session_id, turns in self.saved.items() if turns])
        if method == "GET" and path in ("/users", "/sessions"):
            return response(200, [])
        if method == "GET" and path == "/scenarios":
            return response(200, [SCENARIO])
        if method == "POST" and path == "/sessions":
            return self.new_session(body["user_id"])
        if method == "GET" and len(parts) == 2:
            return self.history(parts[1])
        if method == "POST" and len(parts) == 3 and parts[2] == "messages":
            return self.message(parts[1], body)
        raise AssertionError(f"unexpected request {method} {path}")

    def new_session(self, user_id) -> requests.Response:
        if self.fail_new_session:
            return response(500, ERROR_BODIES[500])
        self.created += 1
        session_id = f"s{self.created}"
        self.saved[session_id] = []
        return response(201, {"session_id": session_id, "user_id": user_id})

    def history(self, session_id: str) -> requests.Response:
        if self.fail_history:
            raise requests.ConnectionError("connection refused")
        if session_id not in self.saved:
            return response(404, {"detail": f"unknown session {session_id!r}"})
        return response(200, {"session_id": session_id, "user_id": None, "context": {},
                              "own_descriptions": {}, "turns": self.saved[session_id]})

    def message(self, session_id: str, body: dict) -> requests.Response:
        if session_id not in self.saved:
            return response(404, {"detail": f"unknown session {session_id!r}"})
        self.bodies.append(body)
        self.posted.append(body["message"])
        failure = self.message_failures.pop(0) if self.message_failures else None
        if failure == DELETE_THEN_409:
            del self.saved[session_id]
            return response(409, ERROR_BODIES[409])
        if isinstance(failure, int):
            return response(failure, ERROR_BODIES[failure])
        if isinstance(failure, Exception):
            raise failure
        stored, expected = len(self.saved[session_id]), body.get("expected_turns")
        if expected is not None and expected != stored:
            detail = (f"the conversation has {stored} turns, not the {expected} this message was sent after; "
                      "reload it and send the message again")
            return response(409, {"detail": detail})
        saved = self.save(session_id, body["message"])
        if failure == SAVE_THEN_TIME_OUT:
            raise requests.ReadTimeout("read timed out (read timeout=180)")
        return response(200, saved)


class PageClock:
    """``time.time`` and ``time.sleep`` where the page's sleeps return at once and move its clock on.

    The page waits up to two minutes for the API; this makes that wait free. Only the page's
    thread is affected: AppTest's own thread keeps the real clock, which its run timeout uses.
    """

    def __init__(self):
        self.test_thread = threading.current_thread()
        self.skipped = 0.0
        self.real_time, self.real_sleep = time.time, time.sleep

    def time(self) -> float:
        on_page = threading.current_thread() is not self.test_thread
        return self.real_time() + (self.skipped if on_page else 0.0)

    def sleep(self, seconds: float) -> None:
        if threading.current_thread() is self.test_thread:
            self.real_sleep(seconds)
        else:
            self.skipped += seconds


def send(at: AppTest, text: str) -> AppTest:
    return at.chat_input[0].set_value(text).run()


def turns_shown(at: AppTest) -> list[str]:
    """The person's messages in the conversation shown, in order."""
    return [message.markdown[0].value for message in at.chat_message if message.name == "user"]


def notices(at: AppTest) -> str:
    return "\n".join(error.value for error in at.error)


def shown(at: AppTest) -> str:
    """Every text on the page."""
    elements = [*at.markdown, *at.code, *at.error, *at.warning, *at.info, *at.caption]
    return "\n".join(str(element.value) for element in elements)


def button_keys(at: AppTest) -> list:
    return [button.key for button in at.button]


def kept(at: AppTest) -> list[str]:
    """The message kept for «Reenviar», when its button is on the page."""
    return [block.value for block in at.code] if "resend" in button_keys(at) else []


class ChatPageApiErrorsTest(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        self.api = FakeApi()
        self.enterContext(mock.patch("requests.request", side_effect=self.api.request))

    def open_page(self, chat: str | None = None) -> AppTest:
        at = AppTest.from_file(str(PAGE), default_timeout=10)
        if chat is not None:
            at.query_params["chat"] = chat
        return at.run()

    def two_tabs(self, *messages: str) -> tuple[AppTest, AppTest]:
        """Two tabs open on conversation ``s1``, which already has ``messages`` as its turns."""
        self.api.saved["s1"] = []
        self.api.created = 1
        for message in messages:
            self.api.save("s1", message)
        return self.open_page("s1"), self.open_page("s1")

    def test_an_http_error_shows_a_notice_instead_of_a_traceback(self):
        for status, detail in ((500, "Internal Server Error"), (422, "Field required")):
            with self.subTest(status=status):
                self.api.message_failures = [status]
                at = send(self.open_page(), MESSAGE)
                self.assertFalse(at.exception)
                self.assertIn(str(status), notices(at))
                self.assertIn(detail, notices(at))
                self.assertIn(MESSAGE, shown(at))
                self.assertEqual(turns_shown(at), [])
                self.assertIn("resend", button_keys(at))

    def test_an_unreachable_api_shows_a_notice_and_keeps_the_message(self):
        for error in (requests.ConnectionError("connection refused"), requests.ConnectTimeout("connect timeout")):
            with self.subTest(error=type(error).__name__):
                self.api.message_failures = [error]
                at = send(self.open_page(), MESSAGE)
                self.assertFalse(at.exception)
                self.assertIn("No responde la API", notices(at))
                self.assertIn(MESSAGE, shown(at))
                self.assertIn("resend", button_keys(at))
                self.assertNotIn("refresh", button_keys(at))

    def test_resend_sends_the_kept_message_without_retyping(self):
        self.api.message_failures = [500]
        at = send(self.open_page(), MESSAGE)
        self.assertIn("resend", button_keys(at))
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(self.api.posted, [MESSAGE, MESSAGE])
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual(notices(at), "")

    def test_a_failure_stays_with_its_conversation(self):
        self.api.message_failures = [500]
        at = send(self.open_page(), MESSAGE)
        self.assertIn(MESSAGE, shown(at))
        new_conversation = next(button for button in at.sidebar.button if "Nueva conversación" in button.label)
        at = new_conversation.click().run()
        self.assertFalse(at.exception)
        self.assertEqual(notices(at), "")
        self.assertNotIn(MESSAGE, shown(at))

    def test_every_message_sends_how_many_turns_the_tab_shows(self):
        at = send(self.open_page(), "uno")
        send(at, "dos")
        self.assertEqual([body.get("expected_turns") for body in self.api.bodies], [0, 1])

    def test_two_tabs_on_one_conversation_the_stale_one_reloads_and_keeps_its_message(self):
        self.api.saved["s1"] = []
        for message in ("casamiento de noche", "talle 50"):
            self.api.save("s1", message)
        tab_a, tab_b = self.open_page("s1"), self.open_page("s1")
        for message in ("hasta 300 mil", "mejor en azul", "sin camisa"):
            tab_a = send(tab_a, message)
        tab_b = send(tab_b, "que sea gris")
        self.assertFalse(tab_b.exception)
        self.assertEqual(turns_shown(tab_b), ["casamiento de noche", "talle 50", "hasta 300 mil",
                                              "mejor en azul", "sin camisa"])
        self.assertIn("no mostraba", notices(tab_b))
        self.assertIn("que sea gris", shown(tab_b))
        self.assertEqual(len(self.api.saved["s1"]), 5)
        tab_b = tab_b.button(key="resend").click().run()
        self.assertEqual(turns_shown(tab_b)[-1], "que sea gris")
        self.assertEqual(len(self.api.saved["s1"]), 6)
        self.assertEqual(notices(tab_b), "")

    def test_a_stale_tab_keeps_a_message_the_other_tab_also_sent(self):
        self.api.saved["s1"] = []
        for message in ("casamiento de noche", "talle 50"):
            self.api.save("s1", message)
        tab_a, tab_b = self.open_page("s1"), self.open_page("s1")
        for message in ("sí", "hasta 300 mil"):
            tab_a = send(tab_a, message)
        tab_b = send(tab_b, "sí")
        self.assertFalse(tab_b.exception)
        self.assertEqual(turns_shown(tab_b), ["casamiento de noche", "talle 50", "sí", "hasta 300 mil"])
        self.assertIn("no mostraba", notices(tab_b))
        self.assertEqual(kept(tab_b), ["sí"])
        self.assertEqual(len(self.api.saved["s1"]), 4)

    def test_a_resend_that_never_timed_out_keeps_a_message_the_other_tab_also_sent(self):
        """B's «sí» got a 500, so it was not saved; A sent «sí» meanwhile. B's «Reenviar» is not taken for answered."""
        tab_a, tab_b = self.two_tabs("casamiento de noche")
        self.api.message_failures = [500]
        tab_b = send(tab_b, "sí")
        send(tab_a, "sí")
        tab_b = tab_b.button(key="resend").click().run()
        self.assertFalse(tab_b.exception)
        self.assertIn("no mostraba", notices(tab_b))
        self.assertEqual(kept(tab_b), ["sí"])

    def test_a_new_message_after_another_timed_out_keeps_a_message_the_other_tab_also_sent(self):
        """B's «talle 50» timed out unsaved; A sent «sí»; B types «sí». Only the timed-out message itself can be taken for answered."""
        tab_a, tab_b = self.two_tabs("casamiento de noche")
        self.api.message_failures = [requests.ReadTimeout("read timed out (read timeout=180)")]
        tab_b = send(tab_b, "talle 50")
        send(tab_a, "sí")
        tab_b = send(tab_b, "sí")
        self.assertFalse(tab_b.exception)
        self.assertIn("no mostraba", notices(tab_b))
        self.assertEqual(kept(tab_b), ["sí"])

    def test_a_timed_out_resend_is_not_answered_by_an_earlier_turn_with_its_text(self):
        """«sí» was already turn 1; B's second «sí» timed out unsaved; A sent «otro». B's «Reenviar» looks only at the turns saved since the timeout."""
        tab_a, tab_b = self.two_tabs("sí")
        self.api.message_failures = [requests.ReadTimeout("read timed out (read timeout=180)")]
        tab_b = send(tab_b, "sí")
        send(tab_a, "otro")
        tab_b = tab_b.button(key="resend").click().run()
        self.assertFalse(tab_b.exception)
        self.assertIn("no mostraba", notices(tab_b))
        self.assertEqual(kept(tab_b), ["sí"])

    def test_a_conversation_deleted_during_its_turn_is_not_said_to_be_reloaded(self):
        at = send(self.open_page(), "primero")
        self.api.message_failures = [DELETE_THEN_409]
        at = send(at, MESSAGE)
        self.assertFalse(at.exception)
        self.assertNotIn("recargué", notices(at))
        self.assertIn("deleted", notices(at))
        self.assertIn(MESSAGE, shown(at))
        self.assertIn("resend", button_keys(at))
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertIn("Esa conversación ya no existe; empecé una nueva.", notices(at))
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual([saved["turn"]["user_input"] for saved in self.api.saved["s2"]], [MESSAGE])

    def test_resending_a_timed_out_message_the_api_saved_offers_nothing_more(self):
        self.api.message_failures = [SAVE_THEN_TIME_OUT]
        at = send(self.open_page(), "primero")
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), ["primero"])
        self.assertNotIn("resend", button_keys(at))
        self.assertEqual(len(self.api.saved["s1"]), 1)
        self.assertEqual(self.api.posted, ["primero", "primero"])

    def test_a_saved_timeout_whose_resend_fails_again_is_not_offered_twice(self):
        """The first «Reenviar» fails without telling whether the timed-out turn was saved; the next one finds it saved and offers nothing more."""
        cases = (("500", 500, False),
                 ("no connection", requests.ConnectionError("connection refused"), False),
                 ("409 whose reload fails", None, True))
        for name, failure, history_down in cases:
            with self.subTest(failure=name):
                self.api.message_failures = [SAVE_THEN_TIME_OUT, failure]
                at = send(self.open_page(), "primero")
                session_id = f"s{self.api.created}"
                self.api.fail_history = history_down
                at = at.button(key="resend").click().run()
                self.api.fail_history = False
                self.assertIn("resend", button_keys(at))
                at = at.button(key="resend").click().run()
                self.assertFalse(at.exception)
                self.assertEqual(turns_shown(at), ["primero"])
                self.assertNotIn("resend", button_keys(at))
                self.assertEqual(len(self.api.saved[session_id]), 1)

    def test_a_saved_timeout_reopened_from_the_sidebar_is_not_offered_again(self):
        """The turn timed out but was saved; the person starts another conversation and reopens this one from the sidebar, which shows the turn answered, so «Reenviar» is gone."""
        self.api.list_sessions = True
        self.api.message_failures = [SAVE_THEN_TIME_OUT]
        at = send(self.open_page(), "primero")
        new_conversation = next(button for button in at.sidebar.button if "Nueva conversación" in button.label)
        at = new_conversation.click().run()
        at = at.button(key="open-s1").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), ["primero"])
        self.assertNotIn("resend", button_keys(at))
        self.assertEqual(len(self.api.saved["s1"]), 1)

    def test_a_turn_saved_after_a_timeout_is_shown_before_the_next_message_goes(self):
        self.api.message_failures = [SAVE_THEN_TIME_OUT]
        at = send(self.open_page(), "primero")
        at = send(at, "segundo")
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), ["primero"])
        self.assertIn("segundo", shown(at))
        at = at.button(key="resend").click().run()
        self.assertEqual(turns_shown(at), ["primero", "segundo"])
        self.assertEqual(self.api.posted, ["primero", "segundo", "segundo"])

    def test_a_404_starts_a_new_conversation_and_keeps_the_message(self):
        self.api.message_failures = [404]
        at = send(self.open_page(), MESSAGE)
        self.assertFalse(at.exception)
        self.assertNotIn("chat", at.query_params)
        self.assertIn("ya no existe", notices(at))
        self.assertIn(MESSAGE, shown(at))
        at = at.button(key="resend").click().run()
        self.assertEqual([saved["turn"]["user_input"] for saved in self.api.saved["s2"]], [MESSAGE])
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual(at.query_params["chat"], "s2")

    def test_a_timeout_is_not_resent_and_refresh_shows_the_saved_turn(self):
        self.api.message_failures = [SAVE_THEN_TIME_OUT]
        at = send(self.open_page(), MESSAGE)
        self.assertFalse(at.exception)
        self.assertEqual(self.api.posted, [MESSAGE])
        self.assertEqual(turns_shown(at), [])
        self.assertIn("Actualizar", notices(at))
        at = at.button(key="refresh").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual(notices(at), "")
        self.assertEqual(self.api.posted, [MESSAGE])

    def test_refresh_before_the_turn_is_saved_keeps_the_message(self):
        at = send(self.open_page(), "sí")
        self.api.message_failures = [requests.ReadTimeout("read timed out (read timeout=180)")]
        at = send(at, "sí")
        at = at.button(key="refresh").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), ["sí"])
        self.assertIn("Actualizar", notices(at))
        self.assertIn("refresh", button_keys(at))

    def test_an_api_down_past_the_health_cache_keeps_the_message(self):
        clock = PageClock()
        self.enterContext(mock.patch("time.time", clock.time))
        self.enterContext(mock.patch("time.sleep", clock.sleep))
        at = self.open_page()
        self.api.fail_health = True
        st.cache_data.clear()
        at = send(at, MESSAGE)
        self.assertFalse(at.exception)
        self.assertIn("No responde la API", notices(at))
        self.assertIn(MESSAGE, shown(at))
        self.assertEqual(self.api.posted, [])
        self.api.fail_health = False
        at = at.button(key="retry").click().run()
        self.assertIn(MESSAGE, shown(at))
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual(self.api.posted, [MESSAGE])

    def test_refresh_with_the_api_still_down_keeps_the_message(self):
        self.api.message_failures = [SAVE_THEN_TIME_OUT]
        at = send(self.open_page(), MESSAGE)
        self.assertIn("refresh", button_keys(at))
        self.api.fail_history = True
        at = at.button(key="refresh").click().run()
        self.assertFalse(at.exception)
        self.assertIn(MESSAGE, shown(at))
        self.assertIn("refresh", button_keys(at))

    def test_a_conversation_that_cannot_be_stored_keeps_the_message(self):
        self.api.fail_new_session = True
        at = send(self.open_page(), MESSAGE)
        self.assertFalse(at.exception)
        self.assertIn("500", "\n".join(error.value for error in at.main.error))
        self.assertIn(MESSAGE, shown(at))
        self.assertNotIn("refresh", button_keys(at))
        self.api.fail_new_session = False
        at = at.button(key="resend").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(turns_shown(at), [MESSAGE])
        self.assertEqual(at.query_params["chat"], "s1")

    def test_a_prepared_entry_that_fails_midway_names_the_message(self):
        self.api.message_failures = [None, 500]
        at = self.open_page().button(key="scenario-demo").click().run()
        self.assertFalse(at.exception)
        self.assertEqual(self.api.posted, ["uno", "dos"])
        self.assertEqual(turns_shown(at), ["uno"])
        self.assertIn("mensaje 2 de 3", notices(at))
        self.assertIn("dos", shown(at))


if __name__ == "__main__":
    unittest.main()
