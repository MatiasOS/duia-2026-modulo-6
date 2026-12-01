"""The assistant end to end: storage built in a temp dir with the real embedding model.

Skipped when the libraries are missing or the model cannot be loaded (for
example, offline on the first run). The conversations are the demo scenarios
(``src/api/scenarios.py``), checked against the contract invariants; the
benchmark itself (``eval/run_benchmark.py``) checks them against the evaluator's
ground truth, which ``src/`` never reads.

``AdminLLMModeTest`` starts the assistant on storage built without the model
(``tests/storage.py``): it checks how the LLM mode is resolved, not the answers.
"""
import json
import os
import re
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

try:
    import chromadb  # noqa: F401
    import langgraph  # noqa: F401
    import sentence_transformers  # noqa: F401
except ImportError:  # pragma: no cover
    langgraph = None

from eval.contract import CaseTrace, RequestContext
from eval.metrics.conformance import check_conformance
from eval.seed import load
from src.admin import settings as admin_settings
from src.admin.settings import SettingsStore
from src.agent import replies
from src.agent.ranking import Item
from src.api.scenarios import SCENARIOS
from src.infra import manifest, seed_data
from src.infra.build import build_index, build_stock
from src.infra.config import ROOT, load_settings
from src.infra.corpus_index import CorpusIndex, IndexNotBuiltError
from src.infra.manifest import StorageMismatchError
from src.infra.stock_db import build_stock_db
from src.rag.generator import LLMConfigurationError
from src.rag.prompt import money
from src.rag.retriever import SHEETS_PER_GARMENT
from tests.groq_fakes import GroqRejectsKey, GroqUnreachable
from tests.storage import constant_embedding, failed_build_storage, model_download_fails, offline_storage, seed_copy

SEED = ROOT / "data"
FULL = ROOT / "data" / "full"
MESSAGE = "Casamiento de noche en verano. Necesito un saco para mi pantalón negro. Uso talle 50 y tengo $300.000 como máximo."
"""A request that reaches the stock stage: a known event, a jacket, its size and a budget."""

EXPECTED_DECISIONS = {
    "success": ["clarify", "recommend", "recommend"],
    "problem": ["ask_change"],
    "change": ["recommend", "recommend", "recommend"],
    "no_evidence": ["no_evidence"],
    "missing": ["clarify"],
    "alternative": ["recommend", "recommend", "recommend"],
    "optional_shirt": ["recommend"],
}


class FakeResponse:
    def __init__(self, content):
        self.content = content
        self.usage_metadata = {"input_tokens": 10, "output_tokens": 5}


