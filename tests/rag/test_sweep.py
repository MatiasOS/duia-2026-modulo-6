"""Tests of src/rag/sweep.py: the selection rules, and a whole run with the fake embedder."""
import json
import unittest

from src.infra.config import ROOT
from src.rag import sweep
from src.rag.retriever import OWN_GARMENT_QUESTION, SEASON_QUESTION, facet_queries
from src.rag.variants import GUIDE_VARIANTS, SHEET_VARIANTS
from tests.infra.test_corpus_index import MODEL, fake_embedder


class RuleTest(unittest.TestCase):
    def test_the_threshold_is_the_middle_of_the_widest_cheapest_run(self):
        scored = [(0.62, True), (0.40, False)]
        found = sweep.best_threshold(scored, thresholds=(0.38, 0.40, 0.45, 0.50, 0.55, 0.60, 0.65))
        self.assertEqual((found["from"], found["to"], found["threshold"], found["cost"]), (0.45, 0.60, 0.50, 0))

    def test_a_gain_with_every_difference_positive_has_an_interval_above_zero(self):
        found = sweep.bootstrap_interval([0.1, 0.2, 0.15, 0.1], resamples=500)
        self.assertGreater(found["low"], 0)
        self.assertLessEqual(found["low"], found["mean"])
        self.assertLessEqual(found["mean"], found["high"])

    def test_the_previous_facet_questions_are_part_of_the_grid(self):
        self.assertEqual(sweep.SEASON_QUESTIONS[0], SEASON_QUESTION)
        self.assertEqual(sweep.OWN_GARMENT_QUESTIONS[0], OWN_GARMENT_QUESTION)

    def test_the_default_facet_questions_are_the_ones_that_stayed(self):
        from eval.contract import RequestContext

        context = RequestContext(event="night_wedding", season="summer", own_garments=["trousers"])
        self.assertEqual(facet_queries(context)["season"], "qué telas usar en verano")
        self.assertEqual(facet_queries(context)["own:pantalón"], "colores que combinan con pantalón")


class PoolTest(unittest.TestCase):
    def test_the_best_pooled_combination_cites_most_parts_in_both_corpora(self):
        def row(per_query, cited):
            settings = {**sweep.previous_facet_settings(), "guides_per_query": per_query}
            return {**settings, "cited": cited, "cited_precision": 1.0, "extra_guides": 0.0}

        now = sweep.previous_facet_settings()["guides_per_query"]
        found = sweep.pooled_facets([[row(now, 0.5), row(1, 1.0)], [row(now, 0.9), row(1, 0.6)]])
        self.assertEqual((found["best"]["guides_per_query"], found["best"]["cited"]), (1, 0.8))
        self.assertEqual(found["previous"]["cited"], 0.7)


class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.whole = sweep.run_all(full_dir=ROOT / "data", seed_dir=ROOT / "data", embedder=fake_embedder, model=MODEL)
        cls.report = cls.whole["corpora"]["seed"]

    def test_every_experiment_covers_its_variants_and_picks_one(self):
        self.assertEqual(set(self.report["indexed_sheets"]["variants"]), set(SHEET_VARIANTS))
        self.assertEqual(set(self.report["indexed_guides"]["variants"]), set(GUIDE_VARIANTS))
        self.assertIn(self.report["indexed_sheets"]["chosen"], SHEET_VARIANTS)
        self.assertIn(self.report["indexed_guides"]["chosen"], GUIDE_VARIANTS)

    def test_nothing_is_measured_on_the_holdout(self):
        self.assertEqual(self.report["config"]["split"], "tune")

    def test_the_chosen_k_keeps_the_viability(self):
        for found in self.report["sheets_per_garment"].values():
            curve = found["viable"]
            self.assertGreaterEqual(curve[str(found["chosen"])], sweep.VIABLE_SHARE * curve[max(curve, key=int)])

    def test_the_candidate_is_measured_against_the_previous_retriever(self):
        candidate = self.whole["candidate"]
        self.assertEqual(set(candidate["measured"]), {"full", "seed"})
        self.assertEqual(set(candidate["measured"]["seed"]), {"previous", "candidate"})
        self.assertEqual(set(candidate["settings"]), {"evidence_threshold", *sweep.FACET_SETTINGS})
        self.assertEqual(candidate["measured"]["seed"]["previous"]["events"]["clear"]["rows"][0]["covered"],
                         candidate["measured"]["seed"]["candidate"]["events"]["clear"]["rows"][0]["covered"])

    def test_the_report_is_json(self):
        json.dumps(self.whole)


if __name__ == "__main__":
    unittest.main()
