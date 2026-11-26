"""Settings of the generation step (Groq), read from the environment.

The API key is the only secret in the project: it lives in ``.env`` (ignored by
git) or in the process environment, never in the repository. The model is a
setting, not a constant, so it can be changed without touching the code
(see ``docs/adr/0008-modelo-del-agente-qwen-en-groq.md``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Callable, Optional

from src.infra.config import ROOT

DEFAULT_GROQ_MODEL = "qwen/qwen3.8-27b"
"""The agent model.

A preview model of the Qwen family, chosen so the judge of the evaluation (openai/gpt-oss-20b)
is from a different family.
"""
DEFAULT_TEMPERATURE = 0.0
"""As in the course notebooks: the most deterministic answer."""
DEFAULT_MAX_TOKENS = 1024
"""As in rag_langchain_redis: an explicit cap on the output."""


@dataclass(frozen=True)
class LLMSettings:
    model: str
    temperature: float
    max_tokens: int


def _load_dotenv() -> None:
    """Load ``.env`` when python-dotenv is installed; plain environment variables still work."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def _number(name: str, kind: Callable, default):
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return kind(raw)
    except ValueError:
        raise ValueError(f"{name} must be a {kind.__name__}, got {raw!r}") from None


def load_llm_settings() -> LLMSettings:
    """Settings of the agent model (all optional).

    ``AGENT_MODEL`` names the agent model; ``GROQ_MODEL`` is still read when it is
    not set (it was the first name of the variable). The judge of the evaluation
    has its own variable, ``JUDGE_MODEL`` (``eval/judge/groq_judge.py``), so the
    two models are configured apart and can be checked to differ.
    """
    _load_dotenv()
    return LLMSettings(
        model=os.environ.get("AGENT_MODEL") or os.environ.get("GROQ_MODEL") or DEFAULT_GROQ_MODEL,
        temperature=_number("GROQ_TEMPERATURE", float, DEFAULT_TEMPERATURE),
        max_tokens=_number("GROQ_MAX_TOKENS", int, DEFAULT_MAX_TOKENS),
    )


def read_api_key() -> Optional[str]:
    """``GROQ_API_KEY`` from ``.env`` or the environment, or None when it is not set."""
    _load_dotenv()
    return os.environ.get("GROQ_API_KEY") or None
