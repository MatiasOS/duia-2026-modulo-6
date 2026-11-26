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

# --- closed vocabularies ---------------------------------------------------

# What the assistant did in a turn. See docs/CONTRACT.md for the definitions.
DECISIONS = ("recommend", "ask_change", "clarify", "no_evidence")

# Hard conditions on a product. ``Recommendation.blocked_by`` and
# ``Candidate.violations`` use these names.
CONSTRAINTS = ("size", "budget", "color", "occasion", "season")

# Slots of the request context: the fields of ``RequestContext``.
# ``Turn.missing`` uses these names.
SLOTS = ("event", "season", "sizes", "budget", "color", "own_garments")

# Garment types. ``Recommendation.own_garments``,
# ``RequestContext.own_garments`` and the keys of ``RequestContext.sizes``.
GARMENTS = ("jacket", "shirt", "trousers", "shoes")

EVENTS = ("night_wedding", "other")
SEASONS = ("summer", "winter")
SOURCE_KINDS = ("sheet", "guide")

# Canonical stage names (the agent MUST use these exact names, in this order,
# so latency aggregation groups stages comparably across cases).
CANONICAL_STAGES = [
    "understand_request",  # LLM: parse the user's request
    "retrieval",           # RAG: semantic search over product sheets + guides
    "profile",             # personalization (history) or popularity (new user)
    "stock",               # structured DB query (size/stock/price)
    "ranking",             # combine scores into the hybrid order
    "generate_response",   # LLM: produce the final answer
]

STOCK_TOOL = "check_stock"
"""The one tool the contract names.

Its arguments are ``{"sku": str, "size": str | int}`` and its result is
``{"stock": int, "price": int}``.
"""


# --- trace -----------------------------------------------------------------

@dataclass
class Context:
    """A retrieved source."""
    id: str
    kind: str  # one of SOURCE_KINDS
    text: str
    score: Optional[float] = None


@dataclass
class ToolCall:
    name: str
    arguments: dict
    result: dict


@dataclass
class Product:
    id: str
    size: Any  # str | int
    stock: int
    price: int


@dataclass
class Recommendation:
    products: list[Product] = field(default_factory=list)
    own_garments: list[str] = field(default_factory=list)  # garment types (GARMENTS)
    total: int = 0
    viable: bool = True
    blocked_by: Optional[str] = None  # the blocking constraint (CONSTRAINTS) if not viable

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
    violations: list[str] = field(default_factory=list)  # CONSTRAINTS it violates
    semantic_score: Optional[float] = None
    context_score: Optional[float] = None
    profile_score: Optional[float] = None
    hybrid_score: Optional[float] = None


@dataclass
class RequestContext:
    """What the assistant understood so far (accumulated across turns)."""
    event: Optional[str] = None      # one of EVENTS
    season: Optional[str] = None     # one of SEASONS
    sizes: dict = field(default_factory=dict)  # garment type -> size
    budget: Optional[int] = None
    color: Optional[str] = None      # requested color of the searched garment
    own_garments: list[str] = field(default_factory=list)  # GARMENTS


@dataclass
class Stage:
    """A timed stage of the pipeline within one turn (a span)."""
    name: str
    duration_ms: float
    start_ms: float = 0.0  # offset relative to the turn start


@dataclass
class Turn:
    turn_id: int
    user_input: str
    retrieved_contexts: list[Context] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    response: str = ""
    recommendation: Optional[Recommendation] = None
    rankings: Optional[Rankings] = None
    decision: str = ""  # one of DECISIONS
    stages: list[Stage] = field(default_factory=list)
    total_duration_ms: float = 0.0
    context: Optional[RequestContext] = None
    missing: list[str] = field(default_factory=list)    # SLOTS asked for (decision "clarify")
    citations: list[str] = field(default_factory=list)  # ids of the sources the response cites
    # --- optional extensions ---
    retrieval_query: str = ""  # the standalone query sent to the retriever
    candidates: list[Candidate] = field(default_factory=list)
    usage: dict = field(default_factory=dict)  # e.g. {"input_tokens", "output_tokens", "cost_usd"}
    # --- written by the harness, never by the agent ---
    measured_duration_ms: Optional[float] = None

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
    meta: dict = field(default_factory=dict)  # run metadata: model, temperature, prompt version…

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "CaseTrace":
        return CaseTrace(
            case_id=data["case_id"],
            turns=[Turn.from_dict(t) for t in data.get("turns", [])],
            meta=dict(data.get("meta", {})),
        )


# --- interface -------------------------------------------------------------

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