class FakeLLM:
    """Stands in for ChatGroq: structured output for the reader, text for the generator."""

    def __init__(self, extraction=None, text="Combina con tu pantalón negro (GUIA-12).", fail=False,
                 generation_error=None, error=None):
        """``fail`` breaks both uses of the model; ``generation_error`` is raised only when writing the explanation.

        ``error`` is raised by both uses (reading the message and writing the explanation);
        ``calls`` counts the requests made through either use.
        """
        self.extraction, self.text, self.fail = extraction or {}, text, fail
        self.generation_error, self.error, self.calls = generation_error, error, 0

    def with_structured_output(self, schema, include_raw=False):
        outer = self

        class Structured:
            def invoke(self, messages):
                outer.calls += 1
                if outer.fail:
                    raise RuntimeError("groq is down")
                if outer.error is not None:
                    raise outer.error
                if include_raw:
                    return {"raw": FakeResponse(""), "parsed": schema(**outer.extraction), "parsing_error": None}
                return schema(**outer.extraction)

        return Structured()

    def invoke(self, messages):
        self.calls += 1
        if self.fail:
            raise RuntimeError("groq is down")
        if self.error is not None:
            raise self.error
        if self.generation_error is not None:
            raise self.generation_error
        return FakeResponse(self.text)


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class AssistantTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from src.agent import OutfitAssistant

        cls._tmp = tempfile.TemporaryDirectory()
        settings = replace(load_settings(), data_dir=SEED, storage_dir=Path(cls._tmp.name))
        build_stock(settings)
        index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
        try:
            build_index(settings, index)
        except Exception as error:
            raise unittest.SkipTest(f"embedding model not available: {error}")
        finally:
            index.close()
        cls.settings = settings
        cls.offline = OutfitAssistant(settings=settings, mode="off")
        cls.make = staticmethod(lambda llm: OutfitAssistant(settings=settings, llm=llm, mode="auto"))
        cls.seed = load()

    @classmethod
    def tearDownClass(cls):
        cls.offline.retriever.index.close()
        cls._tmp.cleanup()

    def converse(self, assistant, scenario):
        state = assistant.new_state(scenario["user_id"])
        turns = []
        for message in scenario["messages"]:
            state, turn = assistant.run_turn(state, message)
            turn.measured_duration_ms = turn.total_duration_ms + 1
            turns.append(turn)
        return state, turns

    def test_every_scenario_takes_the_expected_decisions_and_honors_the_contract(self):
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario["id"]):
                _, turns = self.converse(self.offline, scenario)
                self.assertEqual([t.decision for t in turns], EXPECTED_DECISIONS[scenario["id"]])
                checks = check_conformance(scenario["messages"], CaseTrace(scenario["id"], turns), self.seed)
                failed = {name: c["detail"] for name, c in checks.items() if not c["passed"]}
                self.assertEqual(failed, {})

    def assert_scored_against_the_query(self, turn):
        """Every source carries its similarity to ``retrieval_query`` (CONTRACT.md, ``Context.score``), once."""
        search = self.offline.retriever.search
        expected = {c.id: c.score for kind in ("sheet", "guide") for c in search(turn.retrieval_query, 100, kind=kind)}
        for source in turn.retrieved_contexts:
            with self.subTest(id=source.id):
                self.assertEqual(source.score, expected[source.id])
        ids = [c.id for c in turn.retrieved_contexts]
        self.assertEqual(len(ids), len(set(ids)))

    def test_a_pinned_product_the_query_missed_carries_its_similarity_to_the_query(self):
        """A jacket chosen earlier that the new query no longer brings still enters, scored against that query."""
        state = self.offline.new_state(None)
        state, _ = self.offline.run_turn(state, "Casamiento de noche, quiero un saco talle 50")
        jacket = state["details"]["options"][0][0]["id"]
        state, _ = self.offline.run_turn(state, f"Me quedo con el {jacket}")
        state, turn = self.offline.run_turn(state, "Ahora quiero también una camisa talle M")
        self.assertEqual(state["locked_products"].get("jacket"), jacket)
        closest = self.offline.retriever.search(turn.retrieval_query, SHEETS_PER_GARMENT, kind="sheet",
                                                product_type="jacket")
        self.assertNotIn(jacket, [c.id for c in closest])
        self.assertIn(jacket, [c.id for c in turn.retrieved_contexts])
        self.assert_scored_against_the_query(turn)

    def test_a_cocktail_guide_carries_its_similarity_to_the_query(self):
        """With the seed's embeddings the cóctel guide is the event phrase's closest, so the event search adds it.

        The lexical backup's own path, a guide only it finds, is ``test_graph.LexicalBackupTest``.
        """
        _, turn = self.offline.run_turn(self.offline.new_state(None), "Es para un cóctel after office, saco talle 50")
        self.assertIn("GUIA-15", [c.id for c in turn.retrieved_contexts])
        self.assert_scored_against_the_query(turn)

    def test_a_recommendation_separates_own_garments_and_shows_ids_sizes_and_prices(self):
        _, turns = self.converse(self.offline, SCENARIOS[0])
        final = turns[-1]
        self.assertEqual(sorted(final.recommendation.own_garments), ["shoes", "trousers"])
        for product in final.recommendation.products:
            self.assertIn(product.id, final.response)
            self.assertIn(f"talle {product.size}", final.response)
        self.assertIn("Lo que ya tenés", final.response)

    def test_a_recommendation_reports_the_tokens_of_both_llm_calls(self):
        _, turns = self.converse(self.make(FakeLLM()), SCENARIOS[0])
        final = turns[-1]
        self.assertEqual(final.decision, "recommend")
        self.assertEqual((final.usage["llm_calls"], final.usage["input_tokens"], final.usage["output_tokens"]),
                         (2, 20, 10))

    def test_a_recommendation_offers_several_options_with_different_jackets(self):
        """A recommendation offers several options with different jackets.

        The other options are listed in the response; the contract's ``recommendation`` keeps the
        first one, SAC-0388.
        """
        _, turns = self.converse(self.offline, SCENARIOS[0])
        final = turns[-1]
        self.assertIn("**Otras opciones**", final.response)
        self.assertIn("Opción 2", final.response)
        self.assertEqual(final.recommendation.products[0].id, "SAC-0388")

    def test_another_option_changes_the_jacket_and_a_rejected_color_is_avoided(self):
        """Another option changes the jacket and a rejected color is avoided.

        It sets ``ranking.OPTIONS_COUNT`` to 1: one option per turn, as before the replies offered
        several.
        """
        from src.agent import ranking

        scenario = next(s for s in SCENARIOS if s["id"] == "alternative")
        previous, ranking.OPTIONS_COUNT = ranking.OPTIONS_COUNT, 1
        try:
            _, turns = self.converse(self.offline, scenario)
        finally:
            ranking.OPTIONS_COUNT = previous
        first, second, third = (t.recommendation.products[0].id for t in turns)
        self.assertNotEqual(first, second)
        self.assertNotEqual(self.seed.products[third]["color_name"], "verde")

    def test_rejecting_a_color_and_asking_for_another_fixes_no_jacket(self):
        scenario = next(s for s in SCENARIOS if s["id"] == "change")
        state, turns = self.converse(self.offline, scenario)
        self.assertFalse([t.response for t in turns if t.response.startswith("Mantengo tu selección")])
        self.assertEqual(state["locked_products"], {})
        self.assertEqual([p.id for p in turns[-1].recommendation.products], ["SAC-0451", "CAM-1150"])

    def test_rejecting_the_only_jacket_shown_recommends_another_color(self):
        state = self.offline.new_state(None)
        state, _ = self.offline.run_turn(state, "Casamiento de noche en enero. Busco un saco talle 50, hasta $190.000.")
        rejected = self.seed.products[state["last_options"][0][0]["id"]]["color_name"]
        state, turn = self.offline.run_turn(state, f"Prefiero que el saco no sea {rejected}, puedo subir a $250.000")
        self.assertEqual(turn.decision, "recommend")
        self.assertNotEqual(self.seed.products[turn.recommendation.products[0].id]["color_name"], rejected)

    def test_an_optional_shirt_is_left_out_when_it_does_not_fit(self):
        scenario = next(s for s in SCENARIOS if s["id"] == "optional_shirt")
        _, turns = self.converse(self.offline, scenario)
        products = turns[-1].recommendation.products
        self.assertEqual([self.seed.products[p.id]["type"] for p in products], ["jacket"])
        self.assertIn("No alcanzó para sumar camisa", turns[-1].response)

    def test_it_asks_the_shirt_size_and_understands_a_bare_letter(self):
        state = self.offline.new_state("U-2041")
        state, turn = self.offline.run_turn(state, "Casamiento de noche en enero, saco talle 50 y camisa, hasta $300.000")
        self.assertEqual((turn.decision, turn.missing), ("clarify", ["sizes"]))
        self.assertIn("talle de camisa", turn.response)
        state, turn = self.offline.run_turn(state, "m")
        self.assertEqual(turn.decision, "recommend")
        self.assertEqual({p.size for p in turn.recommendation.products}, {50, "M"})

    def test_a_shirt_the_user_had_is_bought_when_they_ask_for_one_in_a_size(self):
        state = self.offline.new_state(None)
        state, turn = self.offline.run_turn(
            state, "Casamiento de noche en enero, saco talle 50, ya tengo una camisa blanca, hasta $300.000")
        self.assertIn("**Lo que ya tenés** (no se compra): camisa blanca", turn.response)
        state, turn = self.offline.run_turn(state, "Mejor sumame una camisa M")
        self.assertEqual(turn.decision, "recommend")
        self.assertEqual([self.seed.products[p.id]["type"] for p in turn.recommendation.products], ["jacket", "shirt"])
        self.assertEqual(turn.recommendation.own_garments, [])
        self.assertNotIn("Lo que ya tenés", turn.response)

    def test_a_shirt_the_user_had_asked_for_without_a_size_asks_its_size(self):
        state = self.offline.new_state(None)
        state, turn = self.offline.run_turn(
            state, "Casamiento de noche en enero, saco talle 50, ya tengo una camisa blanca, hasta $300.000")
        self.assertIn("**Lo que ya tenés** (no se compra): camisa blanca", turn.response)
        state, turn = self.offline.run_turn(state, "Mejor sumame una camisa")
        self.assertEqual((turn.decision, turn.missing), ("clarify", ["sizes"]))
        self.assertIn("talle de camisa", turn.response)
        self.assertEqual(turn.context.own_garments, [])
        state, turn = self.offline.run_turn(state, "m")
        self.assertEqual(turn.decision, "recommend")
        self.assertEqual([self.seed.products[p.id]["type"] for p in turn.recommendation.products], ["jacket", "shirt"])
        self.assertEqual({p.size for p in turn.recommendation.products}, {50, "M"})

    def test_a_sold_out_size_offers_the_sizes_in_stock(self):
        messages = ["Casamiento de noche en verano, saco talle 54, hasta $280.000", "52"]
        _, (offer, answer) = self.converse(self.offline, {"user_id": None, "messages": messages})
        self.assertEqual(offer.recommendation.blocked_by, "size")
        self.assertIn("no hay talle 54; sí hay", offer.response)
        offered = {(sku, size)
                   for sku, sizes in re.findall(r"([A-Z]{2,}-\d+) \([^)]*\) en talle ([\w, ]+)", offer.response)
                   for size in sizes.split(", ")}
        self.assertTrue(offered)
        checked = {(call.arguments["sku"], str(call.arguments["size"])): call.result["stock"]
                   for call in offer.tool_calls}
        self.assertEqual({pair for pair in checked if pair[1] != "54"}, offered)
        self.assertTrue(all(checked[pair] > 0 for pair in offered))
        checks = check_conformance(messages, CaseTrace("sold_out_size", [offer, answer]), self.seed)
        self.assertEqual({name: c["detail"] for name, c in checks.items() if not c["passed"]}, {})
        self.assertEqual((answer.decision, answer.context.sizes), ("recommend", {"jacket": 52}))

    def test_a_follow_up_that_names_the_wedding_keeps_it(self):
        state = self.offline.new_state(None)
        state, turn = self.offline.run_turn(state, "Casamiento de noche en enero, saco talle 50, hasta $280.000")
        self.assertEqual(turn.context.event, "night_wedding")
        state, turn = self.offline.run_turn(state, "Para el casamiento, ¿tenés algo en azul?")
        self.assertIn(turn.decision, ("recommend", "ask_change"))
        self.assertEqual((turn.context.event, turn.context.color), ("night_wedding", "azul"))
        self.assertFalse(state["wedding_pending"])

    def test_an_exceeded_budget_offers_the_cheapest_combinations(self):
        state = self.offline.new_state(None)
        state, turn = self.offline.run_turn(state, "Casamiento de noche en verano, saco 50 y camisa M, hasta $150.000")
        self.assertIn("Las más económicas", turn.response)
        self.assertLessEqual({str(c.arguments["size"]) for c in turn.tool_calls}, {"50", "M"})
        state, turn = self.offline.run_turn(state, "250 mil")
        self.assertEqual((turn.decision, turn.context.budget), ("recommend", 250000))

    def test_the_closest_but_sold_out_jacket_is_explained(self):
        _, turns = self.converse(self.offline, SCENARIOS[0])
        self.assertIn("queda afuera", turns[-1].response)
        self.assertNotIn(turns[-1].rankings.semantic[0], turns[-1].citations)

    def test_shoes_the_catalog_lacks_are_named_instead_of_a_constraint(self):
        message = "Casamiento de noche en enero, quiero comprar zapatos, calzo 42"
        _, turns = self.converse(self.offline, {"user_id": None, "messages": [message]})
        turn = turns[0]
        self.assertEqual((turn.decision, turn.recommendation, turn.tool_calls), ("no_evidence", None, []))
        self.assertIn("El catálogo no tiene zapatos", turn.response)
        self.assertNotIn("presupuesto", turn.response)
        checks = check_conformance([message], CaseTrace("shoes", turns), self.seed)
        self.assertEqual({n: c["detail"] for n, c in checks.items() if not c["passed"]}, {})

    def test_shoes_without_a_size_are_not_asked_a_size(self):
        _, turns = self.converse(self.offline, {"user_id": None,
                                                "messages": ["Casamiento de noche en enero, quiero comprar zapatos"]})
        self.assertEqual((turns[0].decision, turns[0].missing), ("no_evidence", []))
        self.assertIn("El catálogo no tiene zapatos", turns[0].response)

    def test_a_missing_garment_offers_to_go_on_with_the_rest(self):
        messages = ["Casamiento de noche en enero, saco talle 50 y zapatos, calzo 42", "sin zapatos"]
        _, turns = self.converse(self.offline, {"user_id": None, "messages": messages})
        self.assertEqual([t.decision for t in turns], ["no_evidence", "recommend"])
        self.assertIn("El catálogo no tiene zapatos. ¿Seguimos solo con el saco?", turns[0].response)
        self.assertEqual({self.seed.products[p.id]["type"] for p in turns[1].recommendation.products}, {"jacket"})
        checks = check_conformance(messages, CaseTrace("rest", turns), self.seed)
        self.assertEqual({n: c["detail"] for n, c in checks.items() if not c["passed"]}, {})

    def test_after_a_missing_garment_any_answer_goes_on_without_it(self):
        """After a missing garment, any answer goes on without it.

        The reply says the catalog lacks the garment and asks a question; the answer to that
        question must not run into the same refusal again.
        """
        conversations = (
            ["Casamiento de noche en enero, quiero comprar zapatos, calzo 42", "sí, un saco talle 50"],
            ["Casamiento de noche en enero, saco talle 50 y zapatos, calzo 42", "sí"],
        )
        for messages in conversations:
            with self.subTest(first=messages[0]):
                _, turns = self.converse(self.offline, {"user_id": None, "messages": messages})
                self.assertEqual([t.decision for t in turns], ["no_evidence", "recommend"])
                self.assertIn("shoes", turns[0].context.sizes)
                self.assertNotIn("shoes", turns[1].context.sizes)
                self.assertEqual({self.seed.products[p.id]["type"] for p in turns[1].recommendation.products},
                                 {"jacket"})
                checks = check_conformance(messages, CaseTrace("answer", turns), self.seed)
                self.assertEqual({n: c["detail"] for n, c in checks.items() if not c["passed"]}, {})

    def test_the_llm_writes_the_explanation_and_its_citations_count(self):
        assistant = self.make(FakeLLM(text="Para la noche, saco oscuro (GUIA-07) y con pantalón negro va el azul (GUIA-12)."))
        _, turns = self.converse(assistant, SCENARIOS[0])
        final = turns[-1]
        self.assertIn("saco oscuro (GUIA-07)", final.response)
        self.assertIn("GUIA-12", final.citations)
        self.assertGreater(final.usage["llm_calls"], 0)
        self.assertEqual(final.decision, "recommend")

    def test_reasoning_cut_off_by_the_token_cap_falls_back_to_the_template(self):
        text = "<think>The customer wants a jacket for a night wedding. I should mention the guide and"
        state, turns = self.converse(self.make(FakeLLM(text=text)), SCENARIOS[0])
        _, offline = self.converse(self.offline, SCENARIOS[0])
        final = turns[-1]
        self.assertNotIn("<think>", final.response)
        self.assertEqual(final.response, offline[-1].response)
        self.assertEqual(final.usage["llm_errors"], 1)
        self.assertIn("GROQ_MAX_TOKENS", state["details"]["llm_error"])

    def test_an_explanation_naming_an_unverified_amount_or_id_is_replaced_by_the_template(self):
        _, offline = self.converse(self.offline, SCENARIOS[0])
        for text, claim in (("Hoy está en oferta a $99.000, ideal para la noche (GUIA-12).", "$99.000"),
                            ("También podés llevar el SAC-9999 (GUIA-12).", "SAC-9999")):
            with self.subTest(claim=claim):
                state, turns = self.converse(self.make(FakeLLM(text=text)), SCENARIOS[0])
                final = turns[-1]
                self.assertNotIn(claim, final.response)
                self.assertEqual(final.response, offline[-1].response)
                self.assertEqual(final.usage["explanations_rejected"], 1)
                self.assertEqual(state["details"]["unsupported_claims"], [claim])

    def test_an_explanation_the_check_cannot_read_is_replaced_by_the_template(self):
        """An amount too long for ``int()`` (Python caps it at 4300 digits) makes the check raise: the text is not kept."""
        amount = "$" + "9" * 5000
        _, turns = self.converse(self.make(FakeLLM(text=f"Cuesta {amount} (GUIA-12).")), SCENARIOS[0])
        _, offline = self.converse(self.offline, SCENARIOS[0])
        final = turns[-1]
        self.assertNotIn(amount, final.response)
        self.assertEqual(final.response, offline[-1].response)
        self.assertEqual(final.usage["llm_errors"], 1)

    def test_an_explanation_naming_only_verified_amounts_and_retrieved_ids_is_kept(self):
        _, offline = self.converse(self.offline, SCENARIOS[0])
        verified = offline[-1]
        product = verified.recommendation.products[0]
        text = (f"El {product.id} a {money(product.price)} deja el total en {money(verified.recommendation.total)}, "
                f"dentro de tus {money(verified.context.budget)} (GUIA-12).")
        _, turns = self.converse(self.make(FakeLLM(text=text)), SCENARIOS[0])
        self.assertIn(f"**Por qué combina:** {text}", turns[-1].response)
        self.assertNotIn("explanations_rejected", turns[-1].usage)

    def test_the_llm_fills_what_the_rules_miss(self):
        extraction = {"event": "night_wedding", "season": "summer", "jacket_size": 50, "budget": 250000}
        assistant = self.make(FakeLLM(extraction=extraction))
        state = assistant.new_state("U-2041")
        state, turn = assistant.run_turn(state, "Me invitaron a una boda nocturna en diciembre, uso el cincuenta, gasto 250 lucas")
        self.assertEqual(turn.context.sizes, {"jacket": 50})
        self.assertEqual(turn.decision, "recommend")

    def test_unspecified_wedding_time_stays_pending_after_size_and_budget(self):
        for extraction in ({"event": "other", "event_text": "un casamiento"}, {"event": "night_wedding"}):
            with self.subTest(extraction=extraction):
                assistant = self.make(FakeLLM(extraction=extraction))
                state = assistant.new_state(None)
                state, turn = assistant.run_turn(state, "Tengo un casamiento y necesito un saco")
                self.assertEqual(turn.decision, "clarify")
                self.assertIn("¿El casamiento es de día o de noche?", turn.response)
                self.assertIn("talle de saco", turn.response)
                state, turn = assistant.run_turn(state, "50 y quiero gatar maximo 800000")
                self.assertEqual((turn.decision, turn.missing, turn.tool_calls), ("clarify", ["event"], []))
                self.assertIn("¿El casamiento es de día o de noche?", turn.response)
                self.assertEqual((turn.context.sizes, turn.context.budget), ({"jacket": 50}, 800000))
                _, turn = assistant.run_turn(state, "de noche")
                self.assertEqual((turn.context.event, turn.decision), ("night_wedding", "recommend"))

    def test_a_saved_generic_wedding_can_be_clarified_as_daytime(self):
        assistant = self.make(FakeLLM(extraction={"event": "night_wedding"}))
        state = assistant.new_state(None)
        state["context"].event = "other"
        state["event_text"] = "un casamiento"
        state["context"].sizes = {"jacket": 50}
        state["context"].budget = 800000
        state, turn = assistant.run_turn(state, "¿Qué opciones hay?")
        self.assertEqual((turn.decision, turn.missing), ("clarify", ["event"]))
        state, turn = assistant.run_turn(state, "de día")
        self.assertEqual((turn.context.event, state["event_text"]), ("other", "casamiento de día"))

    def test_a_failing_llm_falls_back_to_rules_and_templates(self):
        assistant = self.make(FakeLLM(fail=True))
        state, turns = self.converse(assistant, SCENARIOS[0])
        self.assertEqual([t.decision for t in turns], EXPECTED_DECISIONS["success"])
        self.assertGreater(turns[-1].usage.get("llm_errors", 0), 0)
        self.assertIn("groq is down", state["details"]["llm_error"])

    def test_with_groq_unreachable_auto_answers_as_the_offline_assistant(self):
        """Not closed: like ``make``'s assistants, it shares the class's index folder."""
        from src.agent import OutfitAssistant

        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key"}), mock.patch("groq.Groq", GroqUnreachable):
            assistant = OutfitAssistant(settings=self.settings, mode="auto")
        _, turns = self.converse(assistant, SCENARIOS[0])
        _, offline = self.converse(self.offline, SCENARIOS[0])
        self.assertEqual([t.response for t in turns], [t.response for t in offline])
        self.assertEqual([t.usage.get("llm_errors", 0) for t in turns], [0] * len(turns))

    def test_a_timed_out_explanation_falls_back_to_the_template(self):
        """A Groq call that hits the timeout raises; the turn still recommends, with the offline wording."""
        import groq
        import httpx

        timeout = groq.APITimeoutError(request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions"))
        _, turns = self.converse(self.make(FakeLLM(generation_error=timeout)), SCENARIOS[0])
        _, offline = self.converse(self.offline, SCENARIOS[0])
        final = turns[-1]
        self.assertEqual(final.decision, "recommend")
        self.assertEqual(final.usage["llm_errors"], 1)
        self.assertEqual(final.response, offline[-1].response)

    def test_a_daily_rate_limit_answers_like_the_offline_assistant_without_retrying(self):
        """Groq out of daily tokens: one request per message read and per explanation, never retried nor slept.

        The reader's and the generator's sleeps are recorded instead of slept, so a regression
        that waits out the 13 minutes fails here at once rather than sleeping for real.
        """
        import groq
        import httpx

        text = ("Rate limit reached for model `qwen/qwen3.8-27b` on tokens per day (TPD): Limit 200000, Used 199412, "
                "Requested 1104. Please try again in 13m25.152s. Need more tokens?")
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        llm = FakeLLM(error=groq.RateLimitError(text, response=httpx.Response(429, request=request), body=None))
        assistant, sleeps = self.make(llm), []
        assistant.llm_reader._sleep = assistant.generator._sleep = sleeps.append
        _, turns = self.converse(assistant, SCENARIOS[0])
        _, offline = self.converse(self.offline, SCENARIOS[0])
        decisions = [t.decision for t in turns]
        self.assertEqual(decisions, EXPECTED_DECISIONS["success"])
        self.assertGreaterEqual(turns[-1].usage["llm_errors"], 1)
        self.assertEqual(turns[-1].response, offline[-1].response)
        self.assertEqual(sleeps, [])
        self.assertEqual(llm.calls, len(turns) + decisions.count("recommend"))

    def test_selected_outfit_stays_fixed_when_shopping_for_shirts_and_shoes(self):
        from src.agent import OutfitAssistant

        with tempfile.TemporaryDirectory() as folder:
            settings = replace(self.settings, data_dir=FULL, storage_dir=Path(folder))
            build_stock(settings)
            index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
            try:
                build_index(settings, index)
            finally:
                index.close()
            assistant = OutfitAssistant(settings=settings, mode="off")
            try:
                self.check_shirt_and_shoe_options(assistant)
            finally:
                assistant.retriever.index.close()
                assistant.stock_db.close()

    def check_shirt_and_shoe_options(self, assistant):
        state = assistant.new_state(None)
        for message in (
            "Casamiento de noche, quiero un saco talle 50, máximo 800000",
            "Vamos con el saco mezcla lino negro. ¿Qué pantalones combinan con ese saco?",
            "talle 42",
            "¿No tenés uno negro?",
            "Elijo pantalón de gabardina negro slim. ¿Qué camisas tenés blancas?",
            "talle M",
        ):
            state, turn = assistant.run_turn(state, message)
        self.assertEqual(turn.decision, "recommend")
        locked = {"jacket": "SAC-1003", "trousers": "PAN-4037"}
        self.assertEqual(state["locked_products"], locked)
        options = state["details"]["options"]
        self.assertEqual(len(options), 3)
        self.assertTrue(all([item["id"] for item in combo[:2]] == list(locked.values()) for combo in options))
        shirts = {combo[2]["id"] for combo in options}
        self.assertEqual(len(shirts), 3)
        self.assertTrue(all(assistant.stock_db.product(sku)["color_name"] == "blanco" for sku in shirts))
        shirt = options[1][2]["id"]
        state, turn = assistant.run_turn(state, "Elijo la opción 2. ¿Qué zapatos tenés?")
        self.assertEqual(turn.decision, "clarify")
        state, turn = assistant.run_turn(state, "42")
        self.assertEqual(turn.decision, "recommend")
        self.assertEqual(state["locked_products"], {**locked, "shirt": shirt})
        options = state["details"]["options"]
        self.assertTrue(all([item["id"] for item in combo[:3]] == [*locked.values(), shirt] for combo in options))
        self.assertEqual(len({combo[3]["id"] for combo in options}), 3)


class RepliesTest(unittest.TestCase):
    """The replies on their own: no storage, no model."""

    def test_a_rejected_color_is_named_as_rejected_not_as_none(self):
        item = Item(facts={"id": "SAC-0388", "type": "jacket", "name": "Saco azul", "color_name": "azul",
                           "season": "summer", "fits_occasion": True}, size=50, stock=3, price=198500)
        rejected = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50})
        text = replies.describe_violation("color", item, rejected)
        self.assertEqual(text, "es azul, un color que descartaste")
        reply = replies.recommendation([item], rejected, {}, "Combina.", [], excluded=(item, ["color"]))
        self.assertNotIn("None", reply)
        asked = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50}, color="verde")
        self.assertEqual(replies.describe_violation("color", item, asked), "es azul, no verde")


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class AdminLLMModeTest(unittest.TestCase):
    """The LLM mode saved from the admin page, with no GROQ_API_KEY: it can never stop the assistant from starting."""

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after every assistant has closed its files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.settings = offline_storage(Path(tmp.name))

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def start(self, **kwargs):
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings, **kwargs)
        self.addCleanup(assistant.close)
        return assistant

    def test_an_admin_on_that_cannot_run_starts_offline_and_says_why(self):
        SettingsStore(self.settings.storage_dir / "admin_settings.json").update("llm", {"mode": "on"})
        running = self.start().describe()
        self.assertEqual((running["llm"], running["llm_mode"]), ("offline", "on"))
        self.assertIn("GROQ_API_KEY", running["llm_unavailable"])

    def test_on_from_the_argument_or_the_environment_still_fails_at_startup(self):
        with self.assertRaises(LLMConfigurationError):
            self.start(mode="on")
        with mock.patch.dict(os.environ, {"AGENT_LLM": "on"}), self.assertRaises(LLMConfigurationError):
            self.start()

    def test_a_strict_reload_refuses_an_admin_on_and_applies_nothing(self):
        assistant = self.start()
        before, question = assistant.describe(), replies.clarify(["event"], wedding_pending=True)
        assistant.admin.update("replies", {"wedding_time": "¿De día o de noche?"})
        assistant.admin.update("llm", {"mode": "on"})
        with self.assertRaises(LLMConfigurationError):
            assistant.reload(strict_llm=True)
        after = assistant.describe()
        self.assertEqual([after[k] for k in ("llm", "llm_mode", "llm_unavailable")],
                         [before[k] for k in ("llm", "llm_mode", "llm_unavailable")])
        self.assertEqual(replies.clarify(["event"], wedding_pending=True), question)

    def test_a_catalog_rebuild_that_fails_on_the_llm_keeps_the_stock_base_open(self):
        assistant = self.start()
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "AGENT_LLM": "on"}), \
                mock.patch("groq.Groq", GroqUnreachable), \
                mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                           lambda _, texts: constant_embedding(texts)), \
                self.assertRaises(LLMConfigurationError):
            assistant.reload(rebuild=True)
        self.assertEqual(assistant.stock_db.describe()["products"], 17)

    def test_the_started_client_waits_at_most_groq_timeout(self):
        """The app's start path (admin settings, then build_llm) carries GROQ_TIMEOUT to the Groq SDK client."""
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_TIMEOUT": "12.5"}), \
                mock.patch("src.rag.generator.check_model_available"):
            assistant = self.start()
        self.assertEqual(assistant.llm.client._client.timeout, 12.5)


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class DescribeTest(unittest.TestCase):
    """What ``describe()`` records about the prompts and the admin settings a run used."""

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after every assistant has closed its files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.settings = offline_storage(Path(tmp.name))

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def start(self, mode: str | None = "off"):
        """An assistant on the test storage; ``mode=None`` lets ``AGENT_LLM`` or the admin page decide the mode."""
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings, mode=mode)
        self.addCleanup(assistant.close)
        return assistant

    def save_llm_mode(self, mode: str) -> None:
        SettingsStore(self.settings.storage_dir / "admin_settings.json").update("llm", {"mode": mode})

    def test_a_saved_llm_mode_that_does_not_run_is_not_an_override(self):
        """``run.py --seed`` saves the page's mode; a benchmark with ``AGENT_LLM=off`` never runs it."""
        self.save_llm_mode("on")
        self.assertEqual(self.start().describe()["admin_overrides"], [])
        with mock.patch.dict(os.environ, {"AGENT_LLM": "off"}):
            running = self.start(mode=None).describe()
        self.assertEqual((running["llm_mode"], running["admin_overrides"]), ("off", []))

    def test_a_saved_llm_mode_that_runs_is_an_override(self):
        self.save_llm_mode("off")
        running = self.start(mode=None).describe()
        self.assertEqual((running["llm_mode"], running["admin_overrides"]), ("off", ["llm"]))

    def running_with_prompts(self, **prompts) -> dict:
        """``describe()`` after saving ``prompts`` from the admin page and reloading."""
        assistant = self.start()
        assistant.admin.update("prompts", prompts)
        assistant.reload()
        return assistant.describe()

    def repo_hash(self) -> str:
        assistant = self.start()
        running = assistant.describe()
        assistant.close()
        return running["prompt_hash"]

    def test_the_repo_prompts_give_the_same_hash_on_every_start(self):
        first = self.start()
        running = first.describe()
        first.close()
        again = self.start().describe()
        self.assertRegex(running["prompt_hash"], r"^[0-9a-f]{12}$")
        self.assertEqual(again["prompt_hash"], running["prompt_hash"])
        self.assertEqual(running["prompt_version"], "rag-v1")
        self.assertEqual(running["admin_overrides"], [])

    def test_a_different_answer_prompt_changes_the_hash_and_the_version(self):
        repo = self.repo_hash()
        running = self.running_with_prompts(answer_system="Answer in one word.")
        self.assertNotEqual(running["prompt_hash"], repo)
        self.assertEqual(running["prompt_version"], "rag-v1+custom")
        self.assertEqual(running["admin_overrides"], ["prompts"])

    def test_a_different_extraction_prompt_changes_the_hash(self):
        repo = self.repo_hash()
        answer = self.running_with_prompts(answer_system="Answer in one word.")["prompt_hash"]
        extraction = admin_settings.defaults()["prompts"]["extraction"] + "\nBe terse."
        running = self.running_with_prompts(answer_system=admin_settings.defaults()["prompts"]["answer_system"],
                                            extraction=extraction)
        self.assertNotIn(running["prompt_hash"], {repo, answer})
        self.assertEqual(running["prompt_version"], "rag-v1+custom")

    def test_saving_the_prompts_untouched_does_not_mark_the_run(self):
        repo = self.repo_hash()
        assistant = self.start()
        assistant.admin.update("prompts", admin_settings.defaults()["prompts"])
        assistant.reload()
        running = assistant.describe()
        self.assertEqual(running["prompt_hash"], repo)
        self.assertEqual(running["prompt_version"], "rag-v1")
        self.assertEqual(running["admin_overrides"], [])
        self.assertEqual(assistant.admin.changed_sections(), ["prompts"])


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class GroqUnreachableTest(unittest.TestCase):
    """A GROQ_API_KEY that cannot be used at startup: auto runs offline and says why; on still refuses to start."""

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after every assistant has closed its files."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "AGENT_LLM": ""}))
        self.settings = offline_storage(Path(tmp.name))

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def start(self, **kwargs):
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings, **kwargs)
        self.addCleanup(assistant.close)
        return assistant

    def test_auto_starts_offline_and_says_why_when_groq_cannot_be_used(self):
        for fake, cause in ((GroqUnreachable, "APIConnectionError"), (GroqRejectsKey, "AuthenticationError")):
            with self.subTest(cause), mock.patch("groq.Groq", fake):
                running = self.start(mode="auto").describe()
                self.assertEqual((running["llm"], running["llm_mode"]), ("offline", "auto"))
                self.assertIn(cause, running["llm_unavailable"])

    def test_on_from_the_argument_or_the_environment_still_fails_at_startup(self):
        with mock.patch("groq.Groq", GroqUnreachable):
            with self.assertRaises(LLMConfigurationError):
                self.start(mode="on")
            with mock.patch.dict(os.environ, {"AGENT_LLM": "on"}), self.assertRaises(LLMConfigurationError):
                self.start()

    def test_a_settings_reload_while_groq_is_unreachable_applies_them_offline(self):
        with mock.patch.dict(os.environ, {"GROQ_API_KEY": ""}):
            assistant = self.start(mode="auto")
        assistant.admin.update("llm", {"temperature": 0.4})
        with mock.patch("groq.Groq", GroqUnreachable):
            assistant.reload()
        running = assistant.describe()
        self.assertEqual((running["llm"], running["temperature"]), ("offline", 0.4))
        self.assertIn("APIConnectionError", running["llm_unavailable"])

    def test_a_reload_once_groq_is_back_uses_the_llm_again(self):
        with mock.patch("groq.Groq", GroqUnreachable):
            assistant = self.start(mode="auto")
        with mock.patch("src.rag.generator.check_model_available"):
            assistant.reload()
        running = assistant.describe()
        self.assertEqual((running["llm"], running["llm_unavailable"]), ("groq", None))

    def test_auto_starts_offline_whatever_building_the_client_raises(self):
        with mock.patch("src.rag.generator.check_model_available"), \
                mock.patch("langchain_groq.ChatGroq", side_effect=ValueError("unsupported option")):
            running = self.start(mode="auto").describe()
        self.assertEqual(running["llm"], "offline")
        self.assertIn("ValueError: unsupported option", running["llm_unavailable"])

    def test_on_still_raises_whatever_building_the_client_raises(self):
        with mock.patch("src.rag.generator.check_model_available"), \
                mock.patch("langchain_groq.ChatGroq", side_effect=ValueError("unsupported option")), \
                self.assertRaises(ValueError):
            self.start(mode="on")


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class StartOnUnbuiltIndexTest(unittest.TestCase):
    """The state a failed build leaves: the assistant refuses to start instead of answering no_evidence to everything."""

    def test_an_index_left_by_a_failed_build_stops_the_start(self):
        from src.agent import OutfitAssistant

        with tempfile.TemporaryDirectory() as tmp:
            settings = failed_build_storage(Path(tmp))
            with self.assertRaises(IndexNotBuiltError) as raised:
                OutfitAssistant(settings=settings, mode="off")
        self.assertIn("python -m src.infra.build", str(raised.exception))


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class FailedRebuildTest(unittest.TestCase):
    """A catalog rebuild that raises: the error reaches the caller and the stock base stays open for the chat."""

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after the assistant has closed its files."""
        from src.agent import OutfitAssistant

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.data = seed_copy(Path(tmp.name) / "data")
        self.assistant = OutfitAssistant(settings=offline_storage(Path(tmp.name) / "storage", data_dir=self.data))
        self.addCleanup(self.assistant.close)

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def test_a_catalog_the_stock_base_rejects_leaves_the_previous_base_open(self):
        catalog = json.loads((self.data / "catalog.json").read_text(encoding="utf-8"))
        catalog["jackets"][0]["name"] = None
        (self.data / "catalog.json").write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(sqlite3.IntegrityError):
            self.assistant.reload(rebuild=True)
        self.assertEqual(self.assistant.stock_db.describe()["products"], 17)

    def test_an_index_rebuild_that_fails_leaves_the_stock_base_open(self):
        with mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                        lambda _, texts: model_download_fails(texts)), self.assertRaises(OSError):
            self.assistant.reload(rebuild=True)
        self.assertEqual(self.assistant.stock_db.describe()["products"], 17)

    def test_a_failed_rebuild_clears_the_rebuild_flag(self):
        with mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                        lambda _, texts: model_download_fails(texts)), self.assertRaises(OSError):
            self.assistant.reload(rebuild=True)
        self.assertFalse(self.assistant.rebuilding)
        self.assertEqual(self.assistant.stock_counts, {"products": 17, "stock_rows": 53})


def edit_json(path: Path, change) -> None:
    """Apply ``change`` to the JSON document at ``path`` and write it back, as an edit of ``data/`` would."""
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class StartOnAnotherDatasetTest(unittest.TestCase):
    """A storage that does not match DATA_DIR stops the start and names both folders (issue #31)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))

    def start(self, settings):
        """Start the assistant; close it if it starts, so the folder can be removed."""
        from src.agent import OutfitAssistant

        OutfitAssistant(settings=settings, mode="off").close()

    def test_a_storage_built_from_the_full_catalog_stops_a_start_on_the_seed(self):
        settings = offline_storage(self.folder, data_dir=FULL)
        with self.assertRaises(StorageMismatchError) as raised:
            self.start(replace(settings, data_dir=SEED))
        self.assertIn("'data/full'", str(raised.exception))
        self.assertIn("'data'", str(raised.exception))

    def test_a_stock_base_and_an_index_from_different_catalogs_stop_the_start(self):
        """Not an UnknownProductError in the middle of a turn: the start names the index built from the other catalog."""
        seed = replace(offline_storage(self.folder, data_dir=FULL), data_dir=SEED)
        build_stock(seed)
        with self.assertRaises(StorageMismatchError) as raised:
            self.start(seed)
        self.assertIn("RAG index", str(raised.exception))
        self.assertNotIn("stock base", str(raised.exception))

    def test_a_data_file_edited_without_rebuilding_stops_the_start(self):
        settings = offline_storage(self.folder / "storage", data_dir=seed_copy(self.folder / "data"))
        edit_json(settings.data_dir / "guides.json", lambda guides: guides["guides"][0].update(
            text=guides["guides"][0]["text"] + " Otra frase."))
        with self.assertRaises(StorageMismatchError) as raised:
            self.start(settings)
        self.assertIn("guides.json", str(raised.exception))

    def test_a_storage_without_a_manifest_stops_the_start(self):
        settings = offline_storage(self.folder)
        (settings.storage_dir / "manifest.json").unlink()
        with self.assertRaises(StorageMismatchError) as raised:
            self.start(settings)
        self.assertIn("manifest.json", str(raised.exception))


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class SheetsPerGarmentTest(unittest.TestCase):
    """A larger catalog gets more sheets per garment unless the admin page set that number (issue #40)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.settings = offline_storage(Path(tmp.name), data_dir=FULL)
        self.store = SettingsStore(self.settings.storage_dir / "admin_settings.json")

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def sheets(self) -> int:
        from src.agent import OutfitAssistant

        assistant = OutfitAssistant(settings=self.settings, mode="off")
        self.addCleanup(assistant.close)
        return assistant.retriever.sheets_per_garment

    def test_saving_the_retrieval_section_untouched_keeps_the_sheets_scaled(self):
        scaled = self.sheets()
        self.assertGreater(scaled, admin_settings.defaults()["retrieval"]["sheets_per_garment"])
        self.store.update("retrieval", admin_settings.defaults()["retrieval"])
        self.assertEqual(self.sheets(), scaled)

    def test_saving_another_retrieval_setting_keeps_the_sheets_scaled(self):
        scaled = self.sheets()
        self.store.update("retrieval", {"evidence_threshold": 0.3})
        self.assertEqual(self.sheets(), scaled)

    def test_a_saved_sheet_count_is_used_as_is(self):
        self.store.update("retrieval", {"sheets_per_garment": 3})
        self.assertEqual(self.sheets(), 3)


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class RebuiltStorageTest(unittest.TestCase):
    """A running assistant on a copy of the seed. The embedder is the constant one, so nothing loads the model."""

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after the assistant has closed its files."""
        from src.agent import OutfitAssistant

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.enterContext(mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                                     lambda _, texts: constant_embedding(texts)))
        self.data = seed_copy(Path(tmp.name) / "data")
        self.settings = offline_storage(Path(tmp.name) / "storage", data_dir=self.data)
        self.assistant = OutfitAssistant(settings=self.settings, mode="off")
        self.addCleanup(self.assistant.close)

    def tearDown(self):
        admin_settings.apply(admin_settings.defaults())

    def test_a_turn_records_the_evidence_threshold_it_was_judged_by(self):
        self.assistant.admin.update("retrieval", {"evidence_threshold": 0.3})
        self.assistant.reload()
        state, _ = self.assistant.run_turn(self.assistant.new_state("U-2041"), MESSAGE)
        self.assertEqual(state["details"]["evidence_threshold"], 0.3)

    def test_a_catalog_save_leaves_a_storage_the_next_start_accepts(self):
        """The admin's catalog save writes data/ and calls reload(rebuild=True)."""
        from src.agent import OutfitAssistant

        edit_json(self.data / "catalog.json", lambda catalog: catalog["jackets"][0].update(
            price=catalog["jackets"][0]["price"] + 1000))
        self.assistant.reload(rebuild=True)
        self.assertEqual(manifest.differences(self.settings), [])
        _, turn = self.assistant.run_turn(self.assistant.new_state("U-2041"), MESSAGE)
        self.assertIn("stock", [stage.name for stage in turn.stages])
        OutfitAssistant(settings=self.settings, mode="off").close()

    def test_the_stock_counts_stay_readable_while_a_rebuild_has_the_base_closed(self):
        """What /health serves during a catalog rebuild, read while the stock base is closed (issue #45)."""
        seen = []

        def look_then_build_index(settings, index):
            with self.assertRaises(sqlite3.ProgrammingError):
                self.assistant.stock_db.describe()
            seen.append((self.assistant.stock_counts, self.assistant.rebuilding))
            build_index(settings, index)

        with mock.patch("src.infra.build.build_index", look_then_build_index):
            self.assistant.reload(rebuild=True)
        self.assertEqual(seen, [({"products": 17, "stock_rows": 53}, True)])
        self.assertFalse(self.assistant.rebuilding)

    def test_the_stock_counts_follow_the_rebuilt_catalog(self):
        edit_json(self.data / "catalog.json", lambda catalog: catalog["jackets"].append({
            "id": "SAC-0999", "type": "jacket", "name": "Saco lino negro", "color": "#111111", "color_name": "negro",
            "price": 199000, "stock": {"50": 2}, "occasions": ["night_wedding"], "season": "summer",
            "description": "Saco de lino negro, liviano y formal, para casamiento de noche."}))
        self.assistant.reload(rebuild=True)
        self.assertEqual(self.assistant.stock_counts, {"products": 18, "stock_rows": 54})

    def test_a_sheet_the_stock_base_lacks_names_the_mismatch_and_the_rebuild(self):
        """The base is rebuilt without jackets under the running assistant, as a build from other data would leave it."""
        self.assistant.stock_db.close()
        build_stock_db(self.settings.stock_db_path,
                       [product for product in seed_data.load_products(self.data) if product["type"] != "jacket"])
        self.assistant.reload()
        with self.assertRaises(StorageMismatchError) as raised:
            self.assistant.run_turn(self.assistant.new_state("U-2041"), MESSAGE)
        self.assertIn("python -m src.infra.build", str(raised.exception))


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class SoldOutSizeOffersTest(unittest.TestCase):
    """Five jackets fit everything but the user's size: the reply offers four, and only they are checked (issue #33).

    SAC-0748 is made to fit a night wedding and loses its size 54. Every sheet ties under the constant
    embedder, so twenty per garment bring all the jackets.
    """

    def setUp(self):
        """The folder's cleanup is registered first, so it runs last: after the assistant has closed its files."""
        from src.agent import OutfitAssistant

        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        self.enterContext(mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                                     lambda _, texts: constant_embedding(texts)))
        data = seed_copy(Path(tmp.name) / "data")
        edit_json(data / "catalog.json", self.fit_a_fifth_jacket)
        self.assistant = OutfitAssistant(settings=offline_storage(Path(tmp.name) / "storage", data_dir=data),
                                         mode="off")
        self.addCleanup(self.assistant.close)
        self.assistant.retriever.sheets_per_garment = 20

    @staticmethod
    def fit_a_fifth_jacket(catalog: dict) -> None:
        jacket = next(j for j in catalog["jackets"] if j["id"] == "SAC-0748")
        jacket["stock"].pop("54")
        jacket["occasions"] = ["night_wedding"]

    def test_only_the_products_offered_are_checked_in_other_sizes(self):
        state = self.assistant.new_state(None)
        _, turn = self.assistant.run_turn(state, "Casamiento de noche en verano, saco talle 54, hasta $280.000")
        offered = [(sku, size)
                   for sku, sizes in re.findall(r"([A-Z]{2,}-\d+) \([^)]*\) en talle ([\w, ]+)", turn.response)
                   for size in sizes.split(", ")]
        self.assertEqual(len({sku for sku, _ in offered}), 4)
        other_sizes = [(c.arguments["sku"], str(c.arguments["size"])) for c in turn.tool_calls
                       if str(c.arguments["size"]) != "54"]
        self.assertEqual(sorted(other_sizes), sorted(offered))


