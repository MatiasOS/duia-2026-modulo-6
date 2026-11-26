"""Tests of src/rag/evaluation.py (Recall@k and MRR, as in the Chroma notebook)."""
import unittest

from eval.contract import Context
from src.rag.evaluation import evaluate_retrieval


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


if __name__ == "__main__":
    unittest.main()
