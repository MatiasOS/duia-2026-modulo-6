"""Generation: the LLM answers from the retrieved sources and cites them.

``answer_with_context`` is the function of the same name in the course notebooks:
retrieve -> build the prompt -> ask the model. The model runs on Groq through
``langchain-groq`` (``ChatGroq``), as in Class 2, with temperature 0.

What this module adds to the notebook pattern:

* the model is checked against ``models.list()`` before the first call (Class 5
  does the same: "the Groq catalog changes often") and a missing model fails with
  the list of available ones. There is no silent fallback to another model.
* a 429 from the free plan is retried after a wait (the ``gepa`` notebook says to
  wait a minute); the number of retries goes into the usage.
* the citations are the ids the answer mentions *and* that were retrieved: the
  contract (invariant 8) rejects a citation that was not retrieved.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Sequence

from eval.contract import Context
from src.rag.config import LLMSettings, load_llm_settings, read_api_key
from src.rag.prompt import NO_EVIDENCE_REPLY, PROMPT_VERSION, build_messages

SOURCE_ID = re.compile(r"\b[A-Z]{2,}-\d+\b")
"""Source ids look like SAC-0388, CAM-1102 and GUIA-07."""


class LLMConfigurationError(RuntimeError):
    """The API key is missing or the configured model is not available."""


class EmptyAnswerError(RuntimeError):
    """The model returned no text (a reasoning model can spend the whole output cap thinking)."""


@dataclass
class Answer:
    text: str
    citations: list[str]
    model: str
    temperature: float
    prompt_version: str = PROMPT_VERSION
    usage: dict = field(default_factory=dict)
    """Same keys as ``Turn.usage`` (input_tokens, output_tokens) plus the retries made."""

    def meta(self) -> dict:
        """What to record in ``CaseTrace.meta``: the model, the temperature and the prompt version."""
        return {"model": self.model, "temperature": self.temperature, "prompt_version": self.prompt_version}


def extract_citations(text: str, contexts: Sequence[Context]) -> list[str]:
    """Ids mentioned in ``text`` that were retrieved, in order of appearance, without repeats."""
    retrieved = {c.id for c in contexts}
    cited: list[str] = []
    for source_id in SOURCE_ID.findall(text):
        if source_id in retrieved and source_id not in cited:
            cited.append(source_id)
    return cited


def check_model_available(client: Any, model: str) -> None:
    """Fail with the available models when ``model`` is not one of them (the Class 5 check).

    A Groq API error while listing them (no connection, a rejected key) is an
    ``LLMConfigurationError`` too, naming the SDK's error: callers see one error type,
    whatever the SDK raised. Any other error is not Groq's answer and propagates as it is.
    """
    import groq

    try:
        models = client.models.list()
    except groq.APIError as error:
        raise LLMConfigurationError(
            f"could not list Groq's models to check {model!r}: {type(error).__name__}: {error}") from error
    available = sorted(m.id for m in models.data)
    if model not in available:
        raise LLMConfigurationError(f"model {model!r} is not available on Groq; available models: {available}")


def build_llm(settings: LLMSettings) -> Any:
    """A ``ChatGroq`` for ``settings``. Needs ``GROQ_API_KEY`` and a model Groq still serves.

    The client does not retry (``max_retries=0``): the retries on a 429 are made by
    ``Generator``, which waits long enough. Qwen3 reasons before answering; ``"hidden"``
    keeps the reasoning out of the answer text (and out of the structured output), as the
    Codex version of the agent did.

    Each call of the chat model gives up after ``settings.timeout`` seconds (to connect,
    to send or to receive), so a call that never returns raises instead of holding the
    turn, and the turn falls back to rules and templates. The model check keeps the SDK's
    own limits: a 5 s connect limit, which a single ``settings.timeout`` would lengthen.
    """
    api_key = read_api_key()
    if not api_key:
        raise LLMConfigurationError("GROQ_API_KEY is not set: put it in .env (see .env.example) or in the environment")
    from groq import Groq
    from langchain_groq import ChatGroq

    check_model_available(Groq(api_key=api_key), settings.model)
    options = {}
    if settings.model.startswith("qwen/"):
        options["reasoning_format"] = "hidden"
    return ChatGroq(
        model=settings.model,
        temperature=settings.temperature,
        max_tokens=settings.max_tokens,
        api_key=api_key,
        max_retries=0,
        timeout=settings.timeout,
        **options,
    )


def _is_rate_limit(error: Exception) -> bool:
    return getattr(error, "status_code", None) == 429 or type(error).__name__ == "RateLimitError"


def retry_after(error: Exception, default: float) -> float:
    """The wait Groq asks for in a 429 ("Please try again in 1.55s"), capped; ``default`` if it says none."""
    found = re.search(r"try again in ([\d.]+)(ms|s)", str(error))
    if not found:
        return default
    seconds = float(found.group(1)) / (1000 if found.group(2) == "ms" else 1)
    return min(seconds + 0.5, 30.0)


def invoke_with_retries(call: Callable[[], Any], retries: int = 3, default_wait: float = 20.0,
                        sleep: Callable[[float], None] = time.sleep) -> tuple[Any, int]:
    """Run ``call``; on a 429 wait what Groq asks (or ``default_wait`` x attempt) and try again."""
    for attempt in range(retries + 1):
        try:
            return call(), attempt
        except Exception as error:
            if not _is_rate_limit(error) or attempt == retries:
                raise
            sleep(retry_after(error, default_wait * (attempt + 1)))
    raise AssertionError("unreachable")


class Generator:
    def __init__(
        self,
        llm: Optional[Any] = None,
        settings: Optional[LLMSettings] = None,
        retries: int = 3,
        wait_seconds: float = 20.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """``llm`` is anything with ``invoke(messages)``; by default a ``ChatGroq`` is built on first use."""
        self.settings = settings or load_llm_settings()
        self._llm = llm
        self.retries = retries
        self.wait_seconds = wait_seconds
        self._sleep = sleep

    @property
    def llm(self) -> Any:
        if self._llm is None:
            self._llm = build_llm(self.settings)
        return self._llm

    def check(self) -> None:
        """Build the model now, so a missing key or model fails at startup and not in the first turn."""
        _ = self.llm

    def invoke(self, messages: list, **options) -> tuple[Any, int]:
        """Call the model with the 429 retries; ``options`` go to the provider (e.g. ``response_format``)."""
        return invoke_with_retries(lambda: self.llm.invoke(messages, **options), self.retries,
                                   self.wait_seconds, self._sleep)

    def answer_with_context(self, question: str, contexts: Sequence[Context], facts: Sequence[str] = ()) -> Answer:
        """Answer ``question`` using only ``contexts`` and the verified ``facts``.

        ``contexts`` are the sources the agent chose to ground the answer on (for
        example the guides plus the sheets of the recommended products), not
        necessarily everything the retriever brought. ``facts`` are lines of
        verified data such as ``prompt.describe_product(...)``.

        Without sources there is nothing to ground on: the fixed no-evidence reply
        is returned and the model is not called (the Redis notebook does the same).
        """
        if not contexts:
            usage = {"input_tokens": 0, "output_tokens": 0, "retries": 0}
            return Answer(NO_EVIDENCE_REPLY, [], self.settings.model, self.settings.temperature, usage=usage)

        response, retries = self.invoke(build_messages(question, contexts, facts))
        text = (response.content or "").strip()
        if not text:
            raise EmptyAnswerError(
                f"{self.settings.model} returned no text; raise GROQ_MAX_TOKENS (now {self.settings.max_tokens})"
            )
        tokens = getattr(response, "usage_metadata", None) or {}
        usage = {
            "input_tokens": tokens.get("input_tokens", 0),
            "output_tokens": tokens.get("output_tokens", 0),
            "retries": retries,
        }
        return Answer(
            text=text,
            citations=extract_citations(text, contexts),
            model=self.settings.model,
            temperature=self.settings.temperature,
            usage=usage,
        )
