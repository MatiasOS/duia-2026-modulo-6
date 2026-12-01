"""Semantic metrics: which backend computes what, and what each one is fed.

RAGAS and DeepEval are mandatory (ADR-0011) next to the own judge in
``eval/judge/``. This module holds the metric matrix, builds each framework's
input from a trace and applies the n/a rules; it never imports either
package. The scorer that calls them comes from ``eval/metrics/frameworks.py``
and is passed to ``compute``.

A metric without input is n/a (``Score.value`` is None), never 0. An error or a
NaN from a backend is n/a too, flagged with ``Score.error``.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Callable, Optional

from eval.contract import CaseTrace
from eval.judge import judge
from eval.metrics import deterministic

METRIC_BACKENDS: dict[str, list[str]] = {
    "faithfulness": ["ragas", "deepeval", "custom"],
    "answer_relevancy": ["ragas", "deepeval"],
    "context_precision": ["ragas", "deepeval", "custom"],
    "context_recall": ["ragas", "deepeval", "custom"],
    "tool_correctness": ["deepeval", "custom"],
}
"""Metric name -> backends that can compute it."""

BACKENDS = ["ragas", "deepeval", "custom"]
"""Backends in report column order."""

STAGES = {
    "retriever": ("context_precision", "context_recall"),
    "generator": ("faithfulness",),
    "response": ("answer_relevancy",),
    "tools": ("tool_correctness",),
}
"""Pipeline stage -> the metrics that grade it."""

CONTEXT_METRICS = ("faithfulness", "context_precision", "context_recall")
"""Framework metrics that need retrieved contexts to be defined."""


@dataclass(frozen=True)
class Score:
    """One metric of one backend on one case. ``value`` None is n/a."""

    value: Optional[float]
    reason: Optional[str] = None
    error: bool = False
    """True when the backend failed, as opposed to a missing input."""

    def to_dict(self) -> dict:
        return asdict(self)


Scorer = Callable[[str, dict], float]
"""(metric, the framework's input dict) -> score."""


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


def _custom(metric: str, trace: CaseTrace, case: dict, verdicts: Optional[dict]) -> Score:
    if metric == "faithfulness":
        grounded = (verdicts or {}).get("grounded_answer")
        if grounded is None:
            return Score(None, "the judge gave no verdict", error=True)
        answer = grounded["verdict"]
        if answer == "na":
            return Score(None, "the judge answered na")
        return Score(1.0 if answer == "yes" else 0.0)
    if metric == "tool_correctness":
        if "expected_tools" not in case["expected"]:
            return Score(None, "the case has no expected_tools")
        passed = deterministic.check_tools(case["expected"]["expected_tools"], trace.turns[-1])["passed"]
        return Score(1.0 if passed else 0.0)
    retrieval = deterministic.retrieval_metrics(case, trace)
    if retrieval is None:
        return Score(None, "the case has no relevant_contexts")
    return Score(retrieval["precision" if metric == "context_precision" else "recall"])


def compute(
    metric: str,
    backend: str,
    trace: CaseTrace,
    case: dict,
    *,
    scorer: Optional[Scorer] = None,
    verdicts: Optional[dict] = None,
) -> Score:
    """Compute `metric` with `backend` for a single trace.

    ``custom`` needs no scorer: it reads the judge's ``verdicts`` or the
    deterministic checks. ``ragas`` and ``deepeval`` call ``scorer`` with their
    own input. ``context_precision`` and ``context_recall`` are n/a for every backend on a case
    without ``relevant_contexts``. Exceptions from the scorer propagate; the caller isolates them.
    """
    if backend not in METRIC_BACKENDS.get(metric, []):
        raise ValueError(f"{backend} does not compute {metric}")
    if metric in ("context_precision", "context_recall") and not case["expected"].get("relevant_contexts"):
        return Score(None, "the case has no relevant_contexts")
    if backend == "custom":
        return _custom(metric, trace, case, verdicts)
    if metric in CONTEXT_METRICS and not judge.build_evidence(trace.turns[-1]):
        return Score(None, "no retrieved contexts")
    if metric == "tool_correctness" and "expected_tools" not in case["expected"]:
        return Score(None, "the case has no expected_tools")
    inputs = ragas_row(case, trace) if backend == "ragas" else deepeval_case(case, trace)
    value = scorer(metric, inputs)
    if value is None:
        return Score(None, f"{backend} returned no score", error=True)
    if isinstance(value, float) and math.isnan(value):
        return Score(None, f"{backend} returned NaN", error=True)
    return Score(value)


def score_backend(
    backend: str,
    traces: list[CaseTrace],
    cases: dict[str, dict],
    verdicts: dict[str, Optional[dict]],
    build: Callable[[], Optional[Scorer]],
) -> dict[str, dict[str, Score]]:
    """Every metric ``backend`` computes on every trace: case id -> metric -> Score.

    ``build`` makes the scorer (None for ``custom``). When it raises, every score is an error
    carrying ``"<Type>: <message>"``; so is a ``compute`` call that raises, and the loop goes on.
    ``verdicts`` maps a case id to the judge's verdicts, None for a case the judge never reached.
    ``KeyboardInterrupt`` is not an ``Exception`` and propagates.
    """
    metrics = [m for m, names in METRIC_BACKENDS.items() if backend in names]

    def failed(error: Exception) -> Score:
        return Score(None, f"{type(error).__name__}: {error}", error=True)

    try:
        scorer = build()
    except Exception as e:
        return {t.case_id: {m: failed(e) for m in metrics} for t in traces}
    scores: dict[str, dict[str, Score]] = {}
    for trace in traces:
        by_metric = scores.setdefault(trace.case_id, {})
        for metric in metrics:
            try:
                by_metric[metric] = compute(
                    metric, backend, trace, cases[trace.case_id], scorer=scorer, verdicts=verdicts.get(trace.case_id)
                )
            except Exception as e:
                by_metric[metric] = failed(e)
    return scores


def scores_for_comparison(
    scores: dict[str, dict[str, dict[str, Score]]], case_ids: list[str]
) -> dict[str, dict[str, list[Optional[float]]]]:
    """The input of ``compare.compare_scores``: metric -> backend -> one value per case id, None for n/a.

    ``scores`` is case id -> metric -> backend -> Score. A backend appears under a metric only when
    some case holds a score of it, so a backend that has not run yet is not compared.
    """
    out: dict[str, dict[str, list[Optional[float]]]] = {}
    for metric, names in METRIC_BACKENDS.items():
        for backend in names:
            present = [scores.get(case_id, {}).get(metric, {}).get(backend) for case_id in case_ids]
            if any(score is not None for score in present):
                out.setdefault(metric, {})[backend] = [None if s is None else s.value for s in present]
    return out
