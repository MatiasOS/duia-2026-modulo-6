"""Contract between the agent (implementation) and the evaluation.

Code realization of docs/CONTRACT.md. Stdlib only, so the evaluation harness
runs without any LLM or third-party package.

The agent implements ``Assistant`` (``new_state`` + ``run_turn``). The harness
(``eval/harness.py``) owns the replay of a case: it feeds the user messages one
by one and never hands the case dict to the agent, so ground truth cannot leak.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable

DECISIONS = ("recommend", "ask_change", "clarify", "no_evidence")
"""What the assistant did in a turn. See docs/CONTRACT.md for the definitions."""

CONSTRAINTS = ("size", "budget", "color", "occasion", "season")
"""Hard conditions on a product. ``Recommendation.blocked_by`` and
``Candidate.violations`` use these names.
"""

SLOTS = ("event", "season", "sizes", "budget", "color", "own_garments")
"""Slots of the request context: the fields of ``RequestContext``.
``Turn.missing`` uses these names.
"""

GARMENTS = ("jacket", "shirt", "trousers", "shoes")
"""Garment types. ``Recommendation.own_garments``, ``RequestContext.own_garments`` and
the keys of ``RequestContext.sizes`` use these names.
"""

EVENTS = ("night_wedding", "other")
SEASONS = ("summer", "winter")
SOURCE_KINDS = ("sheet", "guide")

CANONICAL_STAGES = [
    "understand_request",
    "retrieval",
    "profile",
    "stock",
    "ranking",
    "generate_response",
]
"""Canonical stage names.

The agent MUST use these exact names, in this order, so latency aggregation
groups stages comparably across cases:

- ``understand_request``: LLM, parses the user's request.
- ``retrieval``: RAG, semantic search over product sheets and guides.
- ``profile``: personalization (history) or popularity (new user).
- ``stock``: structured DB query (size/stock/price).
- ``ranking``: combines the scores into the hybrid order.
- ``generate_response``: LLM, produces the final answer.
"""

STOCK_TOOL = "check_stock"
"""The one tool the contract names.

