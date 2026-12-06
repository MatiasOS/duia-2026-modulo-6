"""Tests of src/rag/sweep_search.py with the deterministic fake embedder."""
import json
import unittest
from unittest import mock

from src.infra import seed_data
from src.infra.config import ROOT
from src.rag import sweep_search, tuning_set
from tests.infra.test_corpus_index import MODEL, fake_embedder


class ProposalTest(unittest.TestCase):
    def test_the_search_experiments_start_from_what_the_first_ones_chose(self):
        report = json.loads((ROOT / "docs" / "rag_tuning" / "sweep.json").read_text(encoding="utf-8"))
        candidate = report["candidate"]
        self.assertEqual(candidate["sheets"], sweep_search.PROPOSED_SHEETS)
        self.assertEqual(candidate["guides"], sweep_search.PROPOSED_GUIDES)
        self.assertEqual(candidate["settings"], sweep_search.PROPOSED_SETTINGS)


class OutfitQueryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = seed_data.load_products(ROOT / "data" / "full")
        cls.requests = tuning_set.sheet_requests(cls.products)

    def queries(self, request):
        return sweep_search.outfit_queries(request, self.products)

    def test_the_set_is_the_same_on_every_run(self):
        self.assertEqual(self.queries(self.requests[0]), self.queries(self.requests[0]))

    def test_a_whole_outfit_names_two_garments_and_an_own_one(self):
        for request in self.requests[:20]:
            queries = self.queries(request)
            with self.subTest(request=request.key):
                self.assertIn(" y ", queries["turn"].split(" para ")[0])
                self.assertIn(" con ", queries["turn"])
                self.assertNotIn(" con ", queries["turn_without_own"])
                self.assertNotIn(" y ", queries["per_garment"].split(" para ")[0])

    def test_the_own_garment_is_not_one_being_searched(self):
        for request in self.requests[:20]:
            queries = self.queries(request)
            noun = sweep_search.GARMENT_NAME[request.garment]
            self.assertNotIn(f"con {noun}", queries["turn"])


class CombinationTest(unittest.TestCase):
    def test_a_recommended_color_earns_a_grade_and_the_own_garment_is_named_or_not(self):
        products = seed_data.load_products(ROOT / "data" / "full")
        request = next(r for r in tuning_set.sheet_requests(products) if r.garment == "jacket" and not r.color)
        graded, queries = sweep_search.combination(request, products)
        by_id = {p["id"]: p for p in products}
        self.assertTrue(graded.relevant)
        for sku in graded.relevant:
            self.assertIn(by_id[sku]["color_name"], ("azul", "gris", "verde"))
            self.assertIn(request.occasion, by_id[sku]["occasions"])
        self.assertIn("pantalón negro de vestir", queries["turn"])
        self.assertNotIn("pantalón", queries["turn_without_own"])


class RuleTest(unittest.TestCase):
    def test_a_comparison_without_requests_leaves_its_measures_undefined(self):
        report = sweep_search.compare({"turn": [], "turn_without_own": []}, "turn")
        found = report["turn_without_own"]
        self.assertEqual(found["queries"], 0)
        self.assertIsNone(found["recall@12"]["mean"])
        self.assertIsNone(found["ndcg@8"]["mean"])
        self.assertIsNone(found["gain"]["ndcg@8"]["low"])

    def test_the_gains_resample_cells_not_each_color_of_them(self):
        products, guides = seed_data.load_products(ROOT / "data"), seed_data.load_guides(ROOT / "data")
        requests = tuning_set.sheet_requests(products)
        with mock.patch.object(sweep_search, "bootstrap_interval", wraps=sweep_search.bootstrap_interval) as resampled:
            sweep_search.query_variants(products, guides, requests, fake_embedder, "proposed")
        self.assertLess(len({r.cell for r in requests}), len(requests))
        self.assertEqual({len(call.args[0]) for call in resampled.call_args_list}, {len({r.cell for r in requests})})

    def test_dropping_the_own_garments_must_not_lose_on_the_compatibility_requests(self):
        def found(low, recall):
            return {"gain": {"recall@12": {"low": low}, "ndcg@8": {"low": low}}, "recall@12": {"mean": recall}}

        def compatibility(without):
            return {"turn": {"ndcg@8": {"mean": 0.8}}, "turn_without_own": {"ndcg@8": {"mean": without}}}

        report = {"turn": found(0.0, 0.5), "turn_without_own": found(0.1, 0.8), "expansion": found(0.1, 0.7)}
        self.assertEqual(sweep_search.choose_query(report, compatibility(0.7)), "expansion")
        self.assertEqual(sweep_search.choose_query(report, compatibility(0.8)), "turn_without_own")
        self.assertEqual(sweep_search.choose_query(report, compatibility(None)), "turn_without_own")


class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = sweep_search.run(ROOT / "data", fake_embedder)

    def test_every_weight_and_variant_is_measured(self):
        for base in ("previous", "proposed"):
            self.assertEqual(set(self.report["hybrid_sheets"][base]["weights"]),
                             {str(w) for w in sweep_search.LEXICAL_WEIGHTS})
            self.assertEqual(set(self.report["queries"][base]["variants"]), set(sweep_search.QUERY_VARIANTS))
        self.assertEqual(set(self.report["hybrid_guides"]), {"previous", "proposed"})

    def test_a_zero_weight_and_the_turn_query_gain_nothing_over_themselves(self):
        self.assertEqual(self.report["hybrid_sheets"]["proposed"]["weights"]["0.0"]["gain"]["recall@12"]["mean"], 0)
        self.assertEqual(self.report["queries"]["proposed"]["variants"]["turn"]["gain"]["recall@12"]["mean"], 0)

    def test_the_report_is_json(self):
        json.dumps(self.report)

    def test_the_command_runs_both_corpora(self):
        found = sweep_search.run_all(full_dir=ROOT / "data", seed_dir=ROOT / "data", embedder=fake_embedder,
                                     model=MODEL)
        self.assertEqual(set(found), {"full", "seed"})
        self.assertIn("hybrid", sweep_search.summary(found))


if __name__ == "__main__":
    unittest.main()
