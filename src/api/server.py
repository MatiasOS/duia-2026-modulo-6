"""HTTP API of the assistant (FastAPI).

    uvicorn src.api.server:app --port 8000      (or ``python run.py``, which also starts the page)

A session is one conversation: the contract state (``new_state``) advanced one
message at a time with ``run_turn`` and saved in ``storage/conversations.db``
(``sessions.py``), so it survives a restart. The page (``src/ui``)
is a client of this API.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from typing import Annotated, Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.api.admin import build_router
from src.infra.config import load_settings

from src.api.scenarios import SCENARIOS
from src.api.sessions import ConcurrentTurn, SessionStore, StaleConversation, UnknownSession

MESSAGE_MAX_CHARS = 2000
"""The longest message a turn takes; the chat page's input stops at the same length."""

_assistant = None
_store: Optional[SessionStore] = None


def get_assistant():
    """The assistant, built once.

    The embedding model is loaded right away: the first query would otherwise take ~30 s.
    """
    global _assistant
    if _assistant is None:
        from src.agent import OutfitAssistant

        _assistant = OutfitAssistant()
        _assistant.retriever.search("casamiento de noche", 1, kind="guide")
    return _assistant


def get_store() -> SessionStore:
    global _store
    if _store is None:
        _store = SessionStore(get_assistant().settings.storage_dir / "conversations.db")
    return _store


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_assistant()
    yield


app = FastAPI(
    title="Outfit assistant · Module 6 project",
    description=(
        "Conversational assistant that puts together a party outfit from the user's own clothes "
        "and the store catalog (RAG over product sheets and guides, plus size, stock and price checks in SQLite). "
        "Flow: `POST /sessions` → `POST /sessions/{id}/messages` (once per message). "
        "`GET /scenarios` lists prepared conversations."
    ),
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
)


app.include_router(build_router(lambda: get_assistant()))
_images = load_settings().storage_dir / "images"
"""Uploaded product images (admin page), served at /images/<file>."""
_images.mkdir(parents=True, exist_ok=True)
app.mount("/images", StaticFiles(directory=_images), name="images")


class NewSession(BaseModel):
    user_id: Optional[str] = Field(None, description="U-2041, U-3187 or null for a new user")


class Message(BaseModel):
    message: str = Field(..., min_length=1, max_length=MESSAGE_MAX_CHARS, examples=["Tengo un casamiento a la noche en enero."])
    expected_turns: Optional[int] = Field(
        None, ge=0,
        description="How many turns the sender was shown. A different count from the saved turns answers 409 and runs no turn; leave it out to skip the check.")


@app.get("/health")
def health() -> dict:
    """Report the status, how the assistant runs, the stock counts kept at the last open and whether a rebuild runs.

    It never reads the stock base itself, because a catalog rebuild closes it for its whole run:
    the counts are the ones kept when it was opened, and ``rebuilding`` says a rebuild is running.
    """
    assistant = get_assistant()
    return {"status": "ok", **assistant.describe(), "stock": assistant.stock_counts,
            "rebuilding": assistant.rebuilding, "assistant": assistant.effective["assistant"]}


@app.get("/users")
def users() -> list[dict]:
    """The demo user profiles (history used by the ``profile`` stage)."""
    return list(get_assistant().profiles.values())


@app.get("/scenarios")
def scenarios() -> list[dict]:
    """Prepared conversations: a successful one, a problematic one and three more."""
    return SCENARIOS


@app.post("/sessions", status_code=201)
def create_session(body: NewSession) -> dict:
    assistant = get_assistant()
    if body.user_id is not None and body.user_id not in assistant.profiles:
        raise HTTPException(404, f"unknown user {body.user_id!r}; use one of {sorted(assistant.profiles)} or null")
    session_id = get_store().create(body.user_id, assistant.new_state(body.user_id))
    return {"session_id": session_id, "user_id": body.user_id}


@app.get("/sessions")
def list_sessions(limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict]:
    """Saved conversations, newest first: id, profile, first message, turns and last activity."""
    return get_store().list(limit)


@app.post("/sessions/{session_id}/messages")
def send_message(session_id: str, body: Message) -> dict:
    """Run one turn. Returns the contract ``Turn`` plus display details (product names, sources by facet).

    When ``expected_turns`` is given and the conversation has a different number of saved turns, it answers 409
    and runs no turn; without it the message is added after the latest turn.
    """
    assistant = get_assistant()

    def step(state: dict):
        state, turn = assistant.run_turn(state, body.message)
        return state, {"turn": asdict(turn), "details": state["details"]}

    try:
        return get_store().run_turn(session_id, step, expected_turns=body.expected_turns)
    except UnknownSession:
        raise HTTPException(404, f"unknown session {session_id!r}") from None
    except StaleConversation as stale:
        raise HTTPException(
            409,
            f"the conversation has {stale.stored} turns, not the {stale.expected} this message was sent after; "
            "reload it and send the message again") from None
    except ConcurrentTurn:
        raise HTTPException(
            409, "the conversation was deleted or changed elsewhere while this turn ran; the turn was not saved") from None


@app.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    """The conversation so far: profile, accumulated context and every turn (restores the page)."""
    try:
        return get_store().history(session_id)
    except UnknownSession:
        raise HTTPException(404, f"unknown session {session_id!r}") from None


@app.delete("/sessions/{session_id}", status_code=204)
def delete_session(session_id: str) -> None:
    get_store().delete(session_id)
