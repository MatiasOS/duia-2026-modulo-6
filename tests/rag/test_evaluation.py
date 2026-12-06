"""Tests of src/rag/evaluation.py: the metrics of the Chroma notebook and of Class 5, slide 15."""
import unittest

from eval.contract import Context
from eval.metrics import deterministic
from src.rag.evaluation import (
    evaluate_retrieval,
    evidence_errors,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
    viable_at_k,
)


def ranking(*ids):
    return [Context(id=i, kind="guide", text="", score=1.0) for i in ids]


class EvaluateRetrievalTest(unittest.TestCase):
    def test_recall_and_mrr_over_known_positions(self):
        """Recall@k and MRR over known positions.

        Query a has its correct source first, b second, and c not in the top 3.
        """
        rankings = {"a": ranking("G1", "G2", "G3"), "b": ranking("G9", "G2", "G3"), "c": ranking("G5", "G6", "G7")}
        metrics = evaluate_retrieval(lambda q, k: rankings[q][:k], ["a", "b", "c"], ["G1", "G2", "G4"], k=3)
        self.assertAlmostEqual(metrics["recall@k"], 2 / 3)
        self.assertAlmostEqual(metrics["mrr"], (1 + 1 / 2 + 0) / 3)

    def test_k_limits_what_counts_as_found(self):
        search = lambda q, k: ranking("G9", "G1")[:k]  # noqa: E731
        self.assertEqual(evaluate_retrieval(search, ["a"], ["G1"], k=1), {"recall@k": 0.0, "mrr": 0.0})
        self.assertEqual(evaluate_retrieval(search, ["a"], ["G1"], k=2), {"recall@k": 1.0, "mrr": 0.5})

    def test_the_queries_and_the_labels_must_match(self):
        with self.assertRaises(ValueError):
            evaluate_retrieval(lambda q, k: [], ["a", "b"], ["G1"])

    def test_there_must_be_queries(self):
        with self.assertRaises(ValueError):
            evaluate_retrieval(lambda q, k: [], [], [])


class RankingMetricsTest(unittest.TestCase):
    ranked = ["A", "B", "C", "D"]

    def test_precision_counts_the_relevant_share_of_the_top_k(self):
        self.assertEqual(precision_at_k(self.ranked, {"A", "C"}, 2), 0.5)
        self.assertIsNone(precision_at_k(self.ranked, {"A"}, 0))

    def test_recall_is_undefined_without_relevant_items(self):
        self.assertEqual(recall_at_k(self.ranked, {"C", "Z"}, 3), 0.5)
        self.assertIsNone(recall_at_k(self.ranked, set(), 3))

    def test_ndcg_rewards_the_higher_grade_first(self):
        grades = {"A": 2, "B": 1}
        self.assertEqual(ndcg_at_k(["A", "B"], grades, 2), 1.0)
        self.assertLess(ndcg_at_k(["B", "A"], grades, 2), 1.0)
        self.assertIsNone(ndcg_at_k(["A"], {"A": 0}, 2))

    def test_ndcg_discounts_by_position_and_counts_the_relevant_it_missed(self):
        """Worked by hand: gain = grade, discount = log2(position + 1), over the ideal order."""
        self.assertAlmostEqual(ndcg_at_k(["B", "A"], {"A": 2, "B": 1}, 2), 0.8597, places=4)
        self.assertAlmostEqual(ndcg_at_k(["A"], {"A": 1, "B": 1}, 2), 0.6131, places=4)

    def test_viable_at_k_asks_only_whether_something_can_be_bought(self):
        self.assertEqual(viable_at_k(self.ranked, {"C"}, 3), 1.0)
        self.assertEqual(viable_at_k(self.ranked, {"D"}, 3), 0.0)
        self.assertIsNone(viable_at_k(self.ranked, set(), 3))

    def test_the_definitions_are_the_evaluations(self):
        """Same name, same number: the tuning cannot drift from ``eval/metrics``."""
        ranked, relevant, grades = ["A", "B", "A", "C"], {"B", "C"}, {"B": 2, "C": 1}
        for k in (1, 2, 3, 5):
            with self.subTest(k=k):
                self.assertEqual(precision_at_k(ranked, relevant, k), deterministic.precision_at_k(ranked, relevant, k))
                self.assertEqual(recall_at_k(ranked, relevant, k), deterministic.recall_at_k(ranked, relevant, k))
                self.assertEqual(ndcg_at_k(ranked, grades, k), deterministic.ndcg_at_k(ranked, grades, k))
        self.assertEqual(reciprocal_rank(ranked, relevant), deterministic.reciprocal_rank(ranked, relevant))


class EvidenceErrorsTest(unittest.TestCase):
    def test_false_with_and_without_evidence_are_counted_apart(self):
        scored = [(0.7, True), (0.4, True), (0.6, False), (0.1, False)]
        errors = evidence_errors(scored, threshold=0.55)
        self.assertEqual(errors["false_evidence"], 1)
        self.assertEqual(errors["missed_evidence"], 1)
        self.assertEqual(errors["accuracy"], 0.5)
        self.assertEqual(errors["cost"], 3)

    def test_there_must_be_events(self):
        with self.assertRaises(ValueError):
            evidence_errors([], threshold=0.55)


if __name__ == "__main__":
    unittest.main()
