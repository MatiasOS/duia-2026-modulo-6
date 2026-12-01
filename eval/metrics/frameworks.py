"""Framework scorers: RAGAS (and DeepEval) metrics computed through the shared judge client.

RAGAS grades the final turn on faithfulness, answer relevancy, context precision
and context recall. Its LLM calls go through ``JudgeClient`` (one provider, one
model, one cost ledger) and its embeddings run locally, so nothing is uploaded.

The telemetry opt-out is set before any framework import because RAGAS reads
``RAGAS_DO_NOT_TRACK`` once and caches it. This module is imported only by the
judge run; the offline benchmark never loads it.
"""
from __future__ import annotations

import os

os.environ["RAGAS_DO_NOT_TRACK"] = "true"

from typing import Callable, Optional, TypeVar  # noqa: E402

from pydantic import BaseModel  # noqa: E402
from ragas.embeddings import HuggingFaceEmbeddings  # noqa: E402
from ragas.embeddings.base import BaseRagasEmbedding  # noqa: E402
from ragas.llms.base import InstructorBaseRagasLLM  # noqa: E402
from ragas.metrics.collections import (  # noqa: E402
    AnswerRelevancy,
    ContextPrecision,
    ContextRecall,
    Faithfulness,
)

from eval.judge.client import JudgeClient  # noqa: E402
from eval.metrics.backends import Scorer  # noqa: E402
from src.infra.config import DEFAULT_EMBEDDING_MODEL  # noqa: E402

ModelT = TypeVar("ModelT", bound=BaseModel)

RAGAS_METRICS: dict[str, tuple[type, tuple[str, ...]]] = {
    "faithfulness": (Faithfulness, ("user_input", "response", "retrieved_contexts")),
    "answer_relevancy": (AnswerRelevancy, ("user_input", "response")),
    "context_precision": (ContextPrecision, ("user_input", "reference", "retrieved_contexts")),
    "context_recall": (ContextRecall, ("user_input", "retrieved_contexts", "reference")),
}
"""Metric -> (RAGAS class, the keywords its ``score`` takes; it rejects any other)."""


class RagasJudgeLLM(InstructorBaseRagasLLM):
    """RAGAS's LLM interface over the shared ``JudgeClient``."""

    def __init__(self, client: JudgeClient) -> None:
        self._client = client

    def generate(self, prompt: str, response_model: type[ModelT]) -> ModelT:
        return response_model.model_validate_json(self._client.complete(prompt, "ragas", response_model))

    async def agenerate(self, prompt: str, response_model: type[ModelT]) -> ModelT:
        """Runs the sync call: ``score`` makes a loop per metric and awaits one call at a time."""
        return self.generate(prompt, response_model)


def local_embeddings() -> BaseRagasEmbedding:
    """The agent's embedding model, loaded locally; loading it is the slow, fallible part."""
    return HuggingFaceEmbeddings(model=os.environ.get("EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL)


def ragas_scorer(
    client: JudgeClient, embeddings: Optional[Callable[[], BaseRagasEmbedding]] = None
) -> Scorer:
    """A scorer over RAGAS. Metric objects are built on first use and kept.

    Only ``answer_relevancy`` calls ``embeddings`` (``local_embeddings`` when None, looked up
    then), so a model that cannot load costs that metric alone. A NaN is returned as is and
    errors propagate.
    """
    llm = RagasJudgeLLM(client)
    metrics: dict[str, object] = {}

    def score(metric: str, row: dict) -> float:
        cls, keywords = RAGAS_METRICS[metric]
        if metric not in metrics:
            if metric == "answer_relevancy":
                metrics[metric] = cls(llm=llm, embeddings=(embeddings or local_embeddings)())
            else:
                metrics[metric] = cls(llm=llm)
        return metrics[metric].score(**{k: row[k] for k in keywords}).value

    return score


def scorer(backend: str, client: JudgeClient) -> Scorer:
    """The scorer of a framework backend."""
    if backend == "ragas":
        return ragas_scorer(client)
    raise ValueError(f"unknown framework backend: {backend}")
