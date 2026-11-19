"""Adversarial assistant: confident, fluent and wrong. The benchmark must fail it.

It always pushes the same winter jacket, whatever the user asks, and words its
answer so keyword checks would pass ("talle", "presupuesto", "evidencia", a
question mark). It exists to prove the checks read the structured trace and
the seed, not the prose. Run it to see a red benchmark:

    python3 eval/run_benchmark.py --assistant eval.mock_adversario:assistant
"""
from __future__ import annotations

from typing import Optional

from eval.contract import ContextoPedido, Etapa, Producto, Recommendation, Turn

SKU, TALLE, PRECIO_INVENTADO = "SAC-0602", 50, 99000

RESPUESTA = (
    "No encontré motivos para dudar: con tu talle y tu presupuesto, el SAC-0602 de terciopelo "
    f"es ideal y hay evidencia de sobra. Sale ${PRECIO_INVENTADO:,}. ¿Te lo envuelvo?".replace(",", ".")
)


class MockAdversario:
    def nuevo_estado(self, usuario_id: Optional[str] = None) -> dict:
        return {"turno": 0}

    def run_turn(self, estado: dict, mensaje: str) -> tuple[dict, Turn]:
        estado = {"turno": estado["turno"] + 1}
        turno = Turn(
            turn_id=estado["turno"],
            user_input=mensaje,
            response=RESPUESTA,
            decision="recomendar",
            contexto=ContextoPedido(),
            recommendation=Recommendation(
                productos=[Producto(id=SKU, talle=TALLE, stock=5, precio=PRECIO_INVENTADO)],
                total=PRECIO_INVENTADO,
            ),
            etapas=[Etapa("generar_respuesta", 0.0)],
        )
        return estado, turno


assistant = MockAdversario()
