"""The hand-written ground truth agrees with the seed and with the oracle.

Double entry: ``cases.json`` is written by hand (ADR-0003) and the oracle
derives the same facts from ``data/``. If they disagree, one of them is wrong.
"""
import unittest

from eval import oracle
from eval.contract import CONSTRAINTS, DECISIONS, EVENTS, GARMENTS, SEASONS, SLOTS
from eval.tests.doubles import cases, seed

COMMON_KEYS = {"decisions", "expected_tools", "reference_answer", "note"}
"""Keys any ``expected`` may have. Every key of ``expected`` is read by a check, a metric
or an adapter.
"""
KEYS_BY_DECISION = {
    "recommend": {"products", "total", "acceptable", "citations", "relevant_contexts", "relevance"},
    "ask_change": {"acceptable_constraints", "preferred_constraint", "relevant_contexts", "relevance"},
    "clarify": {"missing"},
    "no_evidence": set(),
}
"""Further keys an ``expected`` may have, by its final decision."""

GARMENT_IN_MESSAGES = {"trousers": "pantalón", "shoes": "zapatos", "jacket": "saco", "shirt": "camisa"}
"""How each garment is named in the (Spanish) user messages."""


class Schema(unittest.TestCase):
    def test_the_five_case_types_of_the_assignment(self):
        types = {c["type"] for c in cases().values()}
        self.assertEqual(
            types, {"typical", "missing_data", "insufficient_evidence", "unmet_constraint", "preference_change"}
        )

    def test_expected_has_no_decorative_fields(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                expected = case["expected"]
                final = expected["decisions"][-1]
                self.assertLessEqual(set(expected), COMMON_KEYS | KEYS_BY_DECISION[final])
                self.assertIn("reference_answer", expected)

    def test_one_expected_decision_per_message(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                decisions = case["expected"]["decisions"]
                self.assertEqual(len(decisions), len(case["input"]["messages"]))
                self.assertLessEqual(set(decisions), set(DECISIONS))

    def test_context_uses_the_contract_vocabulary(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                context = case["context"]
                self.assertEqual(set(context), set(SLOTS))
                self.assertIn(context["event"], EVENTS)
                self.assertIn(context["season"], (*SEASONS, None))
                self.assertLessEqual(set(context["own_garments"]), set(GARMENTS))
                self.assertLessEqual(set(context["sizes"] or {}), set(GARMENTS))

    def test_user_exists_or_is_new(self):
        for case in cases().values():
            user_id = case["input"]["user_id"]
            self.assertTrue(user_id is None or user_id in seed().users, case["id"])


class AntiLeak(unittest.TestCase):
    """Whatever the reference context states must be said in the messages."""

    def test_the_reference_context_is_in_the_messages(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                text = " ".join(case["input"]["messages"]).lower()
                context = case["context"]
                for garment, size in (context["sizes"] or {}).items():
                    self.assertIn(GARMENT_IN_MESSAGES[garment], text)
                    self.assertRegex(text, rf"\b{str(size).lower()}\b")
                if context["budget"] is not None:
                    self.assertIn(f"{context['budget']:,}".replace(",", "."), text)
                if context["color"] is not None:
                    self.assertIn(context["color"], text)
                for garment in context["own_garments"]:
                    self.assertIn(GARMENT_IN_MESSAGES[garment], text)


class AgainstTheOracle(unittest.TestCase):
    def test_acceptable_are_exactly_the_viable_combinations(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                viable = {frozenset(c) for c in oracle.viable_combinations(seed(), case["context"])}
                acceptable = {frozenset(c) for c in case["expected"].get("acceptable", [])}
                if case["expected"]["decisions"][-1] == "no_evidence":
                    self.assertEqual(viable, set(), "the catalog cannot vouch for an event without evidence")
                self.assertEqual(acceptable, viable)

    def test_the_preferred_one_is_acceptable_and_matches_the_seed(self):
        for case in cases().values():
            expected = case["expected"]
            if "products" not in expected:
                continue
            with self.subTest(case=case["id"]):
                self.assertIn(
                    frozenset(p["id"] for p in expected["products"]), {frozenset(c) for c in expected["acceptable"]}
                )
                for p in expected["products"]:
                    self.assertEqual(p["price"], seed().products[p["id"]]["price"])
                    self.assertEqual(p["stock"], seed().stock(p["id"], p["size"]))
                self.assertEqual(expected["total"], sum(p["price"] for p in expected["products"]))
                pairs = [(p["id"], p["size"]) for p in expected["products"]]
                self.assertEqual(oracle.combination_problems(seed(), case["context"], pairs), [])

    def test_acceptable_constraints_are_the_blocking_ones(self):
        for case in cases().values():
            expected = case["expected"]
            if expected["decisions"][-1] != "ask_change":
                continue
            with self.subTest(case=case["id"]):
                blocking = oracle.blocking_constraints(seed(), case["context"])
                self.assertEqual(sorted(expected["acceptable_constraints"]), sorted(blocking))
                self.assertIn(expected["preferred_constraint"], expected["acceptable_constraints"])
                self.assertLessEqual(set(blocking), set(CONSTRAINTS))

    def test_labels_point_at_the_corpus(self):
        for case in cases().values():
            expected = case["expected"]
            with self.subTest(case=case["id"]):
                for source in expected.get("citations", []) + expected.get("relevant_contexts", []):
                    self.assertIsNotNone(seed().source_kind(source), source)
                self.assertLessEqual(set(expected.get("citations", [])), set(expected.get("relevant_contexts", [])))

    def test_relevance_covers_every_jacket(self):
        jackets = {i for i, p in seed().products.items() if p["type"] == oracle.SEARCHED_GARMENT}
        for case in cases().values():
            if "relevance" in case["expected"]:
                with self.subTest(case=case["id"]):
                    self.assertEqual(set(case["expected"]["relevance"]), jackets)


if __name__ == "__main__":
    unittest.main()