TWO_JACKETS_REQUEST = "Casamiento de noche en enero. Busco un saco talle 50 para mi pantalón negro, hasta $250.000."
"""A first message the seed answers with two options (SAC-0388, SAC-0451 under the constant embedder)."""


@unittest.skipIf(langgraph is None, "langgraph, chromadb or sentence-transformers is not installed")
class OptionChoiceAfterAskChangeTest(unittest.TestCase):
    """«Elijo la opción N» picks among the options the last recommendation showed (issue #43, G14).

    The seed under the constant embedder: every sheet ties, so twenty per garment bring all the jackets.
    """

    @classmethod
    def setUpClass(cls):
        from src.agent import OutfitAssistant

        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.enterClassContext(mock.patch.dict(os.environ, {"GROQ_API_KEY": "", "AGENT_LLM": ""}))
        cls.enterClassContext(mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                                         lambda _, texts: constant_embedding(texts)))
        cls.assistant = OutfitAssistant(settings=offline_storage(Path(tmp.name) / "storage"), mode="off")
        cls.addClassCleanup(cls.assistant.close)
        cls.assistant.retriever.sheets_per_garment = 20

    def test_an_option_number_after_an_ask_change_fixes_nothing(self):
        state, turn = self.assistant.run_turn(self.assistant.new_state(None), TWO_JACKETS_REQUEST)
        self.assertEqual(turn.decision, "recommend")
        self.assertGreaterEqual(len(state["last_options"]), 2)
        state, turn = self.assistant.run_turn(state, "¿Y si bajo el presupuesto a $150.000?")
        self.assertEqual(turn.decision, "ask_change")
        state, turn = self.assistant.run_turn(state, "elijo la opción 2")
        self.assertEqual((turn.decision, state["locked_products"]), ("ask_change", {}))
        state, turn = self.assistant.run_turn(state, "Subo a $200.000")
        self.assertEqual((turn.decision, state["locked_products"]), ("recommend", {}))
        self.assertNotIn("Mantengo tu selección", turn.response)

    def test_naming_a_sku_the_ask_change_listed_fixes_it(self):
        state, turn = self.assistant.run_turn(self.assistant.new_state(None), TWO_JACKETS_REQUEST)
        self.assertEqual(turn.decision, "recommend")
        state, turn = self.assistant.run_turn(state, "¿Y si bajo el presupuesto a $150.000?")
        self.assertEqual(turn.decision, "ask_change")
        state, _ = self.assistant.run_turn(state, "Me quedo con el SAC-0451")
        self.assertEqual(state["locked_products"], {"jacket": "SAC-0451"})
        state, turn = self.assistant.run_turn(state, "Subo a $200.000")
        self.assertEqual(turn.decision, "recommend")
        self.assertIn("Mantengo tu selección", turn.response)

    def test_a_clarify_between_the_recommendation_and_the_choice_keeps_the_options(self):
        state, _ = self.assistant.run_turn(self.assistant.new_state(None), TWO_JACKETS_REQUEST)
        second = state["last_options"][1][0]["id"]
        state, turn = self.assistant.run_turn(state, "Agregame una camisa")
        self.assertEqual(turn.decision, "clarify")
        state, _ = self.assistant.run_turn(state, "elijo la opción 2")
        self.assertEqual(state["locked_products"], {"jacket": second})

    def test_a_garment_in_focus_keeps_the_rest_of_the_outfit_after_an_ask_change(self):
        state, _ = self.assistant.run_turn(self.assistant.new_state(None),
                                           "Casamiento de noche en enero, saco talle 50 y camisa M, hasta $400.000")
        jacket = state["last_options"][0][0]["id"]
        state, turn = self.assistant.run_turn(state, "¿Tenés otra camisa en talle XS?")
        self.assertEqual(turn.decision, "ask_change")
        state, turn = self.assistant.run_turn(state, "talle M")
        self.assertEqual(turn.decision, "recommend")
        self.assertEqual({combo[0]["id"] for combo in state["details"]["options"]}, {jacket})


if __name__ == "__main__":
    unittest.main()
