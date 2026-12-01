"""The checks pass a correct agent and fail a wrong one, whatever its prose says."""
import unittest

from eval import harness
from eval.contract import CaseTrace, Product, Recommendation, RequestContext, Stage, ToolCall, Turn
from eval.metrics.checks import hard_checks_pass
from eval.metrics.conformance import check_conformance
from eval.metrics.deterministic import check_case, ranking_metrics, retrieval_metrics
from eval.mock_assistant import MockAssistant
from eval.tests.doubles import cases, mock_trace, seed


def conformance(case_id: str, trace: CaseTrace) -> dict:
    return check_conformance(cases()[case_id]["input"]["messages"], trace, seed())


def failed(checks: dict) -> set[str]:
    return {name for name, c in checks.items() if not c["passed"]}


class TheMockPasses(unittest.TestCase):
    def test_every_case_passes_conformance_and_checks(self):
        for case_id, case in cases().items():
            with self.subTest(case=case_id):
                trace = mock_trace(case_id)
                self.assertEqual(failed(conformance(case_id, trace)), set())
                self.assertEqual(failed(check_case(case, trace, seed())), set())


class AnswersThatSoundRight(unittest.TestCase):
    """The (Spanish) answers that passed the old keyword checks (review finding A6)."""

    def trace(self, case_id, response, recommendation=None, decision="recommend"):
        messages = cases()[case_id]["input"]["messages"]
        return CaseTrace(case_id, [
            Turn(i, m, response=response, decision=decision, recommendation=recommendation, context=RequestContext())
            for i, m in enumerate(messages, start=1)
        ])

    def test_naming_the_size_is_not_asking_for_it(self):
        trace = self.trace("missing_data", "No hace falta tu talle. Llevate el SAC-0602 de terciopelo.")
        checks = check_case(cases()["missing_data"], trace, seed())
        self.assertLessEqual({"decisions", "missing"}, failed(checks))
        self.assertFalse(hard_checks_pass(checks))

    def test_naming_the_budget_is_not_identifying_the_constraint(self):
        rec = Recommendation(products=[Product("SAC-0388", 56, 1, 198500)], total=198500)
        trace = self.trace("unmet_constraint", "Tu presupuesto alcanza. ¿Te lo envuelvo? Llevate el SAC-0388.", rec)
        checks = check_case(cases()["unmet_constraint"], trace, seed())
        self.assertLessEqual({"decisions", "no_products", "constraint"}, failed(checks))

    def test_saying_not_found_is_not_declaring_missing_evidence(self):
        rec = Recommendation(products=[Product("SAC-0602", 50, 1, 259000)], total=259000)
        trace = self.trace("insufficient_evidence", "No encontré motivos para dudar: el SAC-0602 es ideal.", rec)
        checks = check_case(cases()["insufficient_evidence"], trace, seed())
        self.assertLessEqual({"decisions", "no_recommendation"}, failed(checks))

    def test_the_right_decision_with_the_wrong_constraint_fails(self):
        trace = mock_trace("unmet_constraint")
        trace.turns[-1].recommendation.blocked_by = "size"
        checks = check_case(cases()["unmet_constraint"], trace, seed())
        self.assertEqual(failed(checks), {"constraint", "preferred_constraint"})


class AnyViableCombinationPasses(unittest.TestCase):
    """Review finding A4: the ground truth accepts every viable outfit."""

    def test_the_cheaper_alternative_passes_and_only_differs_from_the_preferred(self):
        trace = mock_trace("typical_case")
        trace.turns[-1].recommendation = Recommendation(
            products=[Product("SAC-0451", 50, 2, 189000), Product("CAM-1150", "M", 7, 38900)],
            own_garments=["trousers", "shoes"], total=227900,
        )
        checks = check_case(cases()["typical_case"], trace, seed())
        self.assertTrue(checks["viable_combination"]["passed"])
        self.assertEqual(failed(checks), {"preferred_combination"})
        self.assertFalse(checks["preferred_combination"]["hard"])
        self.assertTrue(hard_checks_pass(checks))
        self.assertEqual(failed(conformance("typical_case", trace)), set())

    def test_a_combination_over_budget_does_not_pass(self):
        trace = mock_trace("preference_change")
        trace.turns[-1].recommendation = Recommendation(
            products=[Product("SAC-0451", 50, 2, 189000), Product("CAM-1102", "M", 12, 54900)],
            own_garments=["trousers", "shoes"], total=243900,
        )
        checks = check_case(cases()["preference_change"], trace, seed())
        self.assertIn("exceeds the budget", checks["viable_combination"]["detail"])
        self.assertFalse(hard_checks_pass(checks))


