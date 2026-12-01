"""Conversations saved in SQLite: they survive a new store (a restart), refuse a turn from a client that did not see the latest turns, and refuse a turn whose conversation changed under it."""
import tempfile
import threading
import time
import unittest
from pathlib import Path

from eval.contract import RequestContext
from src.api.sessions import ConcurrentTurn, SessionStore, StaleConversation, UnknownSession


def new_state(user_id=None):
    return {"user_id": user_id, "context": RequestContext(), "own_descriptions": {}, "turn": 0, "details": {}}


def step(message):
    def run(state):
        state = {**state, "turn": state["turn"] + 1,
                 "context": RequestContext(event="night_wedding", sizes={"jacket": 50})}
        return state, {"turn": {"turn_id": state["turn"], "user_input": message}, "details": {}}
    return run


class SessionStoreTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.path = Path(self._tmp.name) / "conversations.db"
        self.store = SessionStore(self.path)

    def tearDown(self):
        self._tmp.cleanup()

    def test_a_conversation_survives_a_restart(self):
        session = self.store.create("U-2041", new_state("U-2041"))
        self.store.run_turn(session, step("hola"))
        self.store.run_turn(session, step("talle 50"))
        restarted = SessionStore(self.path)
        history = restarted.history(session)
        self.assertEqual(history["user_id"], "U-2041")
        self.assertEqual([t["turn"]["user_input"] for t in history["turns"]], ["hola", "talle 50"])
        self.assertEqual(history["context"]["sizes"], {"jacket": 50})

    def test_sessions_are_independent(self):
        a, b = self.store.create(None, new_state()), self.store.create(None, new_state())
        self.store.run_turn(a, step("x"))
        self.assertEqual(len(self.store.history(a)["turns"]), 1)
        self.assertEqual(self.store.history(b)["turns"], [])

    def test_the_list_shows_conversations_newest_first_titled_by_their_first_message(self):
        """The list shows conversations newest first, titled by their first message.

        A conversation without turns is empty and not listed.
        """
        older, newer = self.store.create(None, new_state()), self.store.create("U-2041", new_state("U-2041"))
        self.store.create(None, new_state())
        self.store.run_turn(older, step("primer pedido"))
        self.store.run_turn(newer, step("segundo pedido"))
        listed = self.store.list()
        self.assertEqual([c["session_id"] for c in listed], [newer, older])
        self.assertEqual((listed[0]["title"], listed[0]["user_id"], listed[0]["turns"]), ("segundo pedido", "U-2041", 1))

    def test_a_conversation_is_listed_however_many_empty_sessions_came_after_it(self):
        saved = self.store.create("U-2041", new_state("U-2041"))
        self.store.run_turn(saved, step("hola"))
        for _ in range(60):
            self.store.create(None, new_state())
        self.assertEqual([c["session_id"] for c in self.store.list()], [saved])

    def test_the_limit_counts_only_conversations_with_turns(self):
        """Empty sessions between conversations do not take places in the list."""
        _, dos, tres = (self._conversation_followed_by_empty_sessions(m) for m in ("uno", "dos", "tres"))
        self.assertEqual([c["session_id"] for c in self.store.list(limit=2)], [tres, dos])

    def _conversation_followed_by_empty_sessions(self, message):
        session = self.store.create(None, new_state())
        self.store.run_turn(session, step(message))
        for _ in range(3):
            self.store.create(None, new_state())
        return session

    def test_an_unknown_session_is_an_error(self):
        with self.assertRaises(UnknownSession):
            self.store.history("nope")

    def test_a_turn_that_raced_another_is_refused(self):
        """A writer outside this store's lock rewrites the state while the turn runs (in the app, a second API process on the same ``storage/``): the ``UPDATE … AND state = ?`` condition refuses the turn."""
        session = self.store.create(None, new_state())

        def racing(state):
            """A second store, as another API process would, rewrites the state mid-turn."""
            other = SessionStore(self.path)
            with other._connect() as db:
                db.execute("UPDATE sessions SET state = ? WHERE id = ?", ('{"changed": 1}', session))
            return step("late")(state)

        with self.assertRaises(ConcurrentTurn):
            self.store.run_turn(session, racing)

    def test_a_stale_tab_is_refused_before_its_turn_runs(self):
        """The brief's two tabs: B saw 2 turns, then A sent 3; B's message is refused, not appended."""
        session = self.store.create(None, new_state())
        for seen, message in enumerate(("casamiento de noche", "talle 50")):
            self.store.run_turn(session, step(message), expected_turns=seen)
        tab_a = self.store.history(session)["turns"]
        tab_b = self.store.history(session)["turns"]
        for message in ("hasta 300 mil", "mejor en azul", "sin camisa"):
            tab_a.append(self.store.run_turn(session, step(message), expected_turns=len(tab_a)))
        ran = []

        def tab_b_turn(state):
            ran.append(state)
            return step("que sea gris")(state)

        with self.assertRaises(StaleConversation) as refused:
            self.store.run_turn(session, tab_b_turn, expected_turns=len(tab_b))
        self.assertEqual((refused.exception.expected, refused.exception.stored), (2, 5))
        with self.assertRaises(StaleConversation):
            self.store.run_turn(session, tab_b_turn, expected_turns=9)
        with self.assertRaises(StaleConversation):
            self.store.run_turn(session, tab_b_turn, expected_turns=0)
        self.assertEqual(ran, [])
        self.assertEqual([t["turn"]["turn_id"] for t in self.store.history(session)["turns"]], [1, 2, 3, 4, 5])
        self.assertEqual(self.store.run_turn(session, step("que sea gris"), expected_turns=5)["turn"]["turn_id"], 6)

    def test_a_request_that_waited_for_a_turn_sent_after_the_same_turns_is_refused(self):
        """Two requests sent after the same turns, the second arriving while the first one's turn runs (the page's timed-out request and its «Reenviar»): the count is checked under the lock, so only the first is saved and the second's turn never runs."""
        session = self.store.create(None, new_state())
        self.store.run_turn(session, step("casamiento de noche"))
        first_running, second_sent = threading.Event(), threading.Event()
        second_ran, outcome = [], {}

        def slow_first(state):
            first_running.set()
            second_sent.wait(5)
            time.sleep(0.2)
            return step("talle 50")(state)

        def second_turn(state):
            second_ran.append(state)
            return step("talle 50")(state)

        def send_second():
            second_sent.set()
            try:
                self.store.run_turn(session, second_turn, expected_turns=1)
                outcome["second"] = "saved"
            except StaleConversation:
                outcome["second"] = "stale"

        first = threading.Thread(target=self.store.run_turn, args=(session, slow_first), kwargs={"expected_turns": 1})
        first.start()
        first_running.wait(5)
        second = threading.Thread(target=send_second)
        second.start()
        first.join(10)
        second.join(10)
        self.assertEqual(outcome, {"second": "stale"})
        self.assertEqual(second_ran, [])
        self.assertEqual([t["turn"]["user_input"] for t in self.store.history(session)["turns"]],
                         ["casamiento de noche", "talle 50"])

    def test_the_right_turn_count_or_none_saves_the_turn_as_before(self):
        session = self.store.create(None, new_state())
        self.store.run_turn(session, step("hola"), expected_turns=0)
        self.store.run_turn(session, step("talle 50"), expected_turns=1)
        self.store.run_turn(session, step("sin número"))
        self.assertEqual([t["turn"]["user_input"] for t in self.store.history(session)["turns"]],
                         ["hola", "talle 50", "sin número"])

    def test_an_unknown_session_is_unknown_whatever_the_turn_count(self):
        with self.assertRaises(UnknownSession):
            self.store.run_turn("nope", step("x"), expected_turns=0)

    def test_a_conversation_deleted_while_its_turn_runs_is_refused_and_stays_deleted(self):
        session = self.store.create(None, new_state())
        self.store.run_turn(session, step("hola"))

        def deleted_meanwhile(state):
            self.store.delete(session)
            return step("late")(state)

        with self.assertRaises(ConcurrentTurn):
            self.store.run_turn(session, deleted_meanwhile, expected_turns=1)
        with self.assertRaises(UnknownSession):
            self.store.history(session)


if __name__ == "__main__":
    unittest.main()
