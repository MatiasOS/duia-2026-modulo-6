"""Tests of src/rag/holdout.py: the acceptance rule, and a whole run with the fake embedder."""
import json
import unittest

from src.infra.config import ROOT
from src.rag import holdout
from tests.infra.test_corpus_index import MODEL, fake_embedder


def corpus(**pairs):
    changes = {change: {measure: (0.5, 0.5) for measure, _ in checks} for change, checks in holdout.CHECKS.items()}
    for key, pair in pairs.items():
        change, measure = key.split("__")
        changes[change][measure.replace("_at_", "@")] = pair
    return {"changes": changes}


class VerdictTest(unittest.TestCase):
    def test_equal_or_better_passes(self):
        found = holdout.verdict({"full": corpus(indexed_sheets__sheets_ndcg_at_8=(0.5, 0.9)), "seed": corpus()})
        self.assertTrue(all(v["passes"] for v in found.values()))

    def test_worse_in_one_corpus_rejects_the_change_only(self):
        found = holdout.verdict({"full": corpus(), "seed": corpus(facets__facets_cited=(0.8, 0.7))})
        self.assertFalse(found["facets"]["passes"])
        self.assertTrue(found["indexed_sheets"]["passes"])

    def test_a_higher_evidence_cost_is_worse(self):
        found = holdout.verdict({"full": corpus(guides_and_threshold__evidence_cost=(1, 2))})
        self.assertFalse(found["guides_and_threshold"]["passes"])

    def test_a_measure_without_requests_does_not_count(self):
        found = holdout.verdict({"seed": corpus(query_without_own__compatibility_ndcg_at_8=(None, None))})
        self.assertTrue(found["query_without_own"]["passes"])


class RunTest(unittest.TestCase):
    def test_every_change_gets_a_verdict_over_both_corpora(self):
        found = holdout.run(full_dir=ROOT / "data", seed_dir=ROOT / "data", embedder=fake_embedder, model=MODEL)
        self.assertEqual(found["config"]["split"], "holdout")
        self.assertEqual(set(found["verdict"]), set(holdout.CHECKS))
        holdout.sweep_rows_removed(found)
        json.dumps(found)
        self.assertIn("indexed_sheets", holdout.summary(found))


if __name__ == "__main__":
    unittest.main()
