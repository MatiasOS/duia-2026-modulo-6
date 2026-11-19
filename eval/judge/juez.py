"""LLM judge for what code cannot check: the prose of the answer.

Deterministic checks read the structured trace; the judge reads the text.
It is provider-agnostic: the model is a callable ``llm(prompt) -> str`` handed
in by the caller, so choosing the judge model touches no code here.

A judge is a model too. Before trusting it, run ``calibrar`` against the
hand-labeled examples and log a manual review (``revision_manual.md``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from eval.contract import CaseTrace, Turn

DIR = Path(__file__).resolve().parent

# Bump when prompt.md or rubrica.md change, and record it with every result.
VERSION = "1"

# One verdict each; defined in rubrica.md.
CRITERIOS = (
    "evidencia_pertinente",
    "respuesta_fundada",
    "accion_adecuada",
    "explica_adecuacion",
    "distingue_propias",
)
VEREDICTOS = ("si", "no", "na")

LLM = Callable[[str], str]


def construir_evidencia(turno: Turn) -> list[str]:
    """Everything the answer may lean on: retrieved sources and tool results.

    Prices and stock come from the stock tool, not from the fichas. Leaving the
    tool results out would make a correct answer look like a hallucination.
    """
    evidencia = [f"[{c.id}] ({c.tipo}) {c.texto}" for c in turno.retrieved_contexts]
    for tc in turno.tool_calls:
        argumentos = ", ".join(f"{k}={v}" for k, v in tc.argumentos.items())
        resultado = ", ".join(f"{k}={v}" for k, v in tc.resultado.items())
        evidencia.append(f"[{tc.nombre}({argumentos})] {resultado}")
    return evidencia


def entrada_del_juez(trace: CaseTrace) -> dict:
    """What the judge sees to assess the final turn of a trace."""
    final = trace.turnos[-1]
    conversacion = []
    for turno in trace.turnos[:-1]:
        conversacion += [
            {"rol": "usuario", "texto": turno.user_input},
            {"rol": "asistente", "texto": turno.response},
        ]
    conversacion.append({"rol": "usuario", "texto": final.user_input})
    return {
        "conversacion": conversacion,
        "evidencia": construir_evidencia(final),
        "decision": final.decision,
        "respuesta": final.response,
    }


def construir_prompt(entrada: dict) -> str:
    roles = {"usuario": "user", "asistente": "assistant"}
    campos = {
        "{{conversation}}": "\n".join(f"{roles[m['rol']]}: {m['texto']}" for m in entrada["conversacion"]),
        "{{evidence}}": "\n".join(f"- {e}" for e in entrada["evidencia"]) or "(none)",
        "{{decision}}": entrada["decision"],
        "{{response}}": entrada["respuesta"],
    }
    prompt = (DIR / "prompt.md").read_text(encoding="utf-8")
    for marcador, valor in campos.items():
        prompt = prompt.replace(marcador, valor)
    return prompt


def interpretar(salida: str) -> dict:
    """Parse the judge's JSON into {criterio: {veredicto, razon}}. Raises ValueError if malformed."""
    encontrado = re.search(r"\{.*\}", salida, re.DOTALL)
    if not encontrado:
        raise ValueError("el juez no devolvió JSON")
    try:
        datos = json.loads(encontrado.group(0))
    except json.JSONDecodeError as e:
        raise ValueError(f"el juez devolvió JSON inválido: {e}") from e
    veredictos = {}
    for criterio in CRITERIOS:
        item = datos.get(criterio)
        if not isinstance(item, dict) or item.get("veredicto") not in VEREDICTOS:
            raise ValueError(f"veredicto inválido para {criterio}: {item!r}")
        veredictos[criterio] = {"veredicto": item["veredicto"], "razon": str(item.get("razon", ""))}
    return veredictos


def juzgar(entrada: dict, llm: LLM) -> dict:
    """One judgment: {criterio: {veredicto, razon}}."""
    return interpretar(llm(construir_prompt(entrada)))


def cargar_calibracion() -> list[dict]:
    with open(DIR / "calibracion.json", encoding="utf-8") as f:
        return json.load(f)["ejemplos"]


def calibrar(llm: LLM, ejemplos: list[dict] | None = None) -> dict:
    """Agreement of the judge with the hand labels, per criterion, plus every disagreement."""
    ejemplos = cargar_calibracion() if ejemplos is None else ejemplos
    aciertos = dict.fromkeys(CRITERIOS, 0)
    desacuerdos = []
    for ejemplo in ejemplos:
        veredictos = juzgar(ejemplo["entrada"], llm)
        for criterio in CRITERIOS:
            juez, humano = veredictos[criterio]["veredicto"], ejemplo["etiquetas"][criterio]
            if juez == humano:
                aciertos[criterio] += 1
            else:
                desacuerdos.append({
                    "ejemplo": ejemplo["id"], "criterio": criterio, "humano": humano, "juez": juez,
                    "razon_del_juez": veredictos[criterio]["razon"],
                })
    return {
        "version": VERSION,
        "ejemplos": len(ejemplos),
        "acuerdo": {c: aciertos[c] / len(ejemplos) for c in CRITERIOS} if ejemplos else {},
        "desacuerdos": desacuerdos,
    }
