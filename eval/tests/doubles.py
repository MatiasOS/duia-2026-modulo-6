"""Test doubles and shared fixtures for the evaluation's own tests."""
from __future__ import annotations

import functools
from typing import Optional

from eval import harness
from eval.contract import CaseTrace, Turn
from eval.mock_assistant import MockAssistant
from eval.run_benchmark import load_cases
from eval.seed import load


@functools.lru_cache(maxsize=None)
def seed():
    return load()


@functools.lru_cache(maxsize=None)
def cases() -> dict[str, dict]:
    return {c["id"]: c for c in load_cases()}


def mock_trace(case_id: str) -> CaseTrace:
    """A fresh, conformant trace of the mock for a case (safe to mutate)."""
    return harness.run_case(MockAssistant(seed()), cases()[case_id])


class Spy:
    """Wraps the mock and records everything the harness hands to the assistant."""

    def __init__(self) -> None:
        self._mock = MockAssistant(seed())
        self.user_ids: list[Optional[str]] = []
        self.messages: list[str] = []

    def new_state(self, user_id: Optional[str] = None) -> dict:
        self.user_ids.append(user_id)
        return self._mock.new_state(user_id)

    def run_turn(self, state: dict, message) -> tuple[dict, Turn]:
        self.messages.append(message)
        return self._mock.run_turn(state, message)


class Crasher:
    """An assistant that crashes on the first turn."""

    def new_state(self, user_id: Optional[str] = None) -> dict:
        return {}

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        raise RuntimeError("no connection to the LLM")


spy = Spy()
crasher = Crasher()
