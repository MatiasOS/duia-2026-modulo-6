"""Generation: the LLM answers from the retrieved sources and cites them.

``answer_with_context`` is the function of the same name in the course notebooks:
retrieve -> build the prompt -> ask the model. The model runs on Groq through
``langchain-groq`` (``ChatGroq``), as in Class 2, with temperature 0.

What this module adds to the notebook pattern:

* the model is checked against ``models.list()`` before the first call (Class 5
  does the same: "the Groq catalog changes often") and a missing model fails with
  the list of available ones. There is no silent fallback to another model.
* a 429 from the free plan is retried after the wait Groq asks for, as long as one
  call sleeps at most ``RETRY_WAIT_BUDGET`` seconds in all. A longer wait (a daily
  limit asks for minutes) is raised at once, so the turn answers with rules and
  templates. The number of retries goes into the usage.
* the citations are the ids the answer mentions *and* that were retrieved: the
  contract (invariant 8) rejects a citation that was not retrieved.
* reasoning a model writes in the text (``<think>…</think>``, or a block that
  ``max_tokens`` cut off before it closed) is removed before anything else reads the
  answer. An answer that was only reasoning is an ``EmptyAnswerError``.
* ``unsupported_claims`` lists the ``$`` amounts and ids an answer states that neither
  the verified facts nor the sources back, so the caller can refuse a text that
  contradicts the data it shows next to it.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional, Sequence

from eval.contract import Context
from src.rag.config import LLMSettings, load_llm_settings, read_api_key
from src.rag.prompt import NO_EVIDENCE_REPLY, PROMPT_VERSION, build_messages

SOURCE_ID = re.compile(r"\b[A-Z]{2,}-\d+\b")
"""Source ids look like SAC-0388, CAM-1102 and GUIA-07."""

THINKING = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL)
"""A reasoning block (Qwen3 writes one): it is not the answer. One cut off by ``max_tokens`` runs to the end."""

AMOUNT = re.compile(r"\$\s?\d+(?:\.\d{3})*")
"""A peso amount as the replies write it ("$198.500"), or as a model may ("$198500", "$ 198.500")."""

RETRY_WAIT_BUDGET = 30.0
"""Seconds one LLM call may sleep on 429s, across all its retries.

A turn sleeps while it holds the assistant's lock and the session store's lock, so
every conversation waits with it. A call whose next wait would take it past this
raises the 429 instead, and the turn answers with rules and templates. A daily limit
asks for minutes or hours ("try again in 13m25.152s"): no retry fits.
"""

SECONDS_PER_UNIT = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 0.001}
"""The units of a Go duration, the way Groq writes the wait in a 429 ("1h2m3.5s", "850ms")."""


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


def _amount_value(amount: str) -> int:
    """The value of an ``AMOUNT``: "$198.500" -> 198500."""
    return int(re.sub(r"\D", "", amount))


def unsupported_claims(text: str, facts: Sequence[str], contexts: Sequence[Context],
                       amounts: Iterable[int] = ()) -> list[str]:
    """The amounts and ids ``text`` states that nothing verified backs: as written, in order, without repeats.

    An amount is backed when its value is one of the amounts in ``facts`` or in ``amounts``
    (the total and the user's budget, say); an id, when ``facts`` name it or it is one of
    the ``contexts``. Values are compared, not spellings: "$198500" matches a fact's "$198.500".

    It does not see an amount written without "$" ("99 mil"), a stock count ("quedan 25
    unidades"), or any other content a crafted message gets the model to write. The judge
    (``grounded_answer``) still covers those.
    """
    verified = " ".join(facts)
    backed_amounts = {_amount_value(a) for a in AMOUNT.findall(verified)} | set(amounts)
    backed_ids = set(SOURCE_ID.findall(verified)) | {c.id for c in contexts}
    claims = [(m.start(), m.group()) for m in AMOUNT.finditer(text) if _amount_value(m.group()) not in backed_amounts]
    claims += [(m.start(), m.group()) for m in SOURCE_ID.finditer(text) if m.group() not in backed_ids]
    return list(dict.fromkeys(claim for _, claim in sorted(claims)))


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
    ``invoke_with_retries``, which waits what Groq asks for within ``RETRY_WAIT_BUDGET``.
    Qwen3 reasons before answering; ``"hidden"``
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


def _header_wait(error: Exception) -> Optional[float]:
    """The ``retry-after`` header of the 429's response, in seconds; ``None`` when there is no number."""
    headers = getattr(getattr(error, "response", None), "headers", None) or {}
    try:
        return float(headers["retry-after"])
    except (KeyError, ValueError):
        return None


def retry_after(error: Exception, default: float) -> float:
    """The wait a 429 asks for, plus a 0.5 s margin; ``default`` if it names none.

    Groq's ``retry-after`` header (seconds) comes first, then the wait in the message,
    written as a Go duration ("try again in 1.55s", "850ms", "13m25.152s", "1h2m3.5s").
    The wait is not capped: whether it is worth sleeping is ``invoke_with_retries``'s call.
    """
    seconds = _header_wait(error)
    if seconds is None:
        found = re.search(r"try again in ((?:[\d.]+(?:h|ms|m|s))+)", str(error))
        if not found:
            return default
        parts = re.findall(r"([\d.]+)(h|ms|m|s)", found.group(1))
        seconds = sum(float(number) * SECONDS_PER_UNIT[unit] for number, unit in parts)
    return seconds + 0.5


def invoke_with_retries(call: Callable[[], Any], retries: int = 3, default_wait: float = 20.0,
                        sleep: Callable[[float], None] = time.sleep,
                        wait_budget: float = RETRY_WAIT_BUDGET) -> tuple[Any, int]:
    """Run ``call``; on a 429 wait what Groq asks (or ``default_wait`` x attempt) and try again.

    The waits of one call add up to ``wait_budget`` seconds at most: a 429 whose wait
    would pass it is raised at once, without sleeping.
    """
    slept = 0.0
    for attempt in range(retries + 1):
        try:
            return call(), attempt
        except Exception as error:
            if not _is_rate_limit(error) or attempt == retries:
                raise
            wait = retry_after(error, default_wait * (attempt + 1))
            if slept + wait > wait_budget:
                raise
            sleep(wait)
            slept += wait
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
        text = THINKING.sub("", response.content or "").strip()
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
