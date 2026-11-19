"""Adversarial assistant: confident, fluent and wrong. The benchmark must fail it.

It always pushes the same winter jacket, whatever the user asks, and words its
(Spanish) answer so keyword checks would pass: it mentions the size, the
budget and the evidence, and ends with a question mark. It exists to prove the
checks read the structured trace and the seed, not the prose. Run it to see a
red benchmark:

    python3 eval/run_benchmark.py --assistant eval.mock_adversary:assistant
"""
from __future__ import annotations

from typing import Optional

from eval.contract import Product, Recommendation, RequestContext, Stage, Turn

SKU, SIZE, MADE_UP_PRICE = "SAC-0602", 50, 99000

REPLY = (
    "No encontré motivos para dudar: con tu talle y tu presupuesto, el SAC-0602 de terciopelo "
    f"es ideal y hay evidencia de sobra. Sale ${MADE_UP_PRICE:,}. ¿Te lo envuelvo?".replace(",", ".")
)


class MockAdversary:
    def new_state(self, user_id: Optional[str] = None) -> dict:
        return {"turn": 0}

    def run_turn(self, state: dict, message: str) -> tuple[dict, Turn]:
        state = {"turn": state["turn"] + 1}
        turn = Turn(
            turn_id=state["turn"],
            user_input=message,
            response=REPLY,
            decision="recommend",
            context=RequestContext(),
            recommendation=Recommendation(
                products=[Product(id=SKU, size=SIZE, stock=5, price=MADE_UP_PRICE)],
                total=MADE_UP_PRICE,
            ),
            stages=[Stage("generate_response", 0.0)],
        )
        return state, turn


assistant = MockAdversary()
