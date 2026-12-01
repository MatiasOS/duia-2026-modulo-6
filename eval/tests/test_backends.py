"""compute(): the custom column, the n/a rules and the scorer seam."""
from __future__ import annotations

import unittest

from eval.metrics import backends, deterministic
from eval.tests.doubles import cases, mock_trace

NO_SCORER_CALL = ("faithfulness", "context_precision", "context_recall")


class SpyScorer:
    def __init__(self, value: float = 0.75) -> None:
        self.value = value
        self.calls: list[tuple[str, dict]] = []

    def __call__(self, metric: str, inputs: dict) -> float:
        self.calls.append((metric, inputs))
        return self.value


def verdict(answer: str) -> dict:
    return {"grounded_answer": {"verdict": answer, "reason": "r"}}


class Matrix(unittest.TestCase):
    def test_the_matrix_lists_only_what_is_implemented(self):
        self.assertEqual(
            backends.METRIC_BACKENDS,
            {
                "faithfulness": ["ragas", "deepeval", "custom"],
                "answer_relevancy": ["ragas", "deepeval"],
                "context_precision": ["ragas", "deepeval", "custom"],
                "context_recall": ["ragas", "deepeval", "custom"],
                "tool_correctness": ["deepeval", "custom"],
            },
        )


class Custom(unittest.TestCase):
    def setUp(self):
        self.case, self.trace = cases()["typical_case"], mock_trace("typical_case")

    def test_custom_faithfulness_reads_grounded_answer(self):
        def score(verdicts):
            return backends.compute("faithfulness", "custom", self.trace, self.case, verdicts=verdicts)

        self.assertEqual(score(verdict("yes")).value, 1.0)
        self.assertEqual(score(verdict("no")).value, 0.0)
        na = score(verdict("na"))
        self.assertIsNone(na.value)
        self.assertIn("na", na.reason)
        missing = score(None)
        self.assertIsNone(missing.value)
        self.assertEqual(missing.reason, "the judge gave no verdict")
        self.assertTrue(missing.error)
        self.assertFalse(na.error)

    def test_custom_context_metrics_are_the_id_precision_and_recall(self):
        expected = deterministic.retrieval_metrics(self.case, self.trace)
        for metric, key in (("context_precision", "precision"), ("context_recall", "recall")):
            got = backends.compute(metric, "custom", self.trace, self.case).value
            self.assertIsNotNone(got)
            self.assertEqual(got, expected[key])

    def test_without_relevant_contexts_the_custom_context_metrics_are_na_not_zero(self):
        case, trace = cases()["missing_data"], mock_trace("missing_data")
        for metric in ("context_precision", "context_recall"):
            score = backends.compute(metric, "custom", trace, case)
            self.assertIsNone(score.value)
            self.assertIn("relevant_contexts", score.reason)

    def test_custom_tool_correctness_follows_the_expected_tools_check(self):
        self.assertEqual(backends.compute("tool_correctness", "custom", self.trace, self.case).value, 1.0)
        self.trace.turns[-1].tool_calls = []
        self.assertEqual(backends.compute("tool_correctness", "custom", self.trace, self.case).value, 0.0)
        case, trace = cases()["insufficient_evidence"], mock_trace("insufficient_evidence")
        self.assertIsNone(backends.compute("tool_correctness", "custom", trace, case).value)


class Frameworks(unittest.TestCase):
    def test_without_contexts_the_framework_metrics_are_na_and_the_scorer_is_not_called(self):
        case, trace = cases()["typical_case"], mock_trace("typical_case")
        trace.turns[-1].retrieved_contexts = []
        trace.turns[-1].tool_calls = []
        for backend in ("ragas", "deepeval"):
            spy = SpyScorer()
            for metric in NO_SCORER_CALL:
                score = backends.compute(metric, backend, trace, case, scorer=spy)
                self.assertIsNone(score.value)
                self.assertIn("no retrieved contexts", score.reason)
            self.assertEqual(spy.calls, [])
            self.assertEqual(backends.compute("answer_relevancy", backend, trace, case, scorer=spy).value, 0.75)
            self.assertEqual(len(spy.calls), 1)

    def test_without_relevant_contexts_the_context_metrics_are_na_for_every_backend_and_the_scorer_is_not_called(self):
        for case_id in ("missing_data", "insufficient_evidence"):
            case, trace = cases()[case_id], mock_trace(case_id)
            for backend in ("ragas", "deepeval"):
                spy = SpyScorer()
                for metric in ("context_precision", "context_recall"):
                    score = backends.compute(metric, backend, trace, case, scorer=spy)
                    self.assertIsNone(score.value, (case_id, backend, metric))
                    self.assertEqual(score.reason, "the case has no relevant_contexts")
                    self.assertFalse(score.error)
                self.assertEqual(spy.calls, [])
                for metric in ("faithfulness", "answer_relevancy"):
                    self.assertEqual(backends.compute(metric, backend, trace, case, scorer=spy).value, 0.75)
                self.assertEqual([m for m, _ in spy.calls], ["faithfulness", "answer_relevancy"])

    def test_each_framework_gets_its_own_input(self):
        case, trace = cases()["typical_case"], mock_trace("typical_case")
        ragas, deepeval = SpyScorer(), SpyScorer()
        backends.compute("faithfulness", "ragas", trace, case, scorer=ragas)
        backends.compute("faithfulness", "deepeval", trace, case, scorer=deepeval)
        self.assertEqual(ragas.calls, [("faithfulness", backends.ragas_row(case, trace))])
        self.assertEqual(deepeval.calls, [("faithfulness", backends.deepeval_case(case, trace))])

    def test_a_nan_is_na_with_its_reason(self):
        case, trace = cases()["typical_case"], mock_trace("typical_case")
        score = backends.compute("answer_relevancy", "ragas", trace, case, scorer=SpyScorer(float("nan")))
        self.assertIsNone(score.value)
        self.assertTrue(score.error)
        self.assertIn("NaN", score.reason)

    def test_a_scorer_without_a_score_is_an_error(self):
        case, trace = cases()["typical_case"], mock_trace("typical_case")
        score = backends.compute("answer_relevancy", "ragas", trace, case, scorer=SpyScorer(None))
        self.assertIsNone(score.value)
        self.assertTrue(score.error)
        self.assertIn("no score", score.reason)


class ScoreBackend(unittest.TestCase):
    def test_a_builder_that_raises_makes_every_score_an_error(self):
        all_cases = cases()
        traces = [mock_trace(case_id) for case_id in all_cases]

        def build():
            raise ImportError("no module named ragas")

        scores = backends.score_backend("ragas", traces, all_cases, {}, build)
        expected = [m for m, names in backends.METRIC_BACKENDS.items() if "ragas" in names]
        self.assertEqual(set(scores), set(all_cases))
        for by_metric in scores.values():
            self.assertEqual(list(by_metric), expected)
            for score in by_metric.values():
                self.assertEqual(score, backends.Score(None, "ImportError: no module named ragas", error=True))


if __name__ == "__main__":
    unittest.main()
