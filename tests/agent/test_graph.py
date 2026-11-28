"""The ``understand_request`` stage across turns: which product the user chose and which jacket colors they rejected.

The stage runs on an in-memory assistant: no storage, no LLM. The previous turn offered
``last_options``; the message is read against them.
"""
import unittest
from types import SimpleNamespace

try:
    import langgraph  # noqa: F401
except ImportError:  # pragma: no cover
    langgraph = None

from eval.contract import RequestContext, Turn

PRODUCTS = {
    "SAC-1": {"id": "SAC-1", "type": "jacket", "name": "Saco lino azul", "color_name": "azul"},
    "SAC-2": {"id": "SAC-2", "type": "jacket", "name": "Saco lino verde", "color_name": "verde"},
    "CAM-1": {"id": "CAM-1", "type": "shirt", "name": "Camisa blanca", "color_name": "blanco"},
    "CAM-2": {"id": "CAM-2", "type": "shirt", "name": "Camisa celeste", "color_name": "celeste"},
}
ONE_JACKET = [[{"id": "SAC-1"}, {"id": "CAM-1"}], [{"id": "SAC-1"}, {"id": "CAM-2"}]]
"""Two options that share their only jacket, as after "Mostrame otras camisas"."""
TWO_JACKETS = [[{"id": "SAC-1"}, {"id": "CAM-1"}], [{"id": "SAC-2"}, {"id": "CAM-1"}]]


def understand_turn(message: str, last_options: list, excluded_colors: tuple = (), locked: dict | None = None,
                    color: str | None = None) -> dict:
    """Run ``understand_request`` on ``message`` after a turn that offered ``last_options``.

    The conversation so far: a night wedding, jacket 50 and shirt M, up to $280.000, with the
    jacket ``color`` asked, the jacket colors in ``excluded_colors`` rejected and the products in
    ``locked`` chosen.
    """
    from src.agent.graph import TurnGraph

    graph = TurnGraph(SimpleNamespace(llm_reader=None, stock_db=SimpleNamespace(product=PRODUCTS.__getitem__)))
    conversation = {
        "context": RequestContext(event="night_wedding", sizes={"jacket": 50, "shirt": "M"}, budget=280000,
                                  color=color),
        "own_descriptions": {}, "event_text": "", "wedding_pending": False, "wants_shirt": True,
        "excluded_colors": list(excluded_colors), "locked_products": dict(locked or {}),
        "last_options": last_options,
    }
    state = {"message": message, "conversation": conversation, "turn": Turn(turn_id=2, user_input=message),
             "usage": {}, "details": {}}
    return graph.understand_request(state)


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class RejectedColorTest(unittest.TestCase):
    """A color asked for the shirt is the shirt's: the jacket keeps the colors it had rejected."""

    def test_a_color_asked_for_the_shirt_keeps_the_jacket_rejection(self):
        update = understand_turn("¿Qué camisas tenés en azul?", TWO_JACKETS, excluded_colors=("azul",), color="verde")
        self.assertEqual(update["understanding"].excluded_colors, ["azul"])
        self.assertEqual(update["understanding"].context.color, "verde")
        self.assertEqual(update["details"]["excluded_colors"], ["azul"])
        self.assertEqual(update["details"]["scoped_colors"], {"shirt": "azul"})

    def test_asking_for_a_jacket_in_a_rejected_color_still_lifts_it(self):
        update = understand_turn("Quiero un saco en azul", TWO_JACKETS, excluded_colors=("azul",))
        self.assertEqual(update["understanding"].excluded_colors, [])
        self.assertEqual(update["understanding"].context.color, "azul")

    def test_a_new_rejection_next_to_a_shirt_color_is_kept(self):
        update = understand_turn("¿Qué camisas tenés en azul? Y que el saco no sea negro", TWO_JACKETS,
                                 excluded_colors=("azul",))
        self.assertEqual(update["understanding"].excluded_colors, ["azul", "negro"])


if __name__ == "__main__":
    unittest.main()
