"""Backend registry: which frameworks compute which metric.

Per ADR-0001, every semantic metric is computed with RAGAS, DeepEval AND a
custom LLM judge, then compared. This module declares the matrix and leaves
each backend as a stub (they need the postponed judge model + the packages).

The deterministic metrics live in `deterministic.py` and are NOT here.
"""
from __future__ import annotations

# metric name -> list of backends that can compute it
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


def compute(metric: str, backend: str, trace, caso: dict) -> float:
    """Compute `metric` with `backend` for a single trace.

    STUB: raises NotImplementedError until the judge model is configured and
    the packages are installed. See README "Estado del scaffolding".
    """
    raise NotImplementedError(
        f"{backend}.{metric} no implementado todavía: falta el modelo juez "
        "(postergado) e instalar el paquete. Ver README."
    )
