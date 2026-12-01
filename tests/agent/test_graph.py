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
from src.agent import rules
from src.infra.corpus_index import SearchHit
from src.rag.retriever import Retriever

PRODUCTS = {
    "SAC-1": {"id": "SAC-1", "type": "jacket", "name": "Saco lino azul", "color_name": "azul"},
    "SAC-2": {"id": "SAC-2", "type": "jacket", "name": "Saco lino verde", "color_name": "verde"},
    "CAM-1": {"id": "CAM-1", "type": "shirt", "name": "Camisa blanca", "color_name": "blanco"},
    "CAM-2": {"id": "CAM-2", "type": "shirt", "name": "Camisa celeste", "color_name": "celeste"},
}
ONE_JACKET = [[{"id": "SAC-1"}, {"id": "CAM-1"}], [{"id": "SAC-1"}, {"id": "CAM-2"}]]
"""Two options that share their only jacket, as after "Mostrame otras camisas"."""
TWO_JACKETS = [[{"id": "SAC-1"}, {"id": "CAM-1"}], [{"id": "SAC-2"}, {"id": "CAM-1"}]]
TWO_OUTFITS = [[{"id": "SAC-1"}, {"id": "CAM-1"}], [{"id": "SAC-2"}, {"id": "CAM-2"}]]


