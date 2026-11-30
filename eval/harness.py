"""Harness: replays a case against an assistant, turn by turn.

The harness owns ``run_case`` so the anti-leak rule is structural: the
assistant receives the user id and the messages, never the case. It also
times every turn with its own clock, independent of what the agent reports.
"""
from __future__ import annotations

import importlib
import time

from eval.contract import Assistant, CaseTrace


def run_case(assistant: Assistant, case: dict) -> CaseTrace:
    """Feed ``case["input"]`` to the assistant and collect one Turn per message.

    The trace's ``meta`` carries the run metadata (model, temperature, prompt version)
    when the assistant reports it through ``describe()``.
    """
    case_input = case["input"]
    state = assistant.new_state(case_input.get("user_id"))
    turns = []
    for message in case_input["messages"]:
        start = time.perf_counter()
        state, turn = assistant.run_turn(state, message)
        turn.measured_duration_ms = (time.perf_counter() - start) * 1000
        turns.append(turn)
    describe = getattr(assistant, "describe", None)
    meta = dict(describe()) if callable(describe) else {}
    return CaseTrace(case_id=case["id"], turns=turns, meta=meta)


def load_assistant(path: str) -> Assistant:
    """Load an assistant from ``module:attribute`` (e.g. ``src.agent:OutfitAssistant``).

    The attribute may be an instance or a class; a class is instantiated with
    no arguments.
    """
    module, _, attribute = path.partition(":")
    if not attribute:
        raise ValueError(f"expected 'module:attribute', got {path!r}")
    target = getattr(importlib.import_module(module), attribute)
    assistant = target() if isinstance(target, type) else target
    if not isinstance(assistant, Assistant):
        raise TypeError(
            f"{path} is a {type(assistant).__name__}, not an assistant: "
            "it does not implement new_state and run_turn (see eval/contract.py)"
        )
    return assistant
