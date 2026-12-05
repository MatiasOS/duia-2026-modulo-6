"""Tests of src/rag/sweep.py: the selection rules, and a whole run with the fake embedder."""
import json
import unittest

from src.infra import seed_data
from src.infra.config import ROOT
from src.rag import sweep, tuning_set
from src.rag.experiments import agent_sheets_per_garment, evaluate_facets
from src.rag.retriever import (
    FACET_THRESHOLD,
    GUIDES_PER_QUERY,
    OWN_GARMENT_QUESTION,
    SEASON_QUESTION,
    Retriever,
    facet_queries,
)
from src.rag.variants import APPLIED_GUIDES, APPLIED_SHEETS, GUIDE_VARIANTS, SHEET_VARIANTS, VectorIndex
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

    def test_a_combination_that_cites_nothing_has_no_precision_and_does_not_win(self):
        def row(per_query, cited, precision):
            settings = {**sweep.previous_facet_settings(), "guides_per_query": per_query}
            return {**settings, "cited": cited, "cited_precision": precision, "extra_guides": 0.0}

        now = sweep.previous_facet_settings()["guides_per_query"]
        found = sweep.pooled_facets([[row(now, 0.5, 0.8), row(1, 0.0, None)], [row(now, 0.5, None), row(1, 0.0, None)]])
        self.assertEqual((found["best"]["guides_per_query"], found["best"]["cited_precision"]), (now, 0.8))
        self.assertIsNone(found["top"][1]["cited_precision"])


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

    def test_the_facet_settings_are_also_measured_over_the_applied_retriever(self):
        applied = self.whole["applied_facets"]
        self.assertEqual({k: applied["pooled"]["previous"][k] for k in sweep.FACET_SETTINGS},
                         {"guides_per_query": GUIDES_PER_QUERY, "facet_threshold": FACET_THRESHOLD,
                          "season_question": SEASON_QUESTION, "own_garment_question": OWN_GARMENT_QUESTION})
        self.assertEqual(applied["pooled"]["combinations"], self.whole["pooled_facets"]["combinations"])
        products, guides = seed_data.load_products(ROOT / "data"), seed_data.load_guides(ROOT / "data")
        index = VectorIndex(products, guides, fake_embedder, sheets=APPLIED_SHEETS, guide_variant=APPLIED_GUIDES)
        retriever = Retriever(index, sheets_per_garment=agent_sheets_per_garment(len(products)))
        facets = [f for f in tuning_set.facet_requests({g["id"] for g in guides}) if f.split == tuning_set.TUNE]
        found = evaluate_facets(retriever, facets)
        measured = applied["by_corpus"]["seed"]["applied"]
        self.assertEqual({k: measured[k] for k in sweep.FACET_METRICS},
                         {k: found[k]["mean"] for k in sweep.FACET_METRICS})
        self.assertEqual(set(applied["by_corpus"]), {"full", "seed"})
        self.assertEqual({k: applied["by_corpus"]["seed"]["best"][k] for k in sweep.FACET_SETTINGS},
                         {k: applied["pooled"]["best"][k] for k in sweep.FACET_SETTINGS})

    def test_the_report_is_json(self):
        json.dumps(self.whole)


if __name__ == "__main__":
    unittest.main()
