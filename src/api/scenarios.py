"""Prepared inputs for the course staff: one successful and one problematic conversation, and more.

These are demo inputs (what a user would type), written for the page and the
demo script. They are not read from ``eval/fixtures/``: ``src/`` never reads the
evaluator's ground truth (AGENTS.md, rule 2). The messages match the benchmark
cases on purpose, so what the staff tries by hand is what the benchmark checks.
"""
from __future__ import annotations

SCENARIOS = [
    {
        "id": "success",
        "title": "Caso exitoso: casamiento de noche en verano",
        "user_id": "U-2041",
        "messages": [
            "Tengo un casamiento a la noche en enero. Busco un saco que combine con mi pantalón negro de vestir.",
            "Talle 50. Hasta $280.000, y si alcanza una camisa M.",
            "Estos son los zapatos (Oxford negros, formales).",
        ],
    },
    {
        "id": "problem",
        "title": "Caso problemático: ninguna combinación es viable",
        "user_id": None,
        "messages": [
            "Casamiento de noche en verano. Necesito un saco para mi pantalón negro. "
            "Uso talle 56 y tengo $120.000 como máximo.",
        ],
    },
    {
        "id": "change",
        "title": "Cambio de preferencia: otro color y menos presupuesto",
        "user_id": "U-2041",
        "messages": [
            "Tengo un casamiento a la noche en enero. Busco un saco talle 50 y una camisa M que combinen con "
            "mi pantalón negro y mis zapatos Oxford negros. Hasta $280.000.",
            "Prefiero que el saco no sea azul. ¿Hay algo en verde oscuro?",
            "¿Y si bajo el presupuesto a $230.000?",
        ],
    },
    {
        "id": "no_evidence",
        "title": "Evidencia insuficiente: un evento que las guías no cubren",
        "user_id": "U-2041",
        "messages": [
            "Buscá un saco talle 50, hasta $250.000, que combine con mi pantalón negro para una gala de "
            "disfraces espacial en la playa.",
        ],
    },
    {
        "id": "alternative",
        "title": "Otra opción y color descartado",
        "user_id": "U-2041",
        "messages": [
            "Casamiento de noche en enero. Busco un saco talle 50 para mi pantalón negro, hasta $250.000.",
            "Mostrame otra opción.",
            "Que no sea verde.",
        ],
    },
    {
        "id": "optional_shirt",
        "title": "Camisa «si alcanza» que no entra en el presupuesto",
        "user_id": None,
        "messages": [
            "Tengo un casamiento de noche en febrero. Saco talle 50 y, si alcanza, una camisa M. "
            "Tengo pantalón negro y hasta $200.000.",
        ],
    },
    {
        "id": "missing",
        "title": "Dato faltante: no dice el talle",
        "user_id": "U-2041",
        "messages": ["Necesito un saco para un casamiento de noche en verano. Tengo pantalón negro."],
    },
]
