"""Test doubles and shared fixtures for the evaluation's own tests."""
from __future__ import annotations

import functools
from types import SimpleNamespace
from typing import Callable, Optional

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


class Corrupter:
    """Wraps the mock and breaks every turn of the first conversation it serves after ``arm``.

    It returns a malformed trace instead of raising, so the benchmark sees the
    output of a half-written agent. Unarmed, it is the mock.
    """

    def __init__(self) -> None:
        self._mock = MockAssistant(seed())
        self._corrupt: Optional[Callable[[Turn], None]] = None
        self._conversations = 0

    def arm(self, corrupt: Callable[[Turn], None]) -> None:
        self._corrupt = corrupt
        self._conversations = 0

    def new_state(self, user_id: Optional[str] = None) -> dict:
        self._conversations += 1
        return {"conversation": self._conversations, "mock": self._mock.new_state(user_id)}

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        mock_state, turn = self._mock.run_turn(state["mock"], message)
        if self._corrupt is not None and state["conversation"] == 1:
            self._corrupt(turn)
        return {**state, "mock": mock_state}, turn


class Described:
    """Wraps the mock and reports ``meta`` through ``describe()``, the way the real agent reports its settings."""

    def __init__(self, meta: dict) -> None:
        self._mock = MockAssistant(seed())
        self._meta = meta

    def new_state(self, user_id: Optional[str] = None) -> dict:
        return self._mock.new_state(user_id)

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        return self._mock.run_turn(state, message)

    def describe(self) -> dict:
        return dict(self._meta)


class ReportsUsage:
    """Wraps the mock and reports, on every turn, a usage key the evaluation does not know.

    It stands in for an agent that counts something new in ``Turn.usage`` (here one
    rejected LLM explanation per turn).
    """

    def __init__(self) -> None:
        self._mock = MockAssistant(seed())

    def new_state(self, user_id: Optional[str] = None) -> dict:
        return self._mock.new_state(user_id)

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        state, turn = self._mock.run_turn(state, message)
        turn.usage = {**turn.usage, "explanations_rejected": 1}
        return state, turn


class FlakyLLM:
    """A judge ``llm`` that answers like ``answer`` except on call ``n``.

    On that call it returns ``failure`` when it is a string (a malformed reply)
    and raises it when it is an exception (the API failed). ``prompts`` keeps
    every prompt it received, so a test can tell whether the caller stopped.
    """

    def __init__(self, n: int, failure: str | Exception, answer: Callable[[str], str]) -> None:
        self.n = n
        self.failure = failure
        self.answer = answer
        self.prompts: list[str] = []

    def __call__(self, prompt: str) -> str:
        self.prompts.append(prompt)
        if len(self.prompts) != self.n:
            return self.answer(prompt)
        if isinstance(self.failure, Exception):
            raise self.failure
        return self.failure


class FakeOpenAI:
    """An OpenAI-compatible client that answers with ``reply(request)`` and counts fixed token usage.

    ``requests`` keeps the keyword arguments of every ``chat.completions.create`` call;
    ``models`` is what ``models.list()`` serves. When ``reply`` raises, ``create`` raises.
    """

    def __init__(
        self,
        reply: Callable[[dict], str],
        models: tuple[str, ...] = ("gpt-4.1-mini",),
        usage: tuple[int, int] = (10, 5),
    ) -> None:
        self.requests: list[dict] = []
        self._reply = reply
        self._usage = usage
        self._models = models
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self.models = SimpleNamespace(list=self._list)

    def _create(self, **kwargs):
        self.requests.append(kwargs)
        content = self._reply(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))],
            usage=SimpleNamespace(prompt_tokens=self._usage[0], completion_tokens=self._usage[1]),
        )

    def _list(self):
        return SimpleNamespace(data=[SimpleNamespace(id=model) for model in self._models])


spy = Spy()
crasher = Crasher()
corrupter = Corrupter()
altered = Described({"agent_model": "mock", "admin_overrides": ["llm", "prompts"]})
unaltered = Described({"agent_model": "mock"})
reports_usage = ReportsUsage()
