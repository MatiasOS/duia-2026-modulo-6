"""Conversations that survive a restart: the contract state and every turn, in SQLite.

``storage/conversations.db`` (next to the stock base, ignored by git). Three checks keep a
conversation's turns in order, each for its own case:

- One lock per store runs each turn and saves it before the next starts, so two turns of
  one API process never interleave.
- ``expected_turns``, when the client sends it, is how many turns it showed. A different
  count means it missed some (another tab, or a turn saved after it stopped waiting):
  ``StaleConversation``, raised before the turn runs, so no LLM call is spent and nothing is saved.
- The state is written only if it is still the one read (``UPDATE … AND state = ?``). That
  catches a writer outside the lock, a second API process on the same ``storage/`` or a
  ``delete`` during the turn: ``ConcurrentTurn``, and nothing is saved.

The page keeps the session id in its address (``?chat=<id>``),
so reloading the page or restarting ``run.py`` brings the conversation back.

This answers the assignment's persistence point with a concrete operation: save
and restore the state of a conversation (the store is relational and local; a
document store would hold the same JSON documents).
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from typing import Any, Optional

from eval.contract import RequestContext

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id         TEXT PRIMARY KEY,
    user_id    TEXT,
    state      TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS turns (
    session_id TEXT NOT NULL REFERENCES sessions (id),
    turn_id    INTEGER NOT NULL,
    record     TEXT NOT NULL,
    PRIMARY KEY (session_id, turn_id)
);
"""


class UnknownSession(KeyError):
    """No conversation with that id."""


class ConcurrentTurn(RuntimeError):
    """The conversation was deleted, or changed by a writer outside this store's lock (another API process), while this turn ran; nothing was saved."""


class StaleConversation(RuntimeError):
    """The client sent its message after a different number of turns than the conversation has: it did not see the latest ones (another tab, or a turn saved after the client stopped waiting)."""

    def __init__(self, session_id: str, expected: int, stored: int) -> None:
        super().__init__(session_id, expected, stored)
        self.session_id = session_id
        self.expected = expected
        self.stored = stored


def encode_state(state: dict) -> str:
    return json.dumps({**state, "context": asdict(state["context"])}, ensure_ascii=False)


def decode_state(raw: str) -> dict:
    state = json.loads(raw)
    state["context"] = RequestContext(**state["context"])
    return state


class SessionStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        with closing(self._connect()) as db, db:
            db.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        return sqlite3.connect(self.path, timeout=10)

    def create(self, user_id: Optional[str], state: dict) -> str:
        session_id = uuid.uuid4().hex
        now = time.time()
        with closing(self._connect()) as db, db:
            db.execute("INSERT INTO sessions VALUES (?, ?, ?, ?, ?)",
                       (session_id, user_id, encode_state(state), now, now))
        return session_id

    def _state_row(self, db: sqlite3.Connection, session_id: str) -> str:
        row = db.execute("SELECT state FROM sessions WHERE id = ?", (session_id,)).fetchone()
        if row is None:
            raise UnknownSession(session_id)
        return row[0]

    def state(self, session_id: str) -> dict:
        with closing(self._connect()) as db:
            return decode_state(self._state_row(db, session_id))

    def history(self, session_id: str) -> dict:
        with closing(self._connect()) as db:
            state = decode_state(self._state_row(db, session_id))
            rows = db.execute("SELECT record FROM turns WHERE session_id = ? ORDER BY turn_id",
                              (session_id,)).fetchall()
        return {
            "session_id": session_id,
            "user_id": state["user_id"],
            "context": asdict(state["context"]),
            "own_descriptions": state["own_descriptions"],
            "turns": [json.loads(r[0]) for r in rows],
        }

    def run_turn(self, session_id: str, step: Any, expected_turns: Optional[int] = None) -> dict:
        """Advance the conversation with ``step(state) -> (new_state, record)`` and persist both.

        ``expected_turns`` is how many turns the client showed; ``None`` skips the check.
        Raises ``UnknownSession`` (no such conversation), ``StaleConversation`` (the count
        differs from the stored turns; ``step`` did not run) or ``ConcurrentTurn`` (the state
        changed, or the conversation was deleted, while ``step`` ran).
        """
        with self._lock, closing(self._connect()) as db:
            previous = self._state_row(db, session_id)
            if expected_turns is not None:
                stored = db.execute("SELECT COUNT(*) FROM turns WHERE session_id = ?",
                                    (session_id,)).fetchone()[0]
                if stored != expected_turns:
                    raise StaleConversation(session_id, expected_turns, stored)
            state, record = step(decode_state(previous))
            with db:
                updated = db.execute(
                    "UPDATE sessions SET state = ?, updated_at = ? WHERE id = ? AND state = ?",
                    (encode_state(state), time.time(), session_id, previous),
                )
                if updated.rowcount != 1:
                    raise ConcurrentTurn(session_id)
                db.execute("INSERT INTO turns VALUES (?, ?, ?)",
                           (session_id, record["turn"]["turn_id"], json.dumps(record, ensure_ascii=False)))
        return record

    def list(self, limit: int = 50) -> list[dict]:
        """Recent conversations, newest first, for the page's sidebar.

        The title is the first message, so the user recognizes the conversation. An empty
        conversation is not listed and does not count toward ``limit``: the join keeps only
        sessions with turns before the limit applies.
        """
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT s.id, s.user_id, s.updated_at, COUNT(t.turn_id), "
                "(SELECT record FROM turns WHERE session_id = s.id ORDER BY turn_id LIMIT 1) "
                "FROM sessions s JOIN turns t ON t.session_id = s.id "
                "GROUP BY s.id ORDER BY s.updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"session_id": session_id, "user_id": user_id, "updated_at": updated_at, "turns": turns,
                 "title": json.loads(first)["turn"]["user_input"]}
                for session_id, user_id, updated_at, turns, first in rows]

    def delete(self, session_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
            db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
