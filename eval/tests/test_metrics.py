import unittest

from eval import compare
from eval.contract import CaseTrace, Stage, Turn
from eval.metrics import deterministic as d
from eval.metrics import latency


class KendallTau(unittest.TestCase):
    def test_extremes(self):
        self.assertEqual(d.kendall_tau(list("abcd"), list("abcd")), 1.0)
        self.assertEqual(d.kendall_tau(list("abcd"), list("dcba")), -1.0)

    def test_computed_over_the_shared_items(self):
        self.assertEqual(d.kendall_tau(list("abcd"), ["a", "b", "x", "y"]), 1.0)
        self.assertEqual(d.kendall_tau(["a", "x", "b"], ["b", "y", "a"]), -1.0)

    def test_undefined_with_fewer_than_two_shared_items(self):
        self.assertIsNone(d.kendall_tau(list("abcd"), []))
        self.assertIsNone(d.kendall_tau(["a", "b"], ["a", "z"]))


class Ndcg(unittest.TestCase):
    RELEVANCE = {"a": 3.0, "b": 2.0, "c": 0.0}

    def test_ideal_and_worst_order(self):
        self.assertEqual(d.ndcg_at_k(["a", "b", "c"], self.RELEVANCE, 3), 1.0)
        self.assertLess(d.ndcg_at_k(["c", "b", "a"], self.RELEVANCE, 3), 1.0)

    def test_repeated_items_do_not_inflate(self):
        self.assertLessEqual(d.ndcg_at_k(["a", "a", "a"], self.RELEVANCE, 3), 1.0)

    def test_undefined_without_relevant_items(self):
        self.assertIsNone(d.ndcg_at_k(["a"], {"a": 0.0}, 3))


class Retrieval(unittest.TestCase):
    def test_recall_and_precision(self):
        self.assertEqual(d.recall_at_k(["a", "x", "b"], {"a", "b", "c"}, 3), 2 / 3)
        self.assertEqual(d.precision_at_k(["a", "x", "b"], {"a", "b", "c"}, 3), 2 / 3)
        self.assertEqual(d.reciprocal_rank(["x", "a"], {"a"}), 0.5)
        self.assertEqual(d.reciprocal_rank(["x"], {"a"}), 0.0)

    def test_reciprocal_rank_counts_distinct_ids(self):
        self.assertEqual(d.reciprocal_rank(["a", "a", "b"], {"b"}), 0.5)
        self.assertEqual(d.reciprocal_rank(["b", "b", "a"], {"b"}), 1.0)

    def test_undefined_cases(self):
        self.assertIsNone(d.recall_at_k(["a"], set(), 3))
        self.assertIsNone(d.precision_at_k(["a"], {"a"}, 0))


class FirstViable(unittest.TestCase):
    def test_leaves_out_queries_with_nothing_viable(self):
        results = [(["a", "b"], {"a"}), (["a", "b"], {"b"}), (["a", "b"], set())]
        self.assertEqual(d.first_viable_rate(results), 0.5)

    def test_undefined_when_no_query_has_viable_items(self):
        self.assertIsNone(d.first_viable_rate([(["a"], set())]))


class Spread(unittest.TestCase):
    def test_mean_and_range_of_the_values_that_exist(self):
        self.assertEqual(d.spread([0.5, 1.0, None]), {"mean": 0.75, "min": 0.5, "max": 1.0, "n": 2})

    def test_undefined_without_values(self):
        self.assertIsNone(d.spread([None]))
        self.assertIsNone(d.spread([]))


class Fairness(unittest.TestCase):
    def test_coverage_and_price_by_group(self):
        groups = d.fairness_by_group([("50", True, 100.0), ("50", False, None), ("54", False, None)])
        self.assertEqual(groups["50"], {"queries": 2, "coverage": 0.5, "avg_price": 100.0})
        self.assertEqual(groups["54"], {"queries": 1, "coverage": 0.0, "avg_price": None})


class Latency(unittest.TestCase):
    def test_times_by_case_adds_up_the_turns(self):
        trace = CaseTrace("x", [
            Turn(1, "a", stages=[Stage("retrieval", 100.0)], total_duration_ms=100.0, measured_duration_ms=110.0),
            Turn(2, "b", stages=[Stage("retrieval", 7.0)], total_duration_ms=7.0, measured_duration_ms=9.0),
        ])
        times = latency.times_by_case([trace])["x"]
        self.assertEqual(times, {"total_ms": 107.0, "measured_ms": 119.0, "stages": {"retrieval": 107.0}})

    def test_p95_only_with_enough_samples(self):
        self.assertIsNone(latency.stats([95.0, 105.0, 110.0])["p95"])
        self.assertEqual(latency.stats([float(i) for i in range(1, 101)])["p95"], 95.0)
        self.assertIsNone(latency.stats([]))

    def test_measured_is_none_if_a_turn_was_not_timed(self):
        self.assertIsNone(latency.measured_duration(CaseTrace("x", [Turn(1, "a")])))


class Agreement(unittest.TestCase):
    def test_undefined_pearson_is_not_nan(self):
        self.assertIsNone(compare.pearson([1, 1, 1, 1, 1], [0.9, 1, 0.8, 1, 1]))
        self.assertIsNone(compare.mean_abs_diff([1.0], [1.0, 2.0]))

    def test_with_few_cases_only_the_difference_is_reported(self):
        pair = compare.compare_scores({"faithfulness": {"ragas": [1, 0.5, 1, 0, 1], "custom": [1, 1, 1, 0, 0.5]}})
        self.assertEqual(pair["faithfulness"][0]["n"], 5)
        self.assertAlmostEqual(pair["faithfulness"][0]["mad"], 0.2)
        self.assertIsNone(pair["faithfulness"][0]["pearson"])

    def test_na_scores_are_dropped_pair_by_pair(self):
        out = compare.compare_scores(
            {"faithfulness": {"ragas": [1, None, 0.5], "deepeval": [0.5, 1, None], "custom": [1, 1, 1]}}
        )["faithfulness"]
        by_pair = {p["pair"]: p for p in out}
        self.assertEqual((by_pair["ragas vs deepeval"]["n"], by_pair["ragas vs deepeval"]["mad"]), (1, 0.5))
        self.assertEqual((by_pair["ragas vs custom"]["n"], by_pair["ragas vs custom"]["mad"]), (2, 0.25))
        self.assertEqual((by_pair["deepeval vs custom"]["n"], by_pair["deepeval vs custom"]["mad"]), (2, 0.25))

    def test_a_pair_without_common_cases_has_no_difference(self):
        [pair] = compare.compare_scores({"m": {"a": [1, None], "b": [None, 1]}})["m"]
        self.assertEqual((pair["n"], pair["mad"], pair["pearson"]), (0, None, None))


if __name__ == "__main__":
    unittest.main()