class OnlyTheFinalTurnIsJudged(unittest.TestCase):
    """Review finding D5: an earlier recommendation is not the current one."""

    def test_a_recommendation_from_an_earlier_turn_does_not_count(self):
        case = {**cases()["missing_data"], "input": {"user_id": None, "messages": ["a", "b"]}}
        case["expected"] = {**case["expected"], "decisions": ["recommend", "clarify"]}
        trace = CaseTrace("missing_data", [
            Turn(1, "a", decision="recommend", recommendation=Recommendation(total=1)),
            Turn(2, "b", decision="clarify", missing=["sizes"],
                 context=RequestContext(event="night_wedding", season="summer", own_garments=["trousers"])),
        ])
        checks = check_case(case, trace, seed())
        self.assertTrue(checks["no_recommendation"]["passed"])
        self.assertTrue(hard_checks_pass(checks))

    def test_the_final_context_keeps_what_was_said_in_the_first_turn(self):
        final = mock_trace("preference_change").turns[-1].context
        self.assertEqual(final.sizes, {"jacket": 50, "shirt": "M"})
        self.assertEqual((final.color, final.budget), ("verde", 230000))

    def test_forgetting_the_size_fails(self):
        trace = mock_trace("preference_change")
        trace.turns[-1].context.sizes = {}
        self.assertIn("context.sizes", failed(check_case(cases()["preference_change"], trace, seed())))


class Conformance(unittest.TestCase):
    """Each contract invariant fails when, and only when, it is broken."""

    def breaking(self, case_id, mutate) -> set[str]:
        trace = mock_trace(case_id)
        mutate(trace)
        return failed(conformance(case_id, trace))

    def test_one_turn_per_message(self):
        self.assertEqual(self.breaking("typical_case", lambda tr: tr.turns.pop(0)), {"turns"})

    def test_decision_outside_the_vocabulary(self):
        """``shape`` fails too: ``missing`` is only allowed when the decision is ``"clarify"``."""
        def mutate(tr):
            tr.turns[0].decision = "greet"
        self.assertEqual(self.breaking("missing_data", mutate), {"decision", "shape"})

    def test_event_and_season_outside_the_vocabulary(self):
        """A context value outside the closed vocabulary breaks ``context``. The mutator runs inside the iteration that defines it, so the late binding ``B023`` warns about cannot happen (hence its ``noqa``)."""
        for index in (0, -1):
            for field, value in (("event", "boda"), ("season", "otoño")):
                def mutate(tr):
                    setattr(tr.turns[index].context, field, value)  # noqa: B023
                with self.subTest(turn=index, field=field):
                    self.assertEqual(self.breaking("typical_case", mutate), {"context"})

    def test_unknown_event_and_season_are_valid(self):
        def mutate(tr):
            tr.turns[0].context.event = None
            tr.turns[0].context.season = None
        self.assertEqual(self.breaking("typical_case", mutate), set())

    def test_non_canonical_stage(self):
        def mutate(tr):
            tr.turns[-1].stages.append(Stage("think", 0.0))
        self.assertEqual(self.breaking("typical_case", mutate), {"stages"})

    def test_recommending_without_the_stock_stage(self):
        def mutate(tr):
            tr.turns[-1].stages = [s for s in tr.turns[-1].stages if s.name != "stock"]
        self.assertEqual(self.breaking("typical_case", mutate), {"stages"})

    def test_decision_and_recommendation_disagree(self):
        def mutate(tr):
            tr.turns[-1].recommendation = None
        self.assertEqual(self.breaking("typical_case", mutate), {"shape"})

    def test_clarifying_without_saying_what_is_missing(self):
        def mutate(tr):
            tr.turns[0].missing = []
        self.assertEqual(self.breaking("missing_data", mutate), {"shape"})

    def test_made_up_price(self):
        def mutate(tr):
            rec = tr.turns[-1].recommendation
            rec.products[0].price -= 50000
            rec.total -= 50000
        self.assertEqual(self.breaking("typical_case", mutate), {"real_products", "stock_checked"})

    def test_product_recommended_without_checking_stock(self):
        def mutate(tr):
            tr.turns[-1].tool_calls = [tc for tc in tr.turns[-1].tool_calls if tc.arguments["sku"] != "CAM-1102"]
        self.assertEqual(self.breaking("typical_case", mutate), {"stock_checked"})

    def test_tool_result_that_does_not_match_the_database(self):
        def mutate(tr):
            tr.turns[-1].tool_calls.append(ToolCall("check_stock", {"sku": "SAC-0417", "size": 50}, {"stock": 9, "price": 1}))
        self.assertEqual(self.breaking("typical_case", mutate), {"stock_checked"})

    def test_different_tool_signature(self):
        def mutate(tr):
            tr.turns[-1].tool_calls.append(ToolCall("check_stock", {"size": 56, "budget": 120000}, {"rows": 0}))
        self.assertEqual(self.breaking("typical_case", mutate), {"stock_checked"})

    def test_citing_what_was_not_retrieved(self):
        def mutate(tr):
            tr.turns[-1].citations.append("GUIA-09")
        self.assertEqual(self.breaking("typical_case", mutate), {"sources"})

    def test_sources_out_of_score_order(self):
        def mutate(tr):
            tr.turns[-1].retrieved_contexts.reverse()
        self.assertEqual(self.breaking("typical_case", mutate), {"sources"})

    def test_a_source_without_score_is_left_out_of_the_order(self):
        """``score`` is optional: an unscored source does not break the order of the rest.

        Ties are a valid order too: the mock's own trace has them and passes.
        """
        def mutate(tr):
            tr.turns[-1].retrieved_contexts[1].score = None
        self.assertEqual(self.breaking("typical_case", mutate), set())

    def test_rankings_over_different_sets(self):
        def mutate(tr):
            tr.turns[-1].rankings.hybrid.pop()
        self.assertEqual(self.breaking("typical_case", mutate), {"rankings"})

    def test_not_exposing_the_context(self):
        def mutate(tr):
            tr.turns[-1].context = None
        self.assertEqual(self.breaking("typical_case", mutate), {"context"})

    def test_reporting_more_time_than_was_measured(self):
        def mutate(tr):
            tr.turns[-1].total_duration_ms = tr.turns[-1].measured_duration_ms + 1000
        self.assertEqual(self.breaking("typical_case", mutate), {"durations"})


