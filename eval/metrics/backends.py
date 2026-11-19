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
from eval.judge import juez

# metric name -> backends that can compute it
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

BACKENDS = ["ragas", "deepeval", "custom"]


def _pedido(trace: CaseTrace) -> str:
    """The user's side of the whole conversation: the last message alone is not a request."""
    return "\n".join(t.user_input for t in trace.turnos)


def fila_ragas(caso: dict, trace: CaseTrace) -> dict:
    """A RAGAS single-turn row for the final turn of a trace."""
    final = trace.turnos[-1]
    return {
        "user_input": _pedido(trace),
        "retrieved_contexts": juez.construir_evidencia(final),
        "response": final.response,
        "reference": caso["esperado"]["respuesta_referencia"],
    }


def caso_deepeval(caso: dict, trace: CaseTrace) -> dict:
    """The fields of a DeepEval test case for the final turn of a trace."""
    final = trace.turnos[-1]
    return {
        "input": _pedido(trace),
        "actual_output": final.response,
        "retrieval_context": juez.construir_evidencia(final),
        "expected_output": caso["esperado"]["respuesta_referencia"],
        "tools_called": [
            {"name": tc.nombre, "input_parameters": tc.argumentos, "output": tc.resultado}
            for tc in final.tool_calls
        ],
        "expected_tools": [
            {"name": t["nombre"], "input_parameters": t.get("argumentos", {})}
            for t in caso["esperado"].get("tools_esperadas", [])
        ],
    }


def compute(metric: str, backend: str, trace: CaseTrace, caso: dict) -> float:
    """Compute `metric` with `backend` for a single trace.

    STUB for ``ragas`` and ``deepeval``: they need the judge model and the
    packages. The own judge does not go through here: see ``eval/judge/juez.py``.
    """
    if backend not in METRIC_BACKENDS.get(metric, []):
        raise ValueError(f"{backend} no calcula {metric}")
    raise NotImplementedError(
        f"{backend}.{metric} no implementado: es extensión (ADR-0006) y falta elegir el modelo juez. "
        "Usar fila_ragas / caso_deepeval para armar la entrada."
    )
