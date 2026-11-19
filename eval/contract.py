"""Contract between the agent (implementation) and the evaluation.

This module is the code realization of docs/CONTRACT.md. It is dependency-free
(stdlib only) so the evaluation harness can run without any LLM or package.

The agent exposes:

    assistant.run_case(caso: dict) -> CaseTrace

The evaluation reads the resulting CaseTrace and never talks to a UI.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any, Optional, Protocol


@dataclass
class Context:
    id: str
    tipo: str  # "ficha" | "guia"
    texto: str
    score: Optional[float] = None


@dataclass
class ToolCall:
    nombre: str
    argumentos: dict
    resultado: dict


@dataclass
class Producto:
    id: str
    talle: Any  # str | int
    stock: int
    precio: int


@dataclass
class Recommendation:
    productos: list[Producto] = field(default_factory=list)
    propias: list[str] = field(default_factory=list)
    total: int = 0
    viable: bool = True
    motivo: Optional[str] = None  # restriction that blocks, if not viable


@dataclass
class Rankings:
    semantica: list[str] = field(default_factory=list)
    contexto: list[str] = field(default_factory=list)
    hibrido: list[str] = field(default_factory=list)


@dataclass
class Etapa:
    """A timed stage of the pipeline within one turn (a span)."""
    nombre: str
    duracion_ms: float
    inicio_ms: float = 0.0  # offset relative to the turn start


@dataclass
class Turn:
    turn_id: int
    user_input: str
    retrieved_contexts: list[Context] = field(default_factory=list)
    tool_calls: list[ToolCall] = field(default_factory=list)
    response: str = ""
    recommendation: Optional[Recommendation] = None
    rankings: Optional[Rankings] = None
    decision: str = ""  # "recomendar" | "preguntar" | "aclarar" | "sin_evidencia"
    etapas: list[Etapa] = field(default_factory=list)
    duracion_total_ms: float = 0.0


@dataclass
class CaseTrace:
    caso_id: str
    turnos: list[Turn] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "CaseTrace":
        turnos = []
        for t in data.get("turnos", []):
            rec = t.get("recommendation")
            rk = t.get("rankings")
            turnos.append(
                Turn(
                    turn_id=t["turn_id"],
                    user_input=t["user_input"],
                    retrieved_contexts=[Context(**c) for c in t.get("retrieved_contexts", [])],
                    tool_calls=[ToolCall(**tc) for tc in t.get("tool_calls", [])],
                    response=t.get("response", ""),
                    recommendation=Recommendation(**rec) if rec else None,
                    rankings=Rankings(**rk) if rk else None,
                    decision=t.get("decision", ""),
                    etapas=[Etapa(**e) for e in t.get("etapas", [])],
                    duracion_total_ms=t.get("duracion_total_ms", 0.0),
                )
            )
        return CaseTrace(caso_id=data["caso_id"], turnos=turnos)


# Canonical stage names (the agent MUST use these exact names so that latency
# aggregation in eval/metrics/latency.py groups stages correctly across cases).
ETAPAS_CANONICAS = [
    "entender_pedido",    # LLM: parse the user's request
    "retrieval",          # RAG: semantic search over fichas + guías
    "perfil",             # collaborative filtering / personalization
    "stock",              # structured DB query (talle/stock/precio)
    "ranking",            # combine scores into the hybrid order
    "generar_respuesta",  # LLM: produce the final answer
]


class Assistant(Protocol):
    """Interface the implementation must satisfy.

    - run_case(caso) -> CaseTrace: replay a whole case (batch, for evaluation).
      The agent MUST read only ``caso["entrada"]`` and extract the context
      itself. It MUST NOT read ``caso["contexto"]`` nor ``caso["esperado"]``:
      those are evaluator-only; reading them leaks ground truth and invalidates
      the evaluation.
    - run_turn(estado, mensaje) -> (estado, Turn): one conversational turn, for
      the UI (Streamlit). ``estado`` is opaque to the caller; the agent owns it.
    """

    def run_case(self, caso: dict) -> CaseTrace: ...

    def run_turn(self, estado: dict, mensaje: str) -> tuple[dict, Turn]: ...