Its arguments are ``{"sku": str, "size": str | int}`` and its result is
``{"stock": int, "price": int}``.
"""


@dataclass
class Context:
    """A retrieved source."""
    id: str
    kind: str
    """One of ``SOURCE_KINDS``."""
    text: str
    score: Optional[float] = None
    """Similarity to ``Turn.retrieval_query``, if the retriever exposes it."""


@dataclass
class ToolCall:
    name: str
    arguments: dict
    result: dict


@dataclass
class Product:
    id: str
    size: Any
    """A ``str`` or an ``int``."""
    stock: int
    price: int


@dataclass
class Recommendation:
    products: list[Product] = field(default_factory=list)
    own_garments: list[str] = field(default_factory=list)
    """Garment types (``GARMENTS``)."""
    total: int = 0
    viable: bool = True
    blocked_by: Optional[str] = None
    """The blocking constraint (``CONSTRAINTS``) if not viable."""

    @staticmethod
    def from_dict(data: dict) -> "Recommendation":
        return Recommendation(
            products=[Product(**p) for p in data.get("products", [])],
            own_garments=list(data.get("own_garments", [])),
            total=data.get("total", 0),
            viable=data.get("viable", True),
            blocked_by=data.get("blocked_by"),
        )


@dataclass
class Rankings:
    """Three orderings of the same candidate ids (the garment being searched)."""
    semantic: list[str] = field(default_factory=list)
    context: list[str] = field(default_factory=list)
    hybrid: list[str] = field(default_factory=list)


@dataclass
class Candidate:
    """Why a candidate ended where it did (optional, for explanations)."""
    id: str
    viable: bool
    violations: list[str] = field(default_factory=list)
    """The ``CONSTRAINTS`` it violates."""
    semantic_score: Optional[float] = None
    context_score: Optional[float] = None
    profile_score: Optional[float] = None
    hybrid_score: Optional[float] = None


@dataclass
class RequestContext:
    """What the assistant understood so far (accumulated across turns)."""
    event: Optional[str] = None
    """One of ``EVENTS``."""
    season: Optional[str] = None
    """One of ``SEASONS``."""
    sizes: dict = field(default_factory=dict)
    """Garment type -> size."""
    budget: Optional[int] = None
    color: Optional[str] = None
    """Requested color of the searched garment."""
    own_garments: list[str] = field(default_factory=list)
    """Garment types (``GARMENTS``)."""


@dataclass
class Stage:
    """A timed stage of the pipeline within one turn (a span)."""
    name: str
    duration_ms: float
    start_ms: float = 0.0
    """Offset relative to the turn start."""


@dataclass
class Turn:
    turn_id: int
    user_input: str
    retrieved_contexts: list[Context] = field(default_factory=list)
    """Sheets and guides the RAG retrieved, highest ``score`` first."""
    tool_calls: list[ToolCall] = field(default_factory=list)
    response: str = ""
    recommendation: Optional[Recommendation] = None
    rankings: Optional[Rankings] = None
    decision: str = ""
    """One of ``DECISIONS``."""
    stages: list[Stage] = field(default_factory=list)
    total_duration_ms: float = 0.0
    context: Optional[RequestContext] = None
    missing: list[str] = field(default_factory=list)
    """``SLOTS`` asked for (decision ``"clarify"``)."""
    citations: list[str] = field(default_factory=list)
    """Ids of the sources the response cites."""
    retrieval_query: str = ""
    """Optional extension: the standalone query sent to the retriever."""
    candidates: list[Candidate] = field(default_factory=list)
    """Optional extension."""
    usage: dict = field(default_factory=dict)
    """Optional extension, e.g. ``{"input_tokens", "output_tokens", "cost_usd"}``."""
    measured_duration_ms: Optional[float] = None
    """Written by the harness, never by the agent."""

    @staticmethod
    def from_dict(data: dict) -> "Turn":
        recommendation = data.get("recommendation")
        rankings = data.get("rankings")
        context = data.get("context")
        return Turn(
            turn_id=data["turn_id"],
            user_input=data["user_input"],
            retrieved_contexts=[Context(**c) for c in data.get("retrieved_contexts", [])],
            tool_calls=[ToolCall(**tc) for tc in data.get("tool_calls", [])],
            response=data.get("response", ""),
            recommendation=Recommendation.from_dict(recommendation) if recommendation is not None else None,
            rankings=Rankings(**rankings) if rankings is not None else None,
            decision=data.get("decision", ""),
            stages=[Stage(**s) for s in data.get("stages", [])],
            total_duration_ms=data.get("total_duration_ms", 0.0),
            context=RequestContext(**context) if context is not None else None,
            missing=list(data.get("missing", [])),
            citations=list(data.get("citations", [])),
            retrieval_query=data.get("retrieval_query", ""),
            candidates=[Candidate(**c) for c in data.get("candidates", [])],
            usage=dict(data.get("usage", {})),
            measured_duration_ms=data.get("measured_duration_ms"),
        )


@dataclass
class CaseTrace:
    case_id: str
    turns: list[Turn] = field(default_factory=list)
    meta: dict = field(default_factory=dict)
    """Run metadata, copied from the assistant's ``describe()``: model, temperature, prompt version and hash…

    The benchmark reads one key: ``admin_overrides``, the admin sections whose value differs
    from the code's. A non-empty list refuses the run unless ``--allow-admin-overrides``.
    """

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "CaseTrace":
        return CaseTrace(
            case_id=data["case_id"],
            turns=[Turn.from_dict(t) for t in data.get("turns", [])],
            meta=dict(data.get("meta", {})),
        )


@runtime_checkable
class Assistant(Protocol):
    """Interface the implementation must satisfy.

    - ``new_state(user_id)``: the state of a fresh conversation. ``user_id`` is
      None for a user without history. The state is opaque to the caller; the
      agent owns it.
    - ``run_turn(state, message) -> (state, Turn)``: one conversational turn.

    The UI and the evaluation both drive the agent through these two methods,
    so what gets evaluated is what the course staff sees. The agent never
    receives a case: only the user id and the messages.
    """

    def new_state(self, user_id: Optional[str] = None) -> dict: ...

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]: ...
