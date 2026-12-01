"""One OpenAI-compatible client for every judge call, metered per backend.

The custom judge, RAGAS and DeepEval all send their requests through ``JudgeClient``,
so the model, the temperature and the token limit are the same for the three and
``usage()`` says what each backend spent. The provider is whatever the injected
client talks to: OpenAI, or Groq or DeepSeek through their ``base_url``.
"""
from __future__ import annotations

from typing import Any, Callable, Optional

from pydantic import BaseModel

PRICES_PER_MILLION: dict[str, tuple[float, float]] = {"gpt-6-luna": (0.10, 0.50), "gpt-4.1-mini": (0.40, 1.60)}
"""Model id -> (input, output) USD per 1M tokens.

OpenAI prices, verified on 2026-12-01 at https://developers.openai.com/api/docs/models/<model id>.
A model absent here is metered in tokens only.
"""


class JudgeClient:
    """Sends single-message prompts through an OpenAI-compatible client and counts the tokens per backend."""

    def __init__(
        self,
        openai_client: Any,
        model: str,
        temperature: float,
        max_tokens: Optional[int] = None,
        reasoning_effort: Optional[str] = None,
    ) -> None:
        self._client = openai_client
        self.model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        """Sent as ``max_tokens`` only when set: OpenAI's reasoning models reject that parameter."""
        self._reasoning_effort = reasoning_effort
        """Sent as ``reasoning_effort`` only when set: only reasoning models take it."""
        self._usage: dict[str, dict] = {}

    def complete(self, prompt: str, backend: str, schema: Optional[type[BaseModel]] = None) -> str:
        """Answer ``prompt`` as one user message, charging the tokens to ``backend``.

        With ``schema`` the provider is asked for JSON of that schema (not strict: the
        frameworks' schemas have optional fields). The reply text is returned as is.
        """
        request: dict[str, Any] = {
            "model": self.model,
            "temperature": self._temperature,
            "messages": [{"role": "user", "content": prompt}],
        }
        if self._max_tokens is not None:
            request["max_tokens"] = self._max_tokens
        if self._reasoning_effort is not None:
            request["reasoning_effort"] = self._reasoning_effort
        if schema is not None:
            request["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "schema": schema.model_json_schema()},
            }
        completion = self._client.chat.completions.create(**request)
        counted = self._usage.setdefault(backend, {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0})
        counted["calls"] += 1
        usage = getattr(completion, "usage", None)
        if usage is not None:
            counted["prompt_tokens"] += usage.prompt_tokens or 0
            counted["completion_tokens"] += usage.completion_tokens or 0
        return completion.choices[0].message.content or ""

    def llm(self, backend: str) -> Callable[[str], str]:
        """The ``llm(prompt) -> str`` that ``judge.judge`` and ``judge.calibrate`` take, charged to ``backend``."""
        return lambda prompt: self.complete(prompt, backend)

    def usage(self) -> dict[str, dict]:
        """Per backend that made calls: ``calls``, ``prompt_tokens``, ``completion_tokens`` and ``cost_usd`` (``None`` without a price)."""
        price = PRICES_PER_MILLION.get(self.model)
        report = {}
        for backend, counted in self._usage.items():
            cost = None
            if price is not None:
                cost = (counted["prompt_tokens"] * price[0] + counted["completion_tokens"] * price[1]) / 1e6
            report[backend] = {**counted, "cost_usd": cost}
        return report