class PerCaseMetrics(unittest.TestCase):
    def test_retrieval_only_where_there_are_labels(self):
        self.assertIsNone(retrieval_metrics(cases()["missing_data"], mock_trace("missing_data")))
        m = retrieval_metrics(cases()["typical_case"], mock_trace("typical_case"))
        self.assertEqual(m["recall"], 1.0)
        self.assertLess(m["precision"], 1.0)

    def test_the_hybrid_order_puts_something_viable_first_and_the_semantic_one_does_not(self):
        m = ranking_metrics(cases()["typical_case"], mock_trace("typical_case"), seed())
        self.assertEqual(m["viable"], ["SAC-0388", "SAC-0451"])
        self.assertEqual(m["semantic"]["order"][0], "SAC-0417")
        self.assertIn(m["hybrid"]["order"][0], m["viable"])
        self.assertGreater(m["hybrid"]["utility_ndcg"], m["semantic"]["utility_ndcg"])

    def test_without_viable_items_utility_is_undefined(self):
        m = ranking_metrics(cases()["unmet_constraint"], mock_trace("unmet_constraint"), seed())
        self.assertEqual(m["viable"], [])
        self.assertIsNone(m["hybrid"]["utility_ndcg"])


class TheProfileChangesTheChoice(unittest.TestCase):
    """Review finding B2: the user id is an input, so personalization is testable."""

    def chosen(self, user_id):
        case = {**cases()["typical_case"]}
        case["input"] = {**case["input"], "user_id": user_id}
        trace = harness.run_case(MockAssistant(seed()), case)
        return trace.turns[-1].recommendation.products[0].id

    def test_each_user_gets_the_jacket_in_their_color(self):
        """U-2041 prefers blue and U-3187 prefers green."""
        self.assertEqual(self.chosen("U-2041"), "SAC-0388")
        self.assertEqual(self.chosen("U-3187"), "SAC-0451")


if __name__ == "__main__":
    unittest.main()
