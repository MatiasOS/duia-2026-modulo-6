"""Mock assistant implementing the contract, so the harness runs before the
real implementation exists.

It returns a canned CaseTrace for the three cases already prototyped, and an
empty "pendiente" trace for the two new cases (dato_faltante,
evidencia_insuficiente). Replace this with the real assistant in
`run_benchmark.py` (swap the import).
"""
from __future__ import annotations

import json
from pathlib import Path

from contract import CaseTrace, Context, Etapa, Producto, Recommendation, Rankings, ToolCall, Turn

ROOT = Path(__file__).resolve().parent.parent


def _load(name: str) -> dict:
    with open(ROOT / "data" / name, encoding="utf-8") as f:
        return json.load(f)


def _producto(catalogo: dict, pid: str) -> dict:
    for grupo in ("sacos", "camisas"):
        for p in catalogo[grupo]:
            if p["id"] == pid:
                return p
    raise KeyError(pid)


def _trace_caso_tipico(catalogo: dict) -> CaseTrace:
    saco = _producto(catalogo, "SAC-0388")
    camisa = _producto(catalogo, "CAM-1102")
    turno = Turn(
        turn_id=3,
        user_input="Estos son los zapatos (Oxford negros, formales).",
        retrieved_contexts=[
            Context(id="SAC-0417", tipo="ficha", texto=_producto(catalogo, "SAC-0417")["descripcion"], score=0.91),
            Context(id="SAC-0388", tipo="ficha", texto=saco["descripcion"], score=0.84),
            Context(id="GUIA-07", tipo="guia", texto="Casamiento de noche: saco oscuro con camisa clara...", score=None),
            Context(id="GUIA-12", tipo="guia", texto="Con pantalón negro funcionan azul marino, gris carbón y verdes profundos...", score=None),
            Context(id="GUIA-03", tipo="guia", texto="En verano: lino, mezcla lino y tropical...", score=None),
        ],
        tool_calls=[
            ToolCall(
                nombre="consultar_stock",
                argumentos={"sku": "SAC-0417", "talle": 50},
                resultado={"stock": 0, "precio": _producto(catalogo, "SAC-0417")["precio"]},
            ),
            ToolCall(
                nombre="consultar_stock",
                argumentos={"sku": "SAC-0388", "talle": 50},
                resultado={"stock": saco["stock"]["50"], "precio": saco["precio"]},
            ),
        ],
        response="El primer candidato, SAC-0417, está agotado en tu talle. Te propongo el SAC-0388, "
                 "saco tropical azul marino, con la camisa CAM-1102: total $253.400. "
                 "Para un casamiento de noche: saco oscuro con camisa clara (GUIA-07); "
                 "el azul marino contrasta con tu pantalón negro (GUIA-12); la tela tropical es liviana para enero (GUIA-03).",
        recommendation=Recommendation(
            productos=[
                Producto(id=saco["id"], talle=50, stock=saco["stock"]["50"], precio=saco["precio"]),
                Producto(id=camisa["id"], talle="M", stock=camisa["stock"]["M"], precio=camisa["precio"]),
            ],
            propias=["pant", "zap"],
            total=saco["precio"] + camisa["precio"],
            viable=True,
        ),
        rankings=Rankings(
            semantica=["SAC-0417", "SAC-0390", "SAC-0388", "SAC-0233", "SAC-0451", "SAC-0512", "SAC-0602", "SAC-0187"],
            contexto=["SAC-0388", "SAC-0233", "SAC-0451", "SAC-0417", "SAC-0512", "SAC-0602", "SAC-0187", "SAC-0390"],
            hibrido=["SAC-0388", "SAC-0233", "SAC-0451", "SAC-0417", "SAC-0512", "SAC-0187", "SAC-0602", "SAC-0390"],
        ),
        decision="recomendar",
        etapas=[
            Etapa(nombre="entender_pedido", duracion_ms=320.0, inicio_ms=0.0),
            Etapa(nombre="retrieval", duracion_ms=110.0, inicio_ms=320.0),
            Etapa(nombre="perfil", duracion_ms=12.0, inicio_ms=430.0),
            Etapa(nombre="stock", duracion_ms=9.0, inicio_ms=442.0),
            Etapa(nombre="ranking", duracion_ms=4.0, inicio_ms=451.0),
            Etapa(nombre="generar_respuesta", duracion_ms=880.0, inicio_ms=455.0),
        ],
        duracion_total_ms=1335.0,
    )
    return CaseTrace(caso_id="caso_tipico", turnos=[turno])