def understand_turn(message: str, last_options: list, excluded_colors: tuple = (), locked: dict | None = None,
                    color: str | None = None, last_reply: str = "") -> dict:
    """Run ``understand_request`` on ``message`` after a turn that offered ``last_options``.

    The conversation so far: a night wedding, jacket 50 and shirt M, up to $280.000, with the
    jacket ``color`` asked, the jacket colors in ``excluded_colors`` rejected and the products in
    ``locked`` chosen. ``last_reply`` is the assistant's last answer.
    """
    from src.agent.graph import TurnGraph

    graph = TurnGraph(SimpleNamespace(llm_reader=None, stock_db=SimpleNamespace(product=PRODUCTS.__getitem__)))
    conversation = {
        "context": RequestContext(event="night_wedding", sizes={"jacket": 50, "shirt": "M"}, budget=280000,
                                  color=color),
        "own_descriptions": {}, "event_text": "", "wedding_pending": False, "wants_shirt": True,
        "excluded_colors": list(excluded_colors), "locked_products": dict(locked or {}),
        "last_options": last_options, "last_reply": last_reply,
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


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class ChoiceTest(unittest.TestCase):
    """Only a clause that chooses fixes a product: not one that rejects, asks for another or asks."""

    def test_rejecting_the_only_jacket_shown_does_not_fix_it(self):
        for message in ("Prefiero que el saco no sea azul, puedo subir a $400.000", "Prefiero otro color de saco"):
            with self.subTest(message=message):
                self.assertEqual(understand_turn(message, ONE_JACKET)["details"]["locked_products"], {})

    def test_a_rejection_or_a_question_fixes_no_jacket(self):
        for message, options in (("Prefiero que el saco no sea azul. ¿Hay algo en verde oscuro?", TWO_JACKETS),
                                 ("¿Me quedo con el saco?", ONE_JACKET)):
            with self.subTest(message=message):
                self.assertEqual(understand_turn(message, options)["details"]["locked_products"], {})

    def test_a_jacket_in_a_rejected_color_is_never_fixed(self):
        update = understand_turn("Prefiero el saco, que no sea azul", ONE_JACKET)
        self.assertEqual(update["details"]["locked_products"], {})

    def test_another_color_of_jacket_asks_for_another_jacket(self):
        for message in ("Prefiero otro color de saco", "Prefiero el saco en otro color", "Prefiero un saco de otro color"):
            with self.subTest(message=message):
                update = understand_turn(message, ONE_JACKET, locked={"jacket": "SAC-1"})
                self.assertEqual(update["details"]["locked_products"], {})
                self.assertEqual(update["details"]["option_focus"], "jacket")
                self.assertTrue(update["understanding"].alternative)

    def test_rejecting_the_color_of_a_fixed_jacket_releases_it(self):
        update = understand_turn("Prefiero que el saco no sea azul", ONE_JACKET,
                                 locked={"jacket": "SAC-1", "shirt": "CAM-1"})
        self.assertEqual(update["details"]["locked_products"], {"shirt": "CAM-1"})

    def test_a_sku_the_message_rejects_or_asks_about_is_not_fixed(self):
        for message in ("No quiero el SAC-1, prefiero otro", "No me gusta SAC-1, prefiero otro saco",
                        "¿Me quedo con SAC-1 o con SAC-2?"):
            with self.subTest(message=message):
                self.assertEqual(understand_turn(message, TWO_JACKETS)["details"]["locked_products"], {})

    def test_real_choices_still_fix_the_product(self):
        cases = (
            ("Me quedo con SAC-1", ONE_JACKET, {"jacket": "SAC-1"}),
            ("Vamos con SAC-2, CAM-1", TWO_JACKETS, {"jacket": "SAC-2", "shirt": "CAM-1"}),
            ("Elijo la opción 2", TWO_JACKETS, {"jacket": "SAC-2", "shirt": "CAM-1"}),
            ("Vamos con el saco lino verde", TWO_JACKETS, {"jacket": "SAC-2"}),
            ("Me quedo con el saco", ONE_JACKET, {"jacket": "SAC-1"}),
            ("Me quedo con el saco, pero mostrame otras camisas", ONE_JACKET, {"jacket": "SAC-1"}),
            ("Me quedo con el saco lino verde y mostrame otras camisas", TWO_JACKETS, {"jacket": "SAC-2"}),
            ("Me quedo con el saco ¿tenés otras camisas?", ONE_JACKET, {"jacket": "SAC-1"}),
            ("Me quedo con la camisa celeste pero quiero otro saco", TWO_OUTFITS, {"shirt": "CAM-2"}),
        )
        for message, options, locked in cases:
            with self.subTest(message=message):
                self.assertEqual(understand_turn(message, options)["details"]["locked_products"], locked)

    def test_a_jacket_the_last_reply_named_but_did_not_offer_is_not_chosen_by_name(self):
        """The reply named an excluded jacket ("El más parecido…, queda afuera"); "el saco" is still the only one offered."""
        reply = ("Te propongo SAC-1 con CAM-1 o CAM-2. El más parecido a tu pedido, SAC-2 (Saco lino verde), "
                 "queda afuera: supera tu presupuesto.")
        update = understand_turn("Me quedo con el saco", ONE_JACKET, last_reply=reply)
        self.assertEqual(update["details"]["locked_products"], {"jacket": "SAC-1"})


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class NoCandidatesTest(unittest.TestCase):
    """A requested garment without candidates reaches ``ranking``: the turn says so, it asks for no change."""

    def test_a_ranking_without_candidates_for_a_garment_is_no_evidence(self):
        from src.agent.graph import TurnGraph

        graph = TurnGraph(SimpleNamespace(llm_reader=None, popularity={}))
        understanding = SimpleNamespace(
            context=RequestContext(event="night_wedding", season="summer", sizes={"shoes": 42}),
            excluded_colors=[], optional_shirt=False, alternative=False,
        )
        state = {"understanding": understanding, "conversation": {}, "items": [],
                 "details": {"option_focus": None, "locked_products": {}, "scoped_colors": {}},
                 "turn": Turn(turn_id=1, user_input="")}
        self.assertEqual(graph.ranking(state)["decision"], "no_evidence")


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class InventedEventTest(unittest.TestCase):
    """An event the model reads in a message that names none is not an event: the turn asks for it."""

    def test_a_greeting_the_model_reads_as_an_event_asks_for_the_event(self):
        from src.agent.graph import TurnGraph

        class Reader:
            def read(self, *args):
                return rules.Reading(event="other", event_text="saludo"), {}

        graph = TurnGraph(SimpleNamespace(llm_reader=Reader(), stock_db=SimpleNamespace(product=PRODUCTS.__getitem__)))
        conversation = {
            "context": RequestContext(), "own_descriptions": {}, "event_text": "", "wedding_pending": False,
            "wants_shirt": False, "excluded_colors": [], "locked_products": {}, "last_options": [],
        }
        message = "hola, ¿qué tal?"
        state = {"message": message, "conversation": conversation, "turn": Turn(turn_id=1, user_input=message),
                 "usage": {}, "details": {}}
        update = graph.understand_request(state)
        self.assertEqual(update["decision"], "clarify")
        self.assertIn("event", update["missing"])


class ScriptedIndex:
    """A corpus index whose similarities are written per query; the real ``Retriever`` runs on it.

    ``documents`` maps an id to ``(kind, text, product_type)`` and ``similarity`` maps a query to
    ``{id: score}``; a pair it does not list scores 0.
    """

    def __init__(self, documents: dict[str, tuple], similarity: dict[str, dict[str, float]]) -> None:
        self.documents = documents
        self.similarity = similarity

    def count(self) -> int:
        return len(self.documents)

    def search(self, query: str, k: int = 5, kind: str | None = None, product_type: str | None = None) -> list:
        hits = [SearchHit(id=doc_id, kind=doc_kind, text=text, score=self.similarity.get(query, {}).get(doc_id, 0.0))
                for doc_id, (doc_kind, text, doc_type) in self.documents.items()
                if kind in (None, doc_kind) and product_type in (None, doc_type)]
        return sorted(hits, key=lambda hit: -hit.score)[:k]


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class LexicalBackupTest(unittest.TestCase):
    def test_the_guide_the_lexical_backup_adds_carries_its_similarity_to_the_query(self):
        """The event phrase's closest guide does not name the cóctel, so the lexical backup adds GUIA-15.

        It enters ``retrieved_contexts`` with its similarity to the turn's query (0.2), not to the
        event phrase (0.35); ``facet_guides`` keeps the event phrase's guide.
        """
        from src.agent.graph import TurnGraph

        query, event = "saco para cóctel o after office", "cóctel o after office"
        index = ScriptedIndex(
            {"GUIA-05": ("guide", "Evento de día al aire libre.", None),
             "GUIA-18": ("guide", "Casual de fin de semana.", None),
             "GUIA-07": ("guide", "Casamiento de noche.", None),
             "GUIA-15": ("guide", "Cóctel o after office: saco sport sin estructura.", None),
             "SAC-1": ("sheet", "Saco sport azul.", "jacket")},
            {query: {"GUIA-05": 0.6, "GUIA-18": 0.5, "GUIA-07": 0.4, "GUIA-15": 0.2, "SAC-1": 0.3},
             event: {"GUIA-05": 0.4, "GUIA-15": 0.35}},
        )
        graph = TurnGraph(SimpleNamespace(retriever=Retriever(index)))
        understanding = SimpleNamespace(context=RequestContext(event="other", sizes={"jacket": 50}),
                                        own_descriptions={}, event_text="cóctel after office",
                                        wants_shirt=False, wanted={})
        turn = Turn(turn_id=1, user_input="Es para un cóctel after office, saco talle 50")
        update = graph.retrieval({"understanding": understanding, "details": {"locked_products": {}}, "turn": turn})
        self.assertEqual(turn.retrieval_query, query)
        self.assertEqual(update["details"]["facet_guides"], {"event": "GUIA-15"})
        self.assertEqual({c.id: c.score for c in turn.retrieved_contexts},
                         {"GUIA-05": 0.6, "GUIA-18": 0.5, "GUIA-07": 0.4, "GUIA-15": 0.2, "SAC-1": 0.3})


@unittest.skipIf(langgraph is None, "langgraph is not installed")
class ClarifyQuestionsTest(unittest.TestCase):
    def test_every_question_is_for_a_slot_the_graph_asks(self):
        """``clarify`` receives the slots of ``TurnGraph.missing_slots``: a question for another slot is never
        shown, and a slot without a question is asked with nothing to say."""
        from src.admin import settings as admin_settings
        from src.agent.graph import TurnGraph

        every_garment = {"jacket": True, "shirt": True, "trousers": True, "shoes": True}
        asked = {*TurnGraph.missing_slots(RequestContext()),
                 *TurnGraph.missing_slots(RequestContext(), wanted=every_garment)}
        self.assertEqual(set(admin_settings.defaults()["replies"]["questions"]), asked)


if __name__ == "__main__":
    unittest.main()
