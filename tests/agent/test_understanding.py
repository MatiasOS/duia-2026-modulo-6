"""understand_request: the rules, the validation of the LLM reading and the accumulated context."""
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from pydantic import ValidationError

from eval.contract import RequestContext, Turn
from src.agent import rules
from src.agent.ranking import requested_types
from src.agent.understanding import (EXTRACTION_PROMPT, LLMReader, Understanding, _schema, apply, combine, understand,
                                     validate)
from src.rag.retriever import build_query

try:
    import langgraph  # noqa: F401
except ImportError:  # pragma: no cover
    langgraph = None

NIGHT_WEDDING = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50}, budget=280000)
"""What a first message like "casamiento de noche en enero, talle 50, hasta $280.000" leaves understood."""
OWNS_A_SHIRT = "Casamiento de noche en enero, saco talle 50, ya tengo una camisa blanca"
OWNS_TROUSERS_AND_SHOES = "Casamiento de noche, saco 50 para mi pantalón negro y mis zapatos marrones"


ASKS_FOR_A_SHIRT = "Casamiento de noche en enero, saco talle 50 y camisa M, hasta $300.000"
ASKS_FOR_TROUSERS = "Casamiento de noche en enero, busco saco talle 50 y pantalón talle 44, hasta $400.000"
ASKS_FOR_SHOES = "Casamiento de noche en enero, busco saco talle 50 y zapatos, calzo 42, hasta $400.000"


def follow(previous: Understanding, message: str, llm_reader=None) -> Understanding:
    """The next turn, carrying everything ``understand`` returned for the last one."""
    return understand(message, previous.context, previous.own_descriptions, previous.event_text,
                      previous.wedding_pending, excluded_colors=previous.excluded_colors,
                      optional_shirt=previous.optional_shirt, wants_shirt=previous.wants_shirt,
                      wanted=previous.wanted, llm_reader=llm_reader)


class FixedReader:
    """Stands in for ``LLMReader``: the same reading for any message, as a model that repeats its prompt would."""

    def __init__(self, **slots):
        self.slots = slots

    def read(self, message, context, last_reply=""):
        return rules.Reading(**self.slots), {}


