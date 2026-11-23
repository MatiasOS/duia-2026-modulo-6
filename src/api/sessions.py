"""Conversations that survive a restart: the contract state and every turn, in SQLite.

``storage/conversations.db`` (next to the stock base, ignored by git). Each turn
is run and stored under one lock, and the state is written only if nobody else
advanced the conversation meanwhile, so two tabs on the same conversation cannot
interleave turns. The page keeps the session id in its address (``?chat=<id>``),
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
    """The conversation advanced while this turn ran (another tab sent a message)."""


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

    def run_turn(self, session_id: str, step: Any) -> dict:
        """Advance the conversation with ``step(state) -> (new_state, record)`` and persist both."""
        with self._lock, closing(self._connect()) as db:
            previous = self._state_row(db, session_id)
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

        The title is the first message, so the user recognizes the conversation.
        """
        with closing(self._connect()) as db:
            rows = db.execute(
                "SELECT s.id, s.user_id, s.updated_at, COUNT(t.turn_id), "
                "(SELECT record FROM turns WHERE session_id = s.id ORDER BY turn_id LIMIT 1) "
                "FROM sessions s LEFT JOIN turns t ON t.session_id = s.id "
                "GROUP BY s.id ORDER BY s.updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        conversations = []
        for session_id, user_id, updated_at, turns, first in rows:
            if not turns:
                continue  # an empty conversation is not worth listing
            title = json.loads(first)["turn"]["user_input"] if first else ""
            conversations.append({"session_id": session_id, "user_id": user_id, "updated_at": updated_at,
                                  "turns": turns, "title": title})
        return conversations

    def delete(self, session_id: str) -> None:
        with closing(self._connect()) as db, db:
            db.execute("DELETE FROM turns WHERE session_id = ?", (session_id,))
            db.execute("DELETE FROM sessions WHERE id = ?", (session_id,))
