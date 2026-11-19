"""Contract between the agent (implementation) and the evaluation.

Code realization of docs/CONTRACT.md. Stdlib only, so the evaluation harness
runs without any LLM or third-party package.

The agent implements ``Assistant`` (``nuevo_estado`` + ``run_turn``). The
harness (``eval/harness.py``) owns the replay of a case: it feeds the user
messages one by one and never hands the case dict to the agent, so ground
truth cannot leak.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Optional, Protocol, runtime_checkable

# --- closed vocabularies ---------------------------------------------------

# What the assistant did in a turn. See docs/CONTRACT.md for the definitions.
DECISIONES = ("recomendar", "preguntar", "aclarar", "sin_evidencia")

# Hard conditions on a product. ``Recommendation.motivo`` and
# ``Candidato.motivos`` use these names.
RESTRICCIONES = ("talle", "presupuesto", "color", "ocasion", "temporada")

# Slots of the conversation context. ``Turn.faltantes`` uses these names.
SLOTS = ("evento", "estacion", "talle", "presupuesto", "color", "prendas_propias")

# Garment types. ``Recommendation.propias`` and
# ``ContextoPedido.prendas_propias`` use these names.
PRENDAS = ("saco", "camisa", "pantalon", "zapatos")

TIPOS_FUENTE = ("ficha", "guia")

# Canonical stage names (the agent MUST use these exact names, in this order,
# so latency aggregation groups stages comparably across cases).
ETAPAS_CANONICAS = [
    "entender_pedido",    # LLM: parse the user's request
    "retrieval",          # RAG: semantic search over fichas + guías
    "perfil",             # personalization (history) or popularity (new user)
    "stock",              # structured DB query (talle/stock/precio)
    "ranking",            # combine scores into the hybrid order
    "generar_respuesta",  # LLM: produce the final answer
]

# The one tool the contract names. Signature:
#   argumentos = {"sku": str, "talle": str | int}
#   resultado  = {"stock": int, "precio": int}
TOOL_STOCK = "consultar_stock"


# --- trace -----------------------------------------------------------------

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
    propias: list[str] = field(default_factory=list)  # garment types (PRENDAS)
    total: int = 0
    viable: bool = True
    motivo: Optional[str] = None  # blocking restriction (RESTRICCIONES) if not viable

    @staticmethod
    def from_dict(data: dict) -> "Recommendation":
        return Recommendation(
            productos=[Producto(**p) for p in data.get("productos", [])],
            propias=list(data.get("propias", [])),
            total=data.get("total", 0),
            viable=data.get("viable", True),
            motivo=data.get("motivo"),
        )


@dataclass
class Rankings:
    """Three orderings of the same candidate ids (the garment being searched)."""
    semantica: list[str] = field(default_factory=list)
    contexto: list[str] = field(default_factory=list)
    hibrido: list[str] = field(default_factory=list)


@dataclass
class Candidato:
    """Why a candidate ended where it did (optional, for explanations)."""
    id: str
    viable: bool
    motivos: list[str] = field(default_factory=list)  # RESTRICCIONES it violates
    score_semantico: Optional[float] = None
    score_contexto: Optional[float] = None
    score_perfil: Optional[float] = None
    score_hibrido: Optional[float] = None


@dataclass
class ContextoPedido:
    """What the assistant understood so far (accumulated across turns)."""
    evento: Optional[str] = None       # "casamiento_noche" | "otro"
    estacion: Optional[str] = None     # "verano" | "invierno"
    talle: dict = field(default_factory=dict)  # garment type -> size
    presupuesto: Optional[int] = None
    color: Optional[str] = None        # requested color of the searched garment
    prendas_propias: list[str] = field(default_factory=list)  # PRENDAS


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
    decision: str = ""  # one of DECISIONES
    etapas: list[Etapa] = field(default_factory=list)
    duracion_total_ms: float = 0.0
    contexto: Optional[ContextoPedido] = None
    faltantes: list[str] = field(default_factory=list)  # SLOTS asked for (decision "aclarar")
    citas: list[str] = field(default_factory=list)      # ids of the sources the response cites
    # --- optional extensions ---
    consulta_retrieval: str = ""  # the standalone query sent to the retriever
    candidatos: list[Candidato] = field(default_factory=list)
    uso: dict = field(default_factory=dict)  # e.g. {"tokens_entrada", "tokens_salida", "costo_usd"}
    # --- written by the harness, never by the agent ---
    duracion_medida_ms: Optional[float] = None

    @staticmethod
    def from_dict(data: dict) -> "Turn":
        rec = data.get("recommendation")
        rankings = data.get("rankings")
        contexto = data.get("contexto")
        return Turn(
            turn_id=data["turn_id"],
            user_input=data["user_input"],
            retrieved_contexts=[Context(**c) for c in data.get("retrieved_contexts", [])],
            tool_calls=[ToolCall(**tc) for tc in data.get("tool_calls", [])],
            response=data.get("response", ""),
            recommendation=Recommendation.from_dict(rec) if rec is not None else None,
            rankings=Rankings(**rankings) if rankings is not None else None,
            decision=data.get("decision", ""),
            etapas=[Etapa(**e) for e in data.get("etapas", [])],
            duracion_total_ms=data.get("duracion_total_ms", 0.0),
            contexto=ContextoPedido(**contexto) if contexto is not None else None,
            faltantes=list(data.get("faltantes", [])),
            citas=list(data.get("citas", [])),
            consulta_retrieval=data.get("consulta_retrieval", ""),
            candidatos=[Candidato(**c) for c in data.get("candidatos", [])],
            uso=dict(data.get("uso", {})),
            duracion_medida_ms=data.get("duracion_medida_ms"),
        )


@dataclass
class CaseTrace:
    caso_id: str
    turnos: list[Turn] = field(default_factory=list)
    meta: dict = field(default_factory=dict)  # run metadata: model, temperature, prompt version…

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "CaseTrace":
        return CaseTrace(
            caso_id=data["caso_id"],
            turnos=[Turn.from_dict(t) for t in data.get("turnos", [])],
            meta=dict(data.get("meta", {})),
        )


# --- interface -------------------------------------------------------------

@runtime_checkable
class Assistant(Protocol):
    """Interface the implementation must satisfy.

    - ``nuevo_estado(usuario_id)``: the state of a fresh conversation.
      ``usuario_id`` is None for a user without history. The state is opaque
      to the caller; the agent owns it.
    - ``run_turn(estado, mensaje) -> (estado, Turn)``: one conversational turn.

    The UI and the evaluation both drive the agent through these two methods,
    so what gets evaluated is what the cátedra sees. The agent never receives
    a case: only the user id and the messages.
    """

    def nuevo_estado(self, usuario_id: Optional[str] = None) -> dict: ...

    def run_turn(self, estado: dict, mensaje: str) -> tuple[dict, Turn]: ...
