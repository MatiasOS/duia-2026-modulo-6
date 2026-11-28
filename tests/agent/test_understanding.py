"""understand_request: the rules, the validation of the LLM reading and the accumulated context."""
import unittest

from eval.contract import RequestContext
from src.agent import rules
from src.agent.understanding import apply, combine, understand, validate


class RulesTest(unittest.TestCase):
    def test_a_night_wedding_in_january_is_summer(self):
        reading = rules.read("Tengo un casamiento a la noche en enero. Busco un saco que combine con mi pantalón negro de vestir.")
        self.assertEqual((reading.event, reading.season), ("night_wedding", "summer"))
        self.assertEqual(reading.own_garments, {"trousers": "pantalón negro de vestir"})

    def test_sizes_budget_and_shirt(self):
        reading = rules.read("Talle 50. Hasta $280.000, y si alcanza una camisa M.")
        self.assertEqual(reading.sizes, {"jacket": 50, "shirt": "M"})
        self.assertEqual(reading.budget, 280000)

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
        for message in ("Casamiento a la mañana", "Boda al mediodía", "El civil es por la tarde", "Casamiento de día"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual((reading.event, reading.time_of_day), ("other", "day"))
                self.assertEqual(rules.occasion_of(reading.event_text), "day_wedding")
        for message in ("El casamiento es mañana, apurate", "El casamiento es el día 20", "La boda es pasado mañana"):
            with self.subTest(message=message):
                reading = rules.read(message)
                self.assertEqual((reading.event, reading.wedding_without_time, reading.time_of_day), (None, True, None))
        self.assertIsNone(rules.read("Perdón, llego tarde").time_of_day)
        self.assertIsNone(rules.occasion_of("casamiento es mañana, apurate"))

    def test_a_bare_time_word_answers_the_wedding_question(self):
        for answer in ("Día", "de día", "Tarde.", "Es de mañana"):
            with self.subTest(answer=answer):
                self.assertEqual(rules.read(answer).time_of_day, "day")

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

    def test_wanting_or_dropping_a_shirt(self):
        self.assertTrue(rules.read("busco saco y camisa").wants_shirt)
        self.assertFalse(rules.read("mejor sin camisa").wants_shirt)
        self.assertIsNone(rules.read("tengo una camisa blanca").wants_shirt)


class ValidationTest(unittest.TestCase):
    def test_a_season_the_message_does_not_name_is_dropped(self):
        inferred = rules.Reading(event="other", event_text="fiesta en la playa", season="summer")
        self.assertIsNone(validate(inferred, "una fiesta en la playa").season)
        self.assertEqual(validate(inferred, "una fiesta en la playa en febrero").season, "summer")

    def test_values_outside_the_vocabularies_are_dropped(self):
        reading = rules.Reading(sizes={"jacket": 7, "shirt": "medium"}, color="fucsia", budget=12, event="party")
        clean = validate(reading, "")
        self.assertEqual((clean.sizes, clean.color, clean.budget, clean.event), ({}, None, None, None))

    def test_a_color_is_mapped_to_the_catalog_name(self):
        self.assertEqual(validate(rules.Reading(color="Verde oscuro"), "").color, "verde")


class GarmentsTest(unittest.TestCase):
    """Trousers and shoes: owned when said so, bought when asked for, sized when given a number."""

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


if __name__ == "__main__":
    unittest.main()