class RulesTest(unittest.TestCase):
    def test_a_night_wedding_in_january_is_summer(self):
        reading = rules.read("Tengo un casamiento a la noche en enero. Busco un saco que combine con mi pantalón negro de vestir.")
        self.assertEqual((reading.event, reading.season), ("night_wedding", "summer"))
        self.assertEqual(reading.own_garments, {"trousers": "pantalón negro de vestir"})

    def test_sizes_budget_and_shirt(self):
        reading = rules.read("Talle 50. Hasta $280.000, y si alcanza una camisa M.")
        self.assertEqual(reading.sizes, {"jacket": 50, "shirt": "M"})
        self.assertEqual(reading.budget, 280000)

    def test_a_request_asks_for_the_shirt_and_a_mention_only_names_it(self):
        for message in ("Mejor sumame una camisa", "Sumá una camisa", "Agregame una camisa", "busco saco y camisa",
                        "saco talle 50 y camisa", "Quiero también una camisa", "y si alcanza una camisa"):
            with self.subTest(message=message):
                self.assertIs(rules.read(message).wants_shirt, True)
        for message in ("¿Qué saco va con la camisa blanca?", "La camisa que tengo es blanca",
                        "La camisa blanca que tengo es talle M", "Busco un saco para la camisa blanca",
                        "tengo una camisa blanca", "No quiero cambiar la camisa blanca"):
            with self.subTest(message=message):
                self.assertIsNone(rules.read(message).wants_shirt)

    def test_a_list_item_a_stock_question_or_a_polite_request_asks_for_the_shirt(self):
        for message in ("Casamiento de noche, saco talle 50, camisa, hasta $300.000", "¿Tenés camisas?",
                        "¿Hay camisas?", "Mostrame una camisa", "Dame una camisa blanca", "Quisiera una camisa",
                        "Me gustaría una camisa", "Una camisa también", "Sí, una camisa"):
            with self.subTest(message=message):
                self.assertIs(rules.read(message).wants_shirt, True)
        for message in ("mostrame qué saco va con la camisa", "¿Qué saco va con la camisa blanca?",
                        "Casamiento de noche, saco 50 con camisa, hasta $300.000"):
            with self.subTest(message=message):
                self.assertIsNone(rules.read(message).wants_shirt)

    def test_a_polite_verb_asks_only_for_the_garment_right_after_it(self):
        self.assertEqual(rules.read("Me gustaría un saco").wants, {"jacket": True})
        for message, wants in (
                ("Quisiera un saco talle 50 para un casamiento, tengo pantalón negro y zapatos marrones",
                 {"jacket": True}),
                ("Me gustaría un saco para un casamiento, tengo pantalón negro y zapatos marrones", {"jacket": True}),
                ("Dame una mano, tengo pantalón negro y zapatos marrones", {})):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual(reading.wants, wants)
                self.assertEqual(reading.own_garments, {"trousers": "pantalón negro", "shoes": "zapatos marrones"})

    def test_a_negated_purchase_verb_asks_for_nothing(self):
        for message, garment in (("No necesito comprar zapatos", "shoes"), ("No quiero comprar un pantalón", "trousers")):
            with self.subTest(message=message):
                self.assertNotIn(garment, rules.read(message).wants)

    def test_a_negated_request_for_another_one_asks_for_nothing(self):
        self.assertIsNone(rules.read("No quiero otra camisa").wants_shirt)
        self.assertIsNone(rules.read("no me muestres otras camisas").wants_shirt)
        self.assertIsNone(rules.read("No me cambies la camisa").wants_shirt)
        for message, garment in (("No quiero otro pantalón", "trousers"), ("No necesito otros zapatos", "shoes")):
            with self.subTest(message=message):
                self.assertNotIn(garment, rules.read(message).wants)

    def test_a_no_that_is_not_the_verbs_still_asks(self):
        self.assertEqual(rules.option_focus("no gracias cambiame la camisa"), "shirt")
        self.assertEqual(rules.option_focus("no mejor cambiame el saco"), "jacket")
        self.assertIs(rules.read("no gracias busco una camisa").wants_shirt, True)
        for message in ("¿Tenés otra camisa?", "Cambiame la camisa por una blanca", "mostrame otras camisas",
                        "quiero cambiar la camisa", "no cambies el saco, cambiame la camisa"):
            with self.subTest(message=message):
                self.assertEqual(rules.option_focus(message), "shirt")

    def test_money_in_words(self):
        self.assertEqual(rules.read("puedo subir hasta 140 mil").budget, 140000)
        self.assertEqual(rules.read("presupuesto 300k").budget, 300000)
        self.assertIsNone(rules.read("talle 50").budget)

    def test_a_rejected_color_is_not_a_request(self):
        reading = rules.read("Prefiero que el saco no sea azul. ¿Hay algo en verde oscuro?")
        self.assertEqual(reading.color, "verde")
        self.assertIsNone(rules.read("Prefiero que el saco no sea azul.").color)

    def test_an_event_the_catalog_does_not_model_keeps_the_users_words(self):
        """An event the catalog does not model keeps the user's words.

        The season stays unset: a beach is not a season.
        """
        reading = rules.read("Busco un saco talle 50 para una gala de disfraces espacial en la playa.")
        self.assertEqual(reading.event, "other")
        self.assertEqual(reading.event_text, "gala de disfraces espacial en la playa")
        self.assertIsNone(reading.season)

    def test_a_wedding_without_time_of_day_is_not_guessed(self):
        reading = rules.read("Tengo una boda el sábado")
        self.assertIsNone(reading.event)
        self.assertTrue(reading.wedding_without_time)

    def test_a_daytime_needs_a_time_of_day_phrase(self):
        for message in ("Casamiento a la mañana", "Boda al mediodía", "El civil es por la tarde", "Casamiento de día",
                        "Casamiento en la tarde", "Boda durante la tarde"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual((reading.event, reading.time_of_day), ("other", "day"))
                self.assertEqual(rules.occasion_of(reading.event_text), "day_wedding")
        for message in ("El casamiento es mañana, apurate", "El casamiento es el día 20", "La boda es pasado mañana",
                        "¿Llega para el casamiento de mañana?"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual((reading.event, reading.wedding_without_time, reading.time_of_day), (None, True, None))
        self.assertIsNone(rules.read("Perdón, llego tarde").time_of_day)
        self.assertIsNone(rules.occasion_of("casamiento es mañana, apurate"))

    def test_a_bare_time_word_answers_the_wedding_question(self):
        for answer in ("Día", "de día", "Tarde.", "Es de mañana", "Día, en enero", "Día. Talle 50, hasta 300 mil",
                       "En la tarde"):
            with self.subTest(answer=answer):
                self.assertEqual(rules.read(answer).time_of_day, "day")
        for answer in ("Es mañana", "Es tarde"):
            with self.subTest(answer=answer):
                self.assertIsNone(rules.read(answer).time_of_day)

    def test_shoes_in_parentheses(self):
        reading = rules.read("Estos son los zapatos (Oxford negros, formales).")
        self.assertEqual(reading.own_garments, {"shoes": "zapatos Oxford negros"})

    def test_rejected_colors_optional_shirt_and_another_option(self):
        self.assertEqual(rules.read("Prefiero que el saco no sea azul").excluded_colors, ["azul"])
        self.assertEqual(rules.read("nada gris ni beige").excluded_colors, ["gris", "beige"])
        self.assertTrue(rules.read("y si alcanza una camisa M").optional_shirt)
        self.assertTrue(rules.read("¿Me mostrás otra opción?").alternative)
        self.assertFalse(rules.read("Talle 50").alternative)

    def test_a_letter_size_is_always_the_shirts(self):
        self.assertEqual(rules.read("talle M").sizes, {"shirt": "M"})
        self.assertEqual(rules.read("talle 50 y talle xxl").sizes, {"jacket": 50, "shirt": "XXL"})

    def test_a_short_answer_is_read_against_the_pending_question(self):
        """A short answer is read against the pending question.

        This is what Codex's version missed: "m" after "¿qué talle de camisa usás?". Without a
        pending question, "m" means nothing.
        """
        for answer, expected in (("m", "M"), ("talle m", "M"), ("M.", "M"), ("la camisa xs", "XS"),
                                 ("mediana", "M"), ("doble xl", "XXL"), ("2xl", "XXL"), ("extra chico", "XS")):
            with self.subTest(answer=answer):
                self.assertEqual(rules.read_answer(answer, ["shirt_size"]).sizes, {"shirt": expected})
        self.assertEqual(rules.read_answer("52", ["jacket_size"]).sizes, {"jacket": 52})
        self.assertEqual(rules.read_answer("50 y maximo 1000000", ["jacket_size", "budget"]).sizes, {"jacket": 50})
        self.assertEqual(rules.read_answer("250 mil", ["budget"]).budget, 250000)
        self.assertEqual(rules.read_answer("m", []).sizes, {})

    def test_a_size_and_an_amount_answer_both_pending_questions(self):
        """A reply to «¿qué talle de saco usás y cuánto querés gastar?» (issue #43, G11)."""
        both = ["jacket_size", "budget"]
        for answer, pending, sizes, budget in (
                ("50 y 300 mil", both, {"jacket": 50}, 300000),
                ("50 y 300k", both, {"jacket": 50}, 300000),
                ("50 y 300.000", both, {"jacket": 50}, 300000),
                ("50, 300 mil", both, {"jacket": 50}, 300000),
                ("300 mil y 50", both, {"jacket": 50}, 300000),
                ("50 y 1000000", both, {"jacket": 50}, 1000000),
                ("50 y 44 y 300 mil", ["jacket_size", "trousers_size", "budget"],
                 {"jacket": 50, "trousers": 44}, 300000)):
            with self.subTest(answer=answer):
                reading = rules.read_answer(answer, pending)
                self.assertEqual((reading.sizes, reading.budget), (sizes, budget))

    def test_skus_dates_and_long_numbers_are_not_a_budget(self):
        """Pending questions read every message: a SKU, a year or a phone-like number is no budget (issue #43, G11)."""
        full = ["event", "jacket_size", "budget"]
        for message, pending, sizes in (
                ("Dale, me quedo con el SAC-1005", ["budget"], {}),
                ("Casamiento de noche el 12/12/2026, talle 50", full, {"jacket": 50}),
                ("Casamiento de noche en diciembre de 2026, saco talle 50", full, {"jacket": 50}),
                ("50 y 1155667788", ["jacket_size", "budget"], None)):
            with self.subTest(message=message):
                result = understand(message, RequestContext(), {}, "", False, pending=pending)
                self.assertIsNone(result.context.budget)
                if sizes is not None:
                    self.assertEqual(result.context.sizes, sizes)

    def test_a_size_alone_or_an_amount_alone_answers_only_its_question(self):
        both = ["jacket_size", "budget"]
        for answer, sizes, budget in (("50", {"jacket": 50}, None), ("300 mil", {}, 300000), ("50 mil", {}, 50000)):
            with self.subTest(answer=answer):
                reading = rules.read_answer(answer, both)
                self.assertEqual((reading.sizes, reading.budget), (sizes, budget))

    def test_wanting_or_dropping_a_shirt(self):
        self.assertTrue(rules.read("busco saco y camisa").wants_shirt)
        self.assertFalse(rules.read("mejor sin camisa").wants_shirt)
        self.assertIsNone(rules.read("tengo una camisa blanca").wants_shirt)


class ValidationTest(unittest.TestCase):
    def test_a_month_word_with_a_parenthesis_keeps_its_season(self):
        with mock.patch.object(rules, "SEASON_MONTHS", {"ene(ro": "summer"}):
            u = understand("Una boda en ene(ro", RequestContext(), {}, "", False)
        self.assertEqual(u.context.season, "summer")

    def test_a_season_the_message_does_not_name_is_dropped(self):
        inferred = rules.Reading(event="other", event_text="fiesta en la playa", season="summer")
        self.assertIsNone(validate(inferred, "una fiesta en la playa").season)
        self.assertEqual(validate(inferred, "una fiesta en la playa en febrero").season, "summer")

    def test_values_outside_the_vocabularies_are_dropped(self):
        reading = rules.Reading(sizes={"jacket": 7, "shirt": "medium"}, color="fucsia", budget=12, event="party")
        clean = validate(reading, "")
        self.assertEqual((clean.sizes, clean.color, clean.budget, clean.event), ({}, None, None, None))

    def test_a_color_is_mapped_to_the_catalog_name(self):
        self.assertEqual(validate(rules.Reading(color="Verde oscuro"), "un saco verde oscuro").color, "verde")

    def test_a_slot_the_message_does_not_say_is_dropped(self):
        echo = rules.Reading(sizes={"shirt": "M"}, budget=280000, color="azul", event="other",
                             event_text="cumpleaños", own_garments={"shoes": "zapatos marrones"})
        clean = validate(echo, "dale, mostrame otra opción")
        self.assertEqual((clean.sizes, clean.budget, clean.color, clean.event, clean.event_text, clean.own_garments),
                         ({}, None, None, None, "", {}))
        self.assertEqual(validate(rules.Reading(sizes={"shirt": "L"}), "una camisa xl").sizes, {})

    def test_a_slot_the_message_says_in_other_words_is_kept(self):
        said = rules.Reading(sizes={"shirt": "XL"}, budget=200000, color="azul", event="other",
                             event_text="cóctel de la empresa", own_garments={"shoes": "zapato marrón"})
        clean = validate(said, "Para un coctel, camisa extra grande, sacos azules, gasto doscientas lucas, "
                               "con mis zapatos marrones")
        self.assertEqual((clean.sizes, clean.budget, clean.color, clean.event, clean.own_garments),
                         ({"shirt": "XL"}, 200000, "azul", "other", {"shoes": "zapato marrón"}))

    def test_a_short_answer_still_fills_the_asked_slot(self):
        for message, size in (("m", "M"), ("la mediana", "M"), ("2xl", "XXL")):
            with self.subTest(message=message):
                self.assertEqual(validate(rules.Reading(sizes={"shirt": size}), message).sizes, {"shirt": size})
        self.assertEqual(validate(rules.Reading(budget=300000), "300 mil").budget, 300000)

    def test_a_budget_said_in_words_is_kept(self):
        for message, budget in (("tengo hasta un millón", 1000000), ("puedo gastar medio palo", 500000)):
            with self.subTest(message=message):
                self.assertEqual(validate(rules.Reading(budget=budget), message).budget, budget)

    def test_a_short_event_word_from_the_admin_still_names_the_event(self):
        with mock.patch.object(rules, "OTHER_EVENT_WORDS", ("bar",)):
            u = understand("Vamos a un bar.", RequestContext(), {}, "", False)
        self.assertEqual((u.context.event, u.event_text), ("other", "bar"))


class GarmentsTest(unittest.TestCase):
    """Trousers and shoes: owned when said so, bought when asked for, sized when given a number."""

    def test_a_shirt_like_the_one_the_user_has_is_a_request(self):
        for message in ("quiero una camisa igual a la que tengo", "busco una camisa como la que tengo",
                        "busco una camisa parecida a la que tengo", "busco una camisa que tengo que comprar"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual(reading.own_garments, {})
                self.assertIs(reading.wants_shirt, True)

    def test_a_shirt_the_user_has_to_buy_is_not_theirs(self):
        self.assertEqual(rules.read("La camisa que tengo que comprar es blanca").own_garments, {})

    def test_a_shirt_asked_for_because_of_an_event_is_not_theirs(self):
        for message in ("Necesito una camisa que tengo un casamiento el sábado",
                        "Busco saco talle 50 y una camisa que tengo casamiento de noche",
                        "Necesito camisa nueva que tengo una fiesta",
                        "Quiero una camisa celeste que tengo pensado usar"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual(reading.own_garments, {})
                self.assertIs(reading.wants_shirt, True)

    def test_trousers_and_shoes_listed_without_a_request_are_the_users(self):
        for message, own in (
                ("Tengo un pantalón negro, unos zapatos marrones y busco saco 50",
                 {"trousers": "pantalón negro", "shoes": "zapatos marrones"}),
                ("Para el casamiento ya tengo: un pantalón negro, unos zapatos negros",
                 {"trousers": "pantalón negro", "shoes": "zapatos negros"}),
                ("Unos zapatos negros tengo", {"shoes": "zapatos negros"}),
                ("Un pantalón negro", {"trousers": "pantalón negro"})):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual(reading.own_garments, own)
                self.assertNotIn("trousers", reading.wants)
                self.assertNotIn("shoes", reading.wants)

    def test_a_copula_does_not_end_the_description_of_an_owned_garment(self):
        for message, own in (("Saco 50, mi pantalón es gris", {"trousers": "pantalón gris"}),
                             ("La camisa que tengo es celeste", {"shirt": "camisa celeste"}),
                             ("mis zapatos son marrones", {"shoes": "zapatos marrones"}),
                             ("Mi pantalón es el gris", {"trousers": "pantalón gris"}),
                             ("Mi camisa es talle M", {"shirt": "camisa"})):
            with self.subTest(message=message):
                self.assertEqual(rules.read(message).own_garments, own)

    def test_compatibility_question_focuses_the_requested_garment(self):
        message = "Me gusta la opción 1. ¿Qué pantalones combinan con ese saco?"
        self.assertEqual(rules.option_focus(message), "trousers")
        self.assertTrue(rules.read(message).wants["trousers"])

    def test_owned_or_to_buy(self):
        self.assertEqual(list(rules.read("Busco un saco para mi pantalón negro").own_garments), ["trousers"])
        reading = rules.read("Busco saco, pantalón talle 44 y calzo 42")
        self.assertEqual(reading.wants, {"jacket": True, "trousers": True, "shoes": True})
        self.assertEqual((reading.sizes["trousers"], reading.sizes["shoes"]), (44, 42))
        self.assertEqual(reading.own_garments, {})

    def test_sumame_asks_for_trousers_and_shoes(self):
        for message, garment in (("Mejor sumame un pantalón", "trousers"), ("Mejor sumame unos zapatos", "shoes")):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual((reading.wants, reading.own_garments), ({garment: True}, {}))

    def test_a_size_goes_to_the_garment_named_before_it(self):
        self.assertEqual(rules.read("saco talle 50 y pantalón talle 46").sizes, {"jacket": 50, "trousers": 46})
        self.assertEqual(rules.read("Uso talle 56").sizes, {"jacket": 56})

    def test_the_llm_cannot_invent_a_size_or_a_purchase(self):
        llm = rules.Reading(sizes={"trousers": 44}, wants_shirt=True)
        clean = validate(llm, "Busco saco, pantalón y zapatos")
        self.assertEqual((clean.sizes, clean.wants_shirt), ({}, None))

    def test_the_merge_keeps_every_garment_size(self):
        merged, _ = combine(rules.Reading(sizes={"trousers": 44, "shoes": 42}), rules.Reading(sizes={"jacket": 50}))
        self.assertEqual(merged.sizes, {"jacket": 50, "trousers": 44, "shoes": 42})


class CombineTest(unittest.TestCase):
    def test_own_garments_keep_the_rules_order_then_the_models_additions(self):
        """The order reaches the retrieval query, so it cannot depend on PYTHONHASHSEED (issue #43, G10)."""
        by_rules = rules.Reading(own_garments={"shirt": "camisa blanca", "trousers": "pantalón negro"})
        by_llm = rules.Reading(own_garments={"shoes": "zapatos negros", "jacket": "saco gris",
                                             "trousers": "pantalón negro de vestir"})
        merged, _ = combine(by_rules, by_llm)
        self.assertEqual(list(merged.own_garments), ["shirt", "trousers", "shoes", "jacket"])
        self.assertEqual(merged.own_garments["trousers"], "pantalón negro de vestir")

    def test_the_retrieval_query_lists_the_own_garments_in_a_fixed_order(self):
        message = "Casamiento de noche. Busco un saco talle 50 para mi pantalón negro y mis zapatos Oxford negros."
        by_llm = rules.Reading(own_garments={"trousers": "pantalón negro", "shoes": "zapatos Oxford negros"})
        merged, _ = combine(rules.read(message), by_llm)
        result = apply(RequestContext(), merged, {}, "", False)
        own = [result.own_descriptions[g] for g in result.context.own_garments]
        self.assertEqual(build_query(result.context, "", own),
                         "saco para casamiento de noche con pantalón negro y zapatos Oxford negros")

    def test_rules_win_on_formats_and_the_llm_fills_the_gaps(self):
        by_rules = rules.Reading(budget=280000, sizes={"jacket": 50})
        by_llm = rules.Reading(budget=28000, sizes={"jacket": 50, "shirt": "M"}, event="night_wedding")
        merged, sources = combine(by_rules, by_llm)
        self.assertEqual(merged.budget, 280000)
        self.assertEqual(merged.sizes, {"jacket": 50, "shirt": "M"})
        self.assertEqual(merged.event, "night_wedding")
        self.assertEqual((sources["budget"], sources["sizes.shirt"], sources["event"]), ("rules", "llm", "llm"))

    def test_without_llm_the_rules_answer(self):
        merged, sources = combine(rules.Reading(budget=1000), None)
        self.assertEqual(merged.budget, 1000)
        self.assertEqual(sources, {"budget": "rules"})


class AccumulationTest(unittest.TestCase):
    def test_a_later_turn_keeps_what_was_said_and_changes_what_is_new(self):
        first = understand("Tengo un casamiento a la noche en enero. Talle 50, hasta $280.000.", RequestContext(), {}, "", False)
        second = understand("¿Y si bajo el presupuesto a $230.000?", first.context, first.own_descriptions,
                            first.event_text, first.wedding_pending)
        self.assertEqual(second.context.event, "night_wedding")
        self.assertEqual(second.context.sizes, {"jacket": 50})
        self.assertEqual(second.context.budget, 230000)

    def test_a_size_and_an_amount_after_the_size_and_budget_question_fill_both(self):
        previous = RequestContext(event="night_wedding", season="summer")
        result = understand("50 y 300 mil", previous, {}, "", False, pending=["jacket_size", "budget"],
                            wanted={"jacket": True})
        self.assertEqual((result.context.sizes, result.context.budget), ({"jacket": 50}, 300000))

    def test_the_answer_to_day_or_night_completes_a_pending_wedding(self):
        first = understand("Tengo una boda el sábado", RequestContext(), {}, "", False)
        self.assertTrue(first.wedding_pending)
        second = understand("Es de noche", first.context, {}, "", first.wedding_pending)
        self.assertEqual(second.context.event, "night_wedding")
        self.assertFalse(second.wedding_pending)

    def test_a_failing_llm_never_breaks_the_turn(self):
        class Broken:
            def read(self, *args):
                raise RuntimeError("429")

        result = understand("Casamiento de noche, talle 52", RequestContext(), {}, "", False, llm_reader=Broken())
        self.assertEqual(result.context.sizes, {"jacket": 52})
        self.assertFalse(result.llm_used)
        self.assertIn("429", result.llm_error)

    def test_a_rejection_persists_and_a_new_request_lifts_it(self):
        first = understand("Casamiento de noche, talle 50. Que no sea azul.", RequestContext(), {}, "", False)
        self.assertEqual(first.excluded_colors, ["azul"])
        second = understand("Bueno, mejor en azul", first.context, {}, "", False, excluded_colors=first.excluded_colors)
        self.assertEqual((second.context.color, second.excluded_colors), ("azul", []))
        third = understand("No, nada azul", second.context, {}, "", False, excluded_colors=second.excluded_colors)
        self.assertEqual((third.context.color, third.excluded_colors), (None, ["azul"]))

    def test_a_pending_shirt_question_is_answered_with_a_letter(self):
        first = understand("Casamiento de noche, saco 50 y camisa, hasta $300.000", RequestContext(), {}, "", False)
        self.assertTrue(first.wants_shirt)
        second = understand("m", first.context, {}, "", False, wants_shirt=True, pending=["shirt_size"])
        self.assertEqual(second.context.sizes, {"jacket": 50, "shirt": "M"})

    def test_dropping_the_shirt_removes_its_size(self):
        first = understand("Casamiento de noche, saco 50 y camisa M", RequestContext(), {}, "", False)
        second = understand("mejor sin camisa", first.context, {}, "", False, wants_shirt=True)
        self.assertEqual(second.context.sizes, {"jacket": 50})

    def test_apply_does_not_mutate_the_previous_context(self):
        previous = RequestContext(sizes={"jacket": 50})
        apply(previous, rules.Reading(sizes={"shirt": "M"}), {}, "", False)
        self.assertEqual(previous.sizes, {"jacket": 50})


class OwnedOrBoughtTest(unittest.TestCase):
    """A garment the user has becomes one to buy when they ask for it, with or without its size."""

    def setUp(self):
        self.owns_a_shirt = understand(OWNS_A_SHIRT, RequestContext(), {}, "", False)

    def test_a_shirt_the_user_has_is_not_searched(self):
        first = self.owns_a_shirt
        self.assertEqual(first.context.own_garments, ["shirt"])
        self.assertEqual(first.own_descriptions, {"shirt": "camisa blanca"})
        self.assertEqual(requested_types(first.context), ["jacket"])

    def test_mentioning_the_owned_shirt_keeps_it_theirs(self):
        for message in ("¿Qué saco va con la camisa blanca?", "La camisa que tengo es blanca",
                        "Subo el presupuesto a $300.000", "No quiero cambiar la camisa blanca",
                        "Busco un saco que combine con la camisa blanca", "Busco un saco para la camisa blanca"):
            with self.subTest(message=message):
                second = follow(self.owns_a_shirt, message)
                self.assertEqual(second.context.own_garments, ["shirt"])
                self.assertEqual(second.own_descriptions, {"shirt": "camisa blanca"})
                self.assertEqual(requested_types(second.context), ["jacket"])

    def test_the_owned_shirt_named_beside_a_jacket_request_or_refused_stays_theirs(self):
        """A purchase verb asks only for its own phrase; "(ya) la tengo" after the noun owns it; "camisa no" buys nothing."""
        for message in ("Busco un saco, la camisa ya la tengo", "Prefiero un saco azul porque la camisa es blanca",
                        "Quiero un saco oscuro, la camisa es blanca", "Camisa ya tengo",
                        "Busco un saco azul, camisa blanca tengo", "Camisa no", "No, camisa no",
                        "Camisa no hace falta", "Camisa no necesito"):
            with self.subTest(message=message):
                second = follow(self.owns_a_shirt, message)
                self.assertEqual(second.context.own_garments, ["shirt"])
                self.assertNotEqual(second.wants_shirt, True)

    def test_a_first_shirt_asked_for_in_other_words_is_wanted(self):
        first = understand("Casamiento de noche en enero, saco talle 50, hasta $300.000", RequestContext(), {}, "", False)
        for message in ("La camisa también", "Sí, la camisa también", "¿Me sumás una camisa?", "¿Me agregás una camisa?",
                        "Me hace falta una camisa", "Necesitaría una camisa", "Me gustaría ver una camisa celeste",
                        "Y la camisa?", "Ok, ¿y la camisa?", "¿Qué camisa me recomendás?"):
            with self.subTest(message=message):
                self.assertIs(follow(first, message).wants_shirt, True)

    def test_a_purchase_list_buys_every_garment_it_names(self):
        for message, bought in (
                ("Casamiento de noche en enero, busco saco talle 50, pantalón y zapatos, hasta $400.000",
                 {"trousers", "shoes"}),
                ("Quiero saco, pantalón y zapatos", {"trousers", "shoes"}),
                ("Busco saco, pantalón, zapatos", {"trousers", "shoes"}),
                ("Necesito saco, pantalón y camisa para un casamiento", {"trousers", "shirt"}),
                ("Quiero el saco, el pantalón y la camisa", {"trousers", "shirt"}),
                ("Necesito el saco, la camisa y los zapatos", {"shirt", "shoes"}),
                ("Busco un saco, la camisa y los zapatos para un casamiento de noche", {"shirt", "shoes"}),
                ("Quiero que la camisa sea celeste", {"shirt"})):
            with self.subTest(message=message):
                result = understand(message, RequestContext(), {}, "", False)
                self.assertEqual(result.context.own_garments, [])
                for garment in bought:
                    self.assertIs(result.wants_shirt if garment == "shirt" else result.wanted.get(garment), True)

    def test_tengo_about_something_else_does_not_make_the_garment_theirs(self):
        asks_for_a_jacket = understand("Casamiento de noche en enero, saco talle 50, hasta $300.000",
                                       RequestContext(), {}, "", False)
        asks_for_trousers = understand(ASKS_FOR_TROUSERS, RequestContext(), {}, "", False)
        for previous, message, garment in (
                (asks_for_a_jacket, "Necesito zapatos y tengo hasta 400 mil", "shoes"),
                (asks_for_a_jacket, "Necesito unos zapatos porque tengo un casamiento", "shoes"),
                (asks_for_a_jacket, "Zapatos tengo que comprar", "shoes"),
                (asks_for_a_jacket, "Necesito una camisa porque tengo un casamiento", "shirt"),
                (asks_for_a_jacket, "Busco una camisa y tengo hasta 80 mil", "shirt"),
                (asks_for_a_jacket, "camisa tengo que comprar", "shirt"),
                (asks_for_trousers, "Busco un pantalón porque tengo poco tiempo", "trousers")):
            with self.subTest(message=message):
                second = follow(previous, message)
                self.assertEqual(second.context.own_garments, [])
                self.assertIs(second.wants_shirt if garment == "shirt" else second.wanted.get(garment), True)

    def test_tambien_after_owning_one_garment_owns_the_next(self):
        for message, garment in (("Ya tengo los zapatos y el pantalón también", "trousers"),
                                 ("Tengo camisa y el pantalón también", "trousers"),
                                 ("La camisa la tengo, el pantalón también", "trousers"),
                                 ("Tengo camisa, los zapatos también", "shoes")):
            with self.subTest(message=message):
                result = understand(message, RequestContext(), {}, "", False)
                self.assertIn(garment, result.context.own_garments)
                self.assertNotEqual(result.wanted.get(garment), True)

    def test_asking_how_to_wear_a_garment_buys_nothing(self):
        first = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        for message in ("¿La camisa se pone por dentro del pantalón?", "¿Ponés la camisa adentro del pantalón?"):
            with self.subTest(message=message):
                second = follow(first, message)
                self.assertEqual(second.context.own_garments, ["trousers", "shoes"])
                self.assertEqual(requested_types(second.context), ["jacket"])

    def test_a_follow_up_with_a_definite_article_on_an_owned_garment_keeps_it_theirs(self):
        """«la camisa también» and «¿y la camisa?» ask for a shirt, unless the user has one: then they point at it."""
        owns_trousers_and_shoes = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        for previous, message in ((self.owns_a_shirt, "La camisa también"), (self.owns_a_shirt, "Ok, ¿y la camisa?"),
                                  (self.owns_a_shirt, "Y la camisa?"), (owns_trousers_and_shoes, "Los zapatos también")):
            with self.subTest(message=message, owned=previous.context.own_garments):
                second = follow(previous, message)
                self.assertEqual(second.context.own_garments, previous.context.own_garments)
                self.assertEqual(second.own_descriptions, previous.own_descriptions)
                self.assertEqual(requested_types(second.context), ["jacket"])

    def test_rejecting_one_of_a_garment_not_asked_for_or_owned_changes_nothing(self):
        asks_for_a_jacket = understand("Casamiento de noche en enero, saco talle 50, hasta $300.000",
                                       RequestContext(), {}, "", False)
        owns_trousers_and_shoes = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        for previous, message in ((asks_for_a_jacket, "No quiero la camisa blanca"),
                                  (asks_for_a_jacket, "No quiero los zapatos marrones"),
                                  (owns_trousers_and_shoes, "No quiero los zapatos marrones")):
            with self.subTest(message=message, owned=previous.context.own_garments):
                second = follow(previous, message)
                self.assertEqual(second.context.own_garments, previous.context.own_garments)
                self.assertNotEqual(second.wants_shirt, True)
                self.assertNotEqual(second.wanted.get("shoes"), True)
                self.assertEqual(requested_types(second.context), ["jacket"])

    def test_asking_for_a_shirt_the_user_had_without_a_size_buys_it(self):
        for message in ("Mejor sumame una camisa", "Agregame una camisa", "Quiero también una camisa"):
            with self.subTest(message=message):
                second = follow(self.owns_a_shirt, message)
                self.assertEqual(second.context.own_garments, [])
                self.assertEqual(second.own_descriptions, {})
                self.assertIs(second.wants_shirt, True)
                self.assertEqual(second.context.sizes, {"jacket": 50})

    @unittest.skipIf(langgraph is None, "langgraph is not installed")
    def test_asking_for_a_shirt_the_user_had_without_a_size_asks_its_size(self):
        from src.agent.graph import TurnGraph

        second = follow(self.owns_a_shirt, "Mejor sumame una camisa")
        self.assertEqual(TurnGraph.missing_slots(second.context, second.wants_shirt, second.wanted),
                         ["shirt_size", "budget"])

    def test_describing_the_owned_shirt_with_a_size_keeps_it_theirs(self):
        for message in ("La camisa blanca que tengo es talle M", "La camisa que tengo es talle M", "Mi camisa es talle M"):
            with self.subTest(message=message):
                second = follow(self.owns_a_shirt, message)
                self.assertEqual(second.context.own_garments, ["shirt"])
                self.assertEqual(second.own_descriptions, {"shirt": "camisa blanca"})
                self.assertEqual(second.context.sizes, {"jacket": 50})

    def test_owning_and_sizing_a_shirt_in_one_message_keeps_it_theirs(self):
        result = understand("Casamiento de noche, saco 50, ya tengo una camisa M", RequestContext(), {}, "", False)
        self.assertEqual(result.context.own_garments, ["shirt"])
        self.assertEqual(requested_types(result.context), ["jacket"])

    def test_dropping_the_shirt_after_asking_for_it_stops_searching_it(self):
        third = follow(follow(self.owns_a_shirt, "Mejor sumame una camisa M"), "Mejor sin camisa")
        self.assertEqual(third.context.sizes, {"jacket": 50})
        self.assertFalse(third.wants_shirt)
        self.assertEqual(requested_types(third.context), ["jacket"])

    def test_asking_for_trousers_or_shoes_the_user_had_searches_them(self):
        first = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        self.assertEqual(first.context.own_garments, ["trousers", "shoes"])
        for message, bought, still_owned, searched in (
                ("Mejor sumame un pantalón 44", "trousers", ["shoes"], ["jacket", "trousers"]),
                ("Quiero también zapatos, calzo 42", "shoes", ["trousers"], ["jacket", "shoes"])):
            with self.subTest(message=message):
                second = follow(first, message)
                self.assertEqual(second.context.own_garments, still_owned)
                self.assertNotIn(bought, second.own_descriptions)
                self.assertEqual(requested_types(second.context), searched)

    def test_refusing_another_pair_keeps_the_trousers_theirs(self):
        first = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        second = follow(first, "No quiero otro pantalón")
        self.assertEqual(second.context.own_garments, ["trousers", "shoes"])

    @unittest.skipIf(langgraph is None, "langgraph is not installed")
    def test_trousers_and_shoes_the_user_has_beside_a_jacket_request_stay_theirs(self):
        from src.agent.graph import TurnGraph

        for message in (
                "Casamiento de noche en enero. Tengo un pantalón negro, unos zapatos marrones y busco saco 50, "
                "hasta 300 mil",
                "Casamiento de noche en enero. Me gustaría un saco talle 50, tengo pantalón negro y zapatos marrones, "
                "hasta 300 mil",
                "Casamiento de noche en enero. Quisiera un saco talle 50, tengo pantalón negro y zapatos marrones, "
                "hasta 300 mil",
                "Casamiento de noche en enero. Saco talle 50, hasta 300 mil. Mostrame opciones, tengo pantalón gris "
                "y zapatos negros"):
            with self.subTest(message=message):
                result = understand(message, RequestContext(), {}, "", False)
                self.assertEqual(result.context.own_garments, ["trousers", "shoes"])
                self.assertEqual(requested_types(result.context), ["jacket"])
                self.assertEqual(TurnGraph.missing_slots(result.context, result.wants_shirt, result.wanted), [])

    def test_refusing_shoes_like_the_users_keeps_them_theirs(self):
        first = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        second = follow(first, "No quiero zapatos marrones")
        self.assertEqual(second.context.own_garments, ["trousers", "shoes"])
        self.assertEqual(requested_types(second.context), ["jacket"])

    def test_correcting_the_color_of_an_owned_garment_changes_its_description(self):
        owns_trousers_and_shoes = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        for previous, message, garment, description in (
                (owns_trousers_and_shoes, "Perdón, mi pantalón es gris", "trousers", "pantalón gris"),
                (self.owns_a_shirt, "Mi camisa es celeste", "shirt", "camisa celeste")):
            with self.subTest(message=message):
                second = follow(previous, message)
                self.assertEqual(second.context.own_garments, previous.context.own_garments)
                self.assertEqual(second.own_descriptions[garment], description)

    def test_asking_for_trousers_or_shoes_the_user_had_without_a_size_buys_them(self):
        first = understand(OWNS_TROUSERS_AND_SHOES, RequestContext(), {}, "", False)
        for message, bought, still_owned in (("Mejor sumame un pantalón", "trousers", ["shoes"]),
                                             ("Mejor sumame unos zapatos", "shoes", ["trousers"])):
            with self.subTest(message=message):
                second = follow(first, message)
                self.assertEqual(second.context.own_garments, still_owned)
                self.assertNotIn(bought, second.own_descriptions)
                self.assertIs(second.wanted[bought], True)
                self.assertEqual(second.context.sizes, {"jacket": 50})

    def test_rejecting_one_garment_keeps_searching_that_garment(self):
        for opening, message, searched in (
                (ASKS_FOR_A_SHIRT, "No quiero la camisa celeste, mostrame otra", ["jacket", "shirt"]),
                (ASKS_FOR_TROUSERS, "No quiero el pantalón gris, mostrame otro", ["jacket", "trousers"]),
                (ASKS_FOR_TROUSERS, "No quiero el pantalón gris, mostrame un pantalón 44 negro", ["jacket", "trousers"]),
                (ASKS_FOR_SHOES, "No quiero los zapatos marrones, mostrame otros", ["jacket", "shoes"]),
                (ASKS_FOR_A_SHIRT, "No quiero el saco azul, mostrame otro", ["jacket", "shirt"]),
                (ASKS_FOR_A_SHIRT, "No quiero la camisa, mostrame otra", ["jacket", "shirt"]),
                (ASKS_FOR_A_SHIRT, "No quiero la camisa, quiero otra", ["jacket", "shirt"])):
            with self.subTest(message=message):
                first = understand(opening, RequestContext(), {}, "", False)
                self.assertEqual(requested_types(follow(first, message).context), searched)

    def test_rejecting_the_jacket_shown_rejects_its_color(self):
        first = understand("Casamiento de noche en enero, saco talle 50, hasta $300.000", RequestContext(), {}, "", False)
        second = follow(first, "No quiero el saco azul, mostrame otro")
        self.assertIsNone(second.context.color)
        self.assertIn("azul", second.excluded_colors)
        self.assertEqual(requested_types(second.context), ["jacket"])

    def test_dropping_a_garment_stops_searching_it(self):
        for opening, message in ((ASKS_FOR_A_SHIRT, "Mejor sin camisa"), (ASKS_FOR_A_SHIRT, "No quiero camisa"),
                                 (ASKS_FOR_A_SHIRT, "Solo el saco"), (ASKS_FOR_TROUSERS, "Mejor sin pantalón"),
                                 (ASKS_FOR_SHOES, "Sin zapatos"),
                                 (ASKS_FOR_A_SHIRT, "No necesito camisa blanca, ya tengo una"),
                                 (ASKS_FOR_A_SHIRT, "Sin camisa blanca"), (ASKS_FOR_A_SHIRT, "Mejor sin camisa blanca"),
                                 (ASKS_FOR_A_SHIRT, "No quiero camisa blanca, gracias"),
                                 (ASKS_FOR_SHOES, "No quiero zapatos marrones"),
                                 (ASKS_FOR_A_SHIRT, "No necesito la camisa, ya tengo otra"),
                                 (ASKS_FOR_A_SHIRT, "No quiero la camisa, mostrame otro saco"),
                                 (ASKS_FOR_A_SHIRT, "Mejor sin camisa, mostrame otra opción"),
                                 (ASKS_FOR_A_SHIRT, "Sin camisa, mostrame otras opciones"),
                                 (ASKS_FOR_A_SHIRT, "No quiero camisa, dame otra combinación"),
                                 (ASKS_FOR_A_SHIRT, "Mejor sin camisa, otra alternativa"),
                                 (ASKS_FOR_A_SHIRT, "Sin camisa. ¿Tenés el saco en otro color?"),
                                 (ASKS_FOR_SHOES, "Sin zapatos, mostrame otro modelo"),
                                 (ASKS_FOR_SHOES, "Sin zapatos, mostrame otra opción")):
            with self.subTest(message=message):
                first = understand(opening, RequestContext(), {}, "", False)
                self.assertEqual(requested_types(follow(first, message).context), ["jacket"])
        first = understand(ASKS_FOR_A_SHIRT, RequestContext(), {}, "", False)
        self.assertIs(follow(first, "No quiero el saco, mostrame otra opción").wanted["jacket"], False)

    def test_asking_for_a_sized_shirt_the_user_had_searches_it(self):
        for message in ("Mejor sumame una camisa M", "talle M"):
            with self.subTest(message=message):
                second = follow(self.owns_a_shirt, message)
                self.assertEqual(second.context.own_garments, [])
                self.assertEqual(second.own_descriptions, {})
                self.assertEqual(second.context.sizes, {"jacket": 50, "shirt": "M"})
                self.assertTrue(second.wants_shirt)
                self.assertEqual(requested_types(second.context), ["jacket", "shirt"])

    def test_rejecting_one_shirt_while_sizing_another_keeps_the_shirt(self):
        first = understand("Casamiento de noche en enero, saco talle 50 y camisa M, hasta $300.000",
                           RequestContext(), {}, "", False)
        for message in ("No quiero la camisa celeste, mostrame una camisa M blanca",
                        "Sin camisa celeste, una camisa M blanca"):
            with self.subTest(message=message):
                second = follow(first, message)
                self.assertEqual(second.context.sizes, {"jacket": 50, "shirt": "M"})
                self.assertTrue(second.wants_shirt)
                self.assertEqual(requested_types(second.context), ["jacket", "shirt"])


class EventAcrossTurnsTest(unittest.TestCase):
    """A follow-up that names the known event keeps it; a real change still changes it."""

    def test_a_follow_up_that_names_the_known_event_keeps_it(self):
        for message in ("Para el casamiento, ¿tenés algo en azul?", "La fiesta es en enero, ¿llegan a tiempo?",
                        "Para el evento, ¿qué saco va mejor?", "El casamiento es mañana, apurate",
                        "¿Hay algo más barato?", "¿Llega para el casamiento de mañana?"):
            with self.subTest(message=message):
                u = understand(message, NIGHT_WEDDING, {}, "", False)
                self.assertEqual((u.context.event, u.wedding_pending), ("night_wedding", False))

    def test_a_known_day_wedding_is_kept_too(self):
        previous = RequestContext(event="other")
        u = understand("Para el casamiento, ¿tenés algo en azul?", previous, {}, "casamiento de día", False)
        self.assertEqual((u.context.event, u.event_text, u.wedding_pending), ("other", "casamiento de día", False))

    def test_a_real_change_still_changes_the_event(self):
        u = understand("Al final el casamiento es de día", NIGHT_WEDDING, {}, "", False)
        self.assertEqual((u.context.event, rules.occasion_of(u.event_text)), ("other", "day_wedding"))
        for message, text in (("Cambio de planes: ahora es para un cóctel", "cóctel"),
                              ("Ahora es para un bautismo", "bautismo"),
                              ("¿Y para la oficina?", "oficina")):
            with self.subTest(message=message):
                u = understand(message, NIGHT_WEDDING, {}, "", False)
                self.assertEqual((u.context.event, u.event_text), ("other", text))
        cocktail = understand("Para el casamiento, ¿tenés algo en azul?", RequestContext(event="other"), {}, "cóctel", False)
        self.assertEqual((cocktail.context.event, cocktail.wedding_pending), (None, True))

    def test_a_specific_event_with_a_definite_article_changes_the_event(self):
        for message, text in (("¿Y para el bautismo de mi sobrino?", "bautismo de mi sobrino"),
                              ("¿Y para el velorio de mi tío?", "velorio de mi tío")):
            with self.subTest(message=message):
                u = understand(message, NIGHT_WEDDING, {}, "", False)
                self.assertEqual((u.context.event, u.event_text), ("other", text))

    def test_a_concrete_occasion_next_to_a_generic_word_changes_the_event(self):
        for message, occasion in (("La fiesta ahora es un cóctel", "cocktail"),
                                  ("¿Y para la fiesta de egresados?", "formal"),
                                  ("La fiesta al final es un cumpleaños", "casual")):
            with self.subTest(message=message):
                u = understand(message, NIGHT_WEDDING, {}, "", False)
                self.assertEqual((u.context.event, rules.occasion_of(u.event_text)), ("other", occasion))

        class Reader:
            def read(self, *args):
                return rules.Reading(event="other", event_text="cóctel"), {}

        u = understand("La fiesta ahora es un cóctel", NIGHT_WEDDING, {}, "", False, llm_reader=Reader())
        self.assertEqual((u.context.event, rules.occasion_of(u.event_text)), ("other", "cocktail"))

    def test_a_time_of_day_through_a_generic_word_changes_a_known_wedding(self):
        day = understand("Al final la fiesta es de día", NIGHT_WEDDING, {}, "", False)
        self.assertEqual((day.context.event, day.event_text, day.wedding_pending), ("other", "casamiento de día", False))
        night = understand("Al final la fiesta es a la noche", RequestContext(event="other"), {}, "casamiento de día", False)
        self.assertEqual((night.context.event, night.wedding_pending), ("night_wedding", False))
        cocktail = understand("La fiesta es a la noche", RequestContext(event="other"), {}, "cóctel", False)
        self.assertEqual((cocktail.context.event, cocktail.event_text), ("other", "cóctel"))

    def test_the_first_message_reads_the_event_as_before(self):
        first = understand("Tengo un casamiento", RequestContext(), {}, "", False)
        self.assertEqual((first.context.event, first.wedding_pending), (None, True))
        day = understand("Casamiento a la mañana", RequestContext(), {}, "", False)
        self.assertEqual((day.context.event, rules.occasion_of(day.event_text)), ("other", "day_wedding"))
        party = understand("Para la fiesta de la empresa", RequestContext(), {}, "", False)
        self.assertEqual((party.context.event, party.event_text), ("other", "fiesta de la empresa"))

    def test_a_pending_wedding_is_answered_through_a_generic_word(self):
        night = understand("La fiesta es a la noche", RequestContext(), {}, "", True)
        self.assertEqual((night.context.event, night.wedding_pending), ("night_wedding", False))
        day = understand("Día", RequestContext(), {}, "", True)
        self.assertEqual((day.context.event, day.event_text, day.wedding_pending), ("other", "casamiento de día", False))
        still = understand("La fiesta es en enero", RequestContext(), {}, "", True)
        self.assertEqual((still.context.event, still.wedding_pending), (None, True))
        for answer in ("Día, en enero", "En la tarde"):
            with self.subTest(answer=answer):
                u = understand(answer, RequestContext(), {}, "", True)
                self.assertEqual((u.context.event, u.event_text, u.wedding_pending), ("other", "casamiento de día", False))
        tomorrow = understand("Es mañana", RequestContext(), {}, "", True)
        self.assertEqual((tomorrow.context.event, tomorrow.wedding_pending), (None, True))

    def test_an_admin_word_refers_back_only_when_it_is_a_catch_all_word(self):
        with mock.patch.object(rules, "OTHER_EVENT_WORDS", ("festejo", "quinceanero")):
            kept = understand("El festejo es en enero", NIGHT_WEDDING, {}, "", False)
            changed = understand("¿Y para el quinceañero de mi prima?", NIGHT_WEDDING, {}, "", False)
            new = understand("Tengo un festejo en enero", RequestContext(), {}, "", False)
        self.assertEqual(kept.context.event, "night_wedding")
        self.assertEqual((changed.context.event, changed.event_text), ("other", "quinceañero de mi prima"))
        self.assertEqual(new.context.event, "other")

    def test_the_rules_keep_the_event_when_the_llm_reads_a_generic_one(self):
        class Reader:
            def read(self, *args):
                return rules.Reading(event="other", event_text="fiesta"), {}

        u = understand("La fiesta es en enero, ¿llegan a tiempo?", NIGHT_WEDDING, {}, "", False, llm_reader=Reader())
        self.assertEqual(u.context.event, "night_wedding")


class LLMEchoTest(unittest.TestCase):
    """A slot the model returns counts only when the message says it."""

    def test_the_model_alone_does_not_buy_a_shirt_the_user_has(self):
        owns = understand(OWNS_A_SHIRT, RequestContext(), {}, "", False)
        for message in ("¿Qué saco va con la camisa blanca?", "La camisa que tengo es blanca"):
            with self.subTest(message=message):
                second = follow(owns, message, llm_reader=FixedReader(wants_shirt=True))
                self.assertEqual((second.context.own_garments, second.wants_shirt), (["shirt"], False))

    def test_the_model_buys_a_shirt_the_user_has_when_it_reads_a_size(self):
        owns = understand(OWNS_A_SHIRT, RequestContext(), {}, "", False)
        second = follow(owns, "Me vendría bien una camisa mediana",
                        llm_reader=FixedReader(wants_shirt=True, sizes={"shirt": "M"}))
        self.assertEqual((second.context.own_garments, second.wants_shirt), ([], True))
        self.assertEqual(second.context.sizes, {"jacket": 50, "shirt": "M"})

    def test_an_echoed_shirt_size_does_not_undo_dropping_the_shirt(self):
        previous = RequestContext(event="night_wedding", sizes={"jacket": 50, "shirt": "M"})
        reader = FixedReader(sizes={"shirt": "M"}, wants_shirt=False)
        u = understand("mejor sin camisa", previous, {}, "", False, wants_shirt=True, llm_reader=reader)
        self.assertEqual((u.context.sizes, u.wants_shirt), ({"jacket": 50}, False))

    def test_a_drop_the_model_reads_in_a_rejection_does_not_drop_the_shirt(self):
        first = understand(ASKS_FOR_A_SHIRT, RequestContext(), {}, "", False)
        second = follow(first, "No quiero la camisa celeste, mostrame otra", llm_reader=FixedReader(wants_shirt=False))
        self.assertEqual((second.wants_shirt, requested_types(second.context)), (True, ["jacket", "shirt"]))

    def test_an_invented_event_is_not_understood(self):
        reader = FixedReader(event="other", event_text="saludo")
        u = understand("hola, ¿qué tal?", RequestContext(), {}, "", False, llm_reader=reader)
        self.assertEqual((u.context.event, u.event_text), (None, ""))

    def test_a_paraphrase_still_enters_through_the_llm(self):
        previous = RequestContext(event="night_wedding", sizes={"jacket": 50})
        reader = FixedReader(sizes={"shirt": "M"}, budget=200000, color="verde")
        u = understand("quiero una camisa mediana, hasta doscientos mil, que sea verde", previous, {}, "", False,
                       llm_reader=reader)
        self.assertEqual((u.context.sizes.get("shirt"), u.context.budget, u.context.color), ("M", 200000, "verde"))
        self.assertEqual((u.sources["sizes.shirt"], u.sources["budget"], u.sources["color"]), ("llm", "llm", "llm"))

    def test_a_color_the_user_rejects_stays_rejected_when_the_model_reads_it_as_asked(self):
        previous = RequestContext(event="night_wedding", sizes={"jacket": 50}, color="azul")
        u = understand("Que no sea azul", previous, {}, "", False, llm_reader=FixedReader(color="azul"))
        self.assertEqual((u.context.color, u.excluded_colors), (None, ["azul"]))

    def test_a_color_only_the_model_reads_as_rejected_is_not_asked_for(self):
        previous = RequestContext(event="night_wedding", sizes={"jacket": 50}, color="azul")
        reader = FixedReader(color="azul", excluded_colors=["azul"])
        u = understand("el azul no me gusta", previous, {}, "", False, llm_reader=reader)
        self.assertEqual((u.context.color, u.excluded_colors), (None, ["azul"]))

    def test_a_clipped_event_word_still_names_the_event(self):
        reader = FixedReader(event="other", event_text="cumpleaños")
        u = understand("voy a un cumple", RequestContext(), {}, "", False, llm_reader=reader)
        self.assertEqual((u.context.event, u.event_text), ("other", "cumpleaños"))

    def test_a_size_answering_another_garment_is_not_the_jackets(self):
        previous = RequestContext(event="night_wedding", sizes={"jacket": 50})
        u = understand("46", previous, {}, "", False, llm_reader=FixedReader(sizes={"jacket": 46}),
                       pending=["trousers_size"], wanted={"trousers": True})
        self.assertEqual(u.context.sizes, {"jacket": 50, "trousers": 46})


class RateLimitError(Exception):
    """Named like the Groq SDK exception, with the status code the retry looks at."""

    status_code = 429


def limit(wait):
    """A 429 worded as Groq words a daily-limit rejection, asking to wait ``wait`` (a Go duration)."""
    return RateLimitError("Rate limit reached for model `qwen/qwen3.8-27b` on tokens per day (TPD): Limit 200000, "
                          f"Used 199412, Requested 1104. Please try again in {wait}. Need more tokens?")


class ScriptedRaw:
    """The raw message ChatGroq returns next to the parsed reading: its token usage."""

    usage_metadata = {"input_tokens": 812, "output_tokens": 47, "total_tokens": 859}


class ScriptedLLM:
    """Stands in for ChatGroq's structured output: each call raises the next error or fills the schema with the next dict."""

    def __init__(self, *script):
        self.script, self.calls = list(script), 0

    def with_structured_output(self, schema, include_raw=False):
        outer = self

        class Structured:
            def invoke(self, messages):
                outer.calls += 1
                step = outer.script.pop(0)
                if isinstance(step, Exception):
                    raise step
                if not include_raw:
                    return None if step is None else schema(**step)
                if step is None:
                    return {"raw": ScriptedRaw(), "parsed": None, "parsing_error": None}
                try:
                    return {"raw": ScriptedRaw(), "parsed": schema(**step), "parsing_error": None}
                except ValidationError as exc:
                    return {"raw": ScriptedRaw(), "parsed": None, "parsing_error": exc}

        return Structured()


class LLMReaderTest(unittest.TestCase):
    """The model's reading of a message keeps to the 429 wait budget of ``invoke_with_retries``."""

    def test_a_daily_limit_raises_at_once_without_sleeping(self):
        sleeps, llm = [], ScriptedLLM(limit("13m25.152s"))
        with self.assertRaises(RateLimitError):
            LLMReader(llm, sleep=sleeps.append).read("Casamiento de noche, talle 52", RequestContext())
        self.assertEqual((sleeps, llm.calls), ([], 1))

    def test_a_short_wait_is_slept_and_the_message_read_again(self):
        sleeps, llm = [], ScriptedLLM(limit("1.55s"), {"event": "night_wedding"})
        reading, _ = LLMReader(llm, sleep=sleeps.append).read("Casamiento de noche", RequestContext())
        self.assertEqual(reading.event, "night_wedding")
        self.assertEqual(len(sleeps), 1)
        self.assertAlmostEqual(sleeps[0], 2.05)

    def test_a_reading_reports_the_tokens_and_the_retries_of_its_call(self):
        sleeps, llm = [], ScriptedLLM(limit("1.55s"), {"event": "night_wedding"})
        reading, usage = LLMReader(llm, sleep=sleeps.append).read("Casamiento de noche", RequestContext())
        self.assertEqual(reading.event, "night_wedding")
        self.assertEqual(usage, {"input_tokens": 812, "output_tokens": 47, "retries": 1})

    def test_a_reply_the_schema_rejects_raises_its_parsing_error(self):
        with self.assertRaises(ValidationError):
            LLMReader(ScriptedLLM({"event": "brunch"})).read("Un brunch", RequestContext())

    def test_a_reply_that_fills_nothing_raises(self):
        with self.assertRaises(ValueError):
            LLMReader(ScriptedLLM(None)).read("Casamiento de noche", RequestContext())


class ExtractionSchemaTest(unittest.TestCase):
    """The schema the model fills accepts what the extraction prompt offers it.

    The model gets both: if it follows the prompt with a value the schema rejects, the whole
    reading is dropped and only the rules answer.
    """

    def test_the_schema_accepts_every_garment_the_prompt_offers_to_buy(self):
        line = next((line for line in EXTRACTION_PROMPT.splitlines() if line.startswith("- buy:")), None)
        self.assertIsNotNone(line, "the extraction prompt has no '- buy:' line")
        listed = re.search(r"BUY:\s*([^.]+)\.", line)
        self.assertIsNotNone(listed, "the '- buy:' line does not list the garments after 'BUY:'")
        offered = sorted(set(re.split(r",\s*|\s+or\s+", listed.group(1).strip())))
        accepted = set(_schema().model_json_schema()["properties"]["buy"]["items"]["enum"])
        self.assertLessEqual(set(offered), accepted)
        self.assertEqual(_schema()(buy=offered).buy, offered)

    def test_a_jacket_to_buy_keeps_the_rest_of_the_reading(self):
        """The size in words and the paraphrased budget are only read by the model."""
        message = "Me invitaron a una boda nocturna en diciembre, busco un saco, uso el cincuenta, gasto 250 lucas"
        llm = ScriptedLLM({"event": "night_wedding", "season": "summer", "jacket_size": 50, "budget": 250000,
                           "buy": ["jacket"]})
        result = understand(message, RequestContext(), {}, "", False, llm_reader=LLMReader(llm))
        self.assertEqual((result.context.sizes, result.context.budget), ({"jacket": 50}, 250000))
        self.assertEqual((result.llm_used, result.llm_error), (True, ""))

    def test_a_jacket_the_model_reads_as_a_purchase_is_wanted(self):
        """The rules miss a purchase without a purchase verb; the model's reading fills it."""
        message = "Para la boda me gustaría estrenar un saco"
        self.assertFalse(understand(message, RequestContext(), {}, "", False).wanted.get("jacket"))
        llm = ScriptedLLM({"buy": ["jacket"]})
        result = understand(message, RequestContext(), {}, "", False, llm_reader=LLMReader(llm))
        self.assertIs(result.wanted.get("jacket"), True)


class ExtractionUsageTest(unittest.TestCase):
    """The extraction call's tokens reach the turn's usage, next to ``llm_calls`` (issue #43, G15)."""

    def test_the_extraction_tokens_reach_the_understanding(self):
        llm = ScriptedLLM({"event": "night_wedding", "budget": 250000})
        result = understand("Casamiento de noche, tengo 250 mil", RequestContext(), {}, "", False,
                            llm_reader=LLMReader(llm))
        self.assertEqual(result.llm_usage, {"input_tokens": 812, "output_tokens": 47, "retries": 0})

    @unittest.skipIf(langgraph is None, "langgraph is not installed")
    def test_a_clarify_turn_reports_the_extraction_tokens(self):
        turn, _ = self.clarify_turn(ScriptedLLM({"budget": 250000}))
        self.assertEqual(turn.decision, "clarify")
        self.assertEqual(turn.usage, {"llm_calls": 1, "input_tokens": 812, "output_tokens": 47, "retries": 0})

    @unittest.skipIf(langgraph is None, "langgraph is not installed")
    def test_a_clarify_turn_whose_extraction_the_schema_rejects_counts_an_llm_error(self):
        turn, result = self.clarify_turn(ScriptedLLM({"event": "brunch"}))
        self.assertEqual(turn.decision, "clarify")
        self.assertEqual(turn.usage, {"llm_calls": 1, "llm_errors": 1})
        self.assertTrue(result["details"]["llm_error"].startswith("ValidationError"))

    @staticmethod
    def clarify_turn(llm):
        """«Busco un saco, tengo 250 mil» on a new conversation, through the whole graph: no event, so it asks."""
        from src.agent.graph import TurnGraph

        graph = TurnGraph(SimpleNamespace(llm_reader=LLMReader(llm), stock_db=SimpleNamespace(product=lambda sku: {})))
        conversation = {
            "context": RequestContext(), "own_descriptions": {}, "event_text": "", "wedding_pending": False,
            "wants_shirt": False, "excluded_colors": [], "locked_products": {}, "last_options": [],
        }
        message = "Busco un saco, tengo 250 mil"
        turn = Turn(turn_id=1, user_input=message)
        return turn, graph.run(conversation, message, turn)


if __name__ == "__main__":
    unittest.main()
