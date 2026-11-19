"""Harness: replays a case against an assistant, turn by turn.

The harness owns ``run_case`` so the anti-leak rule is structural: the
assistant receives the user id and the messages, never the case. It also
times every turn with its own clock, independent of what the agent reports.
"""
from __future__ import annotations

import importlib
import time

from eval.contract import Assistant, CaseTrace


def run_case(assistant: Assistant, caso: dict) -> CaseTrace:
    """Feed ``caso["entrada"]`` to the assistant and collect one Turn per message."""
    entrada = caso["entrada"]
    estado = assistant.nuevo_estado(entrada.get("usuario_id"))
    turnos = []
    for mensaje in entrada["mensajes"]:
        inicio = time.perf_counter()
        estado, turno = assistant.run_turn(estado, mensaje)
        turno.duracion_medida_ms = (time.perf_counter() - inicio) * 1000
        turnos.append(turno)
    return CaseTrace(caso_id=caso["id"], turnos=turnos)


def cargar_assistant(ruta: str) -> Assistant:
    """Load an assistant from ``modulo:atributo`` (e.g. ``src.agente:assistant``).

    The attribute may be an instance or a class; a class is instantiated with
    no arguments.
    """
    modulo, _, atributo = ruta.partition(":")
    if not atributo:
        raise ValueError(f"se esperaba 'modulo:atributo', llegó {ruta!r}")
    objeto = getattr(importlib.import_module(modulo), atributo)
    assistant = objeto() if isinstance(objeto, type) else objeto
    if not isinstance(assistant, Assistant):
        raise TypeError(f"{ruta} no implementa nuevo_estado y run_turn (ver eval/contract.py)")
    return assistant