def _trace_restriccion(catalogo: dict) -> CaseTrace:
    turno = Turn(
        turn_id=1,
        user_input="Casamiento de noche en verano. Necesito un saco para mi pantalón negro. "
                   "Uso talle 56 y tengo $120.000 como máximo.",
        retrieved_contexts=[
            Context(id="GUIA-03", tipo="guia", texto="En verano: lino, mezcla lino y tropical...", score=None),
        ],
        tool_calls=[
            ToolCall(
                nombre="consultar_stock",
                argumentos={"talle": 56, "presupuesto": 120000, "temporada": "verano"},
                resultado={"filas": 0},
            ),
        ],
        response="No encontré un saco que cumpla todo a la vez. Lo que bloquea es el presupuesto: "
                 "en talle 56 hay dos sacos de verano, desde $134.000. ¿Qué cambio aceptarías?",
        recommendation=Recommendation(viable=False, motivo="presupuesto"),
        decision="preguntar",
        etapas=[
            Etapa(nombre="retrieval", duracion_ms=95.0, inicio_ms=0.0),
            Etapa(nombre="stock", duracion_ms=7.0, inicio_ms=95.0),
            Etapa(nombre="generar_respuesta", duracion_ms=620.0, inicio_ms=102.0),
        ],
        duracion_total_ms=722.0,
    )
    return CaseTrace(caso_id="restriccion_incumplida", turnos=[turno])


def _trace_cambio_preferencia(catalogo: dict) -> CaseTrace:
    saco = _producto(catalogo, "SAC-0451")
    camisa = _producto(catalogo, "CAM-1150")
    turno = Turn(
        turn_id=3,
        user_input="¿Y si bajo el presupuesto a $230.000?",
        retrieved_contexts=[
            Context(id="SAC-0451", tipo="ficha", texto=saco["descripcion"], score=0.78),
            Context(id="GUIA-12", tipo="guia", texto="Con pantalón negro funcionan azul marino, gris carbón y verdes profundos...", score=None),
            Context(id="GUIA-03", tipo="guia", texto="En verano: lino, mezcla lino y tropical...", score=None),
        ],
        tool_calls=[
            ToolCall(
                nombre="consultar_stock",
                argumentos={"sku": "SAC-0451", "talle": 50},
                resultado={"stock": saco["stock"]["50"], "precio": saco["precio"]},
            ),
            ToolCall(
                nombre="consultar_stock",
                argumentos={"sku": "CAM-1150", "talle": "M"},
                resultado={"stock": camisa["stock"]["M"], "precio": camisa["precio"]},
            ),
        ],
        response="Con $230.000 cambio la camisa por la CAM-1150 y mantengo el saco verde: total $227.900. "
                 "Verde botella, como pediste; los verdes profundos van bien con negro de noche (GUIA-12). "
                 "Mezcla de lino, liviana para enero (GUIA-03).",
        recommendation=Recommendation(
            productos=[
                Producto(id=saco["id"], talle=50, stock=saco["stock"]["50"], precio=saco["precio"]),
                Producto(id=camisa["id"], talle="M", stock=camisa["stock"]["M"], precio=camisa["precio"]),
            ],
            propias=["pant", "zap"],
            total=saco["precio"] + camisa["precio"],
            viable=True,
        ),
        decision="recomendar",
        etapas=[
            Etapa(nombre="entender_pedido", duracion_ms=300.0, inicio_ms=0.0),
            Etapa(nombre="retrieval", duracion_ms=105.0, inicio_ms=300.0),
            Etapa(nombre="perfil", duracion_ms=10.0, inicio_ms=405.0),
            Etapa(nombre="stock", duracion_ms=8.0, inicio_ms=415.0),
            Etapa(nombre="ranking", duracion_ms=3.0, inicio_ms=423.0),
            Etapa(nombre="generar_respuesta", duracion_ms=840.0, inicio_ms=426.0),
        ],
        duracion_total_ms=1266.0,
    )
    return CaseTrace(caso_id="cambio_preferencia", turnos=[turno])


def _trace_pendiente(caso_id: str, entrada: list[str]) -> CaseTrace:
    turno = Turn(
        turn_id=1,
        user_input=entrada[0] if entrada else "",
        response="[mock] pendiente: este caso necesita la implementación real.",
        decision="",
    )
    return CaseTrace(caso_id=caso_id, turnos=[turno])


def run_case(caso: dict) -> CaseTrace:
    """Mock assistant: same signature the real one will expose."""
    catalogo = _load("catalogo.json")
    cid = caso["id"]
    if cid == "caso_tipico":
        return _trace_caso_tipico(catalogo)
    if cid == "restriccion_incumplida":
        return _trace_restriccion(catalogo)
    if cid == "cambio_preferencia":
        return _trace_cambio_preferencia(catalogo)
    return _trace_pendiente(cid, caso.get("entrada", []))
