"""Semantic metrics: which backend computes what, and what each one is fed.

Scope (ADR-0006): the mandatory semantic layer is the own judge in
``eval/judge/``. RAGAS and DeepEval are an optional extension; this module
keeps their metric matrix and builds their inputs from a trace, so adopting
them later is an adapter and not a rewrite.

The adapters return plain dicts with each framework's field names and import
neither package. Check the names against the installed version before use.
"""
from __future__ import annotations

from eval.contract import CaseTrace
from eval.judge import judge

METRIC_BACKENDS: dict[str, list[str]] = {
    "faithfulness": ["ragas", "deepeval", "custom"],
    "answer_relevancy": ["ragas", "deepeval", "custom"],
    "context_precision": ["ragas", "deepeval", "custom"],
    "context_recall": ["ragas", "deepeval", "custom"],
    "context_relevance": ["ragas", "deepeval"],
    "answer_correctness": ["ragas", "custom"],
    "tool_correctness": ["deepeval", "custom"],
    "task_completion": ["deepeval", "custom"],
}
"""Metric name -> backends that can compute it."""

BACKENDS = ["ragas", "deepeval", "custom"]


def _request(trace: CaseTrace) -> str:
    """The user's side of the whole conversation: the last message alone is not a request."""
    return "\n".join(t.user_input for t in trace.turns)


def ragas_row(case: dict, trace: CaseTrace) -> dict:
    """A RAGAS single-turn row for the final turn of a trace."""
    final = trace.turns[-1]
    return {
        "user_input": _request(trace),
        "retrieved_contexts": judge.build_evidence(final),
        "response": final.response,
        "reference": case["expected"]["reference_answer"],
    }


def deepeval_case(case: dict, trace: CaseTrace) -> dict:
    """The fields of a DeepEval test case for the final turn of a trace."""
    final = trace.turns[-1]
    return {
        "input": _request(trace),
        "actual_output": final.response,
        "retrieval_context": judge.build_evidence(final),
        "expected_output": case["expected"]["reference_answer"],
        "tools_called": [
            {"name": tc.name, "input_parameters": tc.arguments, "output": tc.result} for tc in final.tool_calls
        ],
        "expected_tools": [
            {"name": t["name"], "input_parameters": t.get("arguments", {})}
            for t in case["expected"].get("expected_tools", [])
        ],
    }


def compute(metric: str, backend: str, trace: CaseTrace, case: dict) -> float:
    """Compute `metric` with `backend` for a single trace.

    STUB for ``ragas`` and ``deepeval``: they need the judge model and the
    packages. The own judge does not go through here: see ``eval/judge/judge.py``.
    """
    if backend not in METRIC_BACKENDS.get(metric, []):
        raise ValueError(f"{backend} does not compute {metric}")
    raise NotImplementedError(
        f"{backend}.{metric} is not implemented: it is an extension (ADR-0006) and the judge model "
        "is not chosen yet. Use ragas_row / deepeval_case to build the input."
    )
