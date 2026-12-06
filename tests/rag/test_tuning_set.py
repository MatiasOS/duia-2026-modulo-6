"""Tests of src/rag/tuning_set.py: the labeled set the retriever is tuned on."""
import unittest

from src.agent import rules
from src.infra import seed_data
from src.infra.config import ROOT
from src.rag.sample_queries import GUIDE_QUERIES
from src.rag.tuning_set import (
    HOLDOUT,
    HOLDOUT_SHARE,
    OCCASION_TEXT,
    TUNE,
    event_phrases,
    facet_requests,
    guide_queries,
    sheet_requests,
    split_keys,
)

SEED_DIR = ROOT / "data"
FULL_DIR = ROOT / "data" / "full"


def guide_ids(data_dir):
    return {guide["id"] for guide in seed_data.load_guides(data_dir)}


class SplitTest(unittest.TestCase):
    def test_a_keys_side_is_fixed_by_the_seed_and_the_key(self):
        keys = ["shirt|night_wedding|summer", "shirt|cocktail|summer"]
        self.assertEqual(split_keys(keys), {keys[0]: TUNE, keys[1]: HOLDOUT})

    def test_adding_a_key_does_not_move_the_others(self):
        keys = [f"key {n}" for n in range(40)]
        before = split_keys(keys)
        after = split_keys(["a new one", *keys])
        self.assertEqual({key: after[key] for key in keys}, before)

    def test_about_the_share_is_held_out(self):
        splits = split_keys(f"key {n}" for n in range(2000))
        held = sum(side == HOLDOUT for side in splits.values()) / len(splits)
        self.assertAlmostEqual(held, HOLDOUT_SHARE, delta=0.03)

    def test_a_cell_falls_on_the_same_side_in_both_corpora(self):
        sides = [{r.cell: r.split for r in sheet_requests(seed_data.load_products(d))} for d in (SEED_DIR, FULL_DIR)]
        common = set(sides[0]) & set(sides[1])
        self.assertTrue(common)
        self.assertEqual({c: sides[0][c] for c in common}, {c: sides[1][c] for c in common})


class SheetRequestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = {p["id"]: p for p in seed_data.load_products(FULL_DIR)}
        cls.requests = sheet_requests(list(cls.products.values()))

    def test_the_set_is_the_same_on_every_run(self):
        self.assertEqual(self.requests, sheet_requests(list(self.products.values())))

    def test_the_labels_follow_the_catalog(self):
        for request in self.requests:
            with self.subTest(request=request.key):
                self.assertTrue(request.relevant)
                self.assertLessEqual(request.viable, request.relevant)
                for sku in request.relevant:
                    product = self.products[sku]
                    self.assertEqual(product["type"], request.garment)
                    self.assertIn(request.occasion, product["occasions"])
                    self.assertIn(product["season"], (request.season, "all"))
                    if request.color:
                        self.assertEqual(product["color_name"], request.color)
                    self.assertEqual(request.grades[sku], max(request.grades.values()))
                for sku in request.viable:
                    self.assertGreater(self.products[sku]["stock"].get(request.size, 0), 0)
                    self.assertLessEqual(self.products[sku]["price"], request.budget)

    def test_something_is_viable_whenever_a_relevant_sheet_has_stock(self):
        for request in self.requests:
            if any(sum(self.products[sku]["stock"].values()) for sku in request.relevant):
                with self.subTest(request=request.key):
                    self.assertTrue(request.viable)

    def test_a_request_and_its_paraphrases_share_the_split(self):
        splits = {}
        for request in self.requests:
            base = (request.garment, request.occasion, request.season)
            splits.setdefault(base, set()).add(request.split)
            self.assertEqual(set(request.queries), {"agent", "ask", "casual"})
        self.assertTrue(all(len(found) == 1 for found in splits.values()))
        self.assertEqual({s for found in splits.values() for s in found}, {TUNE, HOLDOUT})

    def test_every_garment_and_occasion_of_the_catalog_is_asked_for(self):
        asked = {(r.garment, r.occasion) for r in self.requests}
        offered = {(p["type"], o) for p in self.products.values() for o in p["occasions"]}
        self.assertEqual(asked, offered)


class GuideSetTest(unittest.TestCase):
    def test_every_guide_of_both_corpora_has_queries(self):
        for data_dir in (SEED_DIR, FULL_DIR):
            ids = guide_ids(data_dir)
            with self.subTest(data=data_dir.name):
                self.assertEqual({q.guide_id for q in guide_queries(ids)}, ids)

    def test_the_queries_used_before_to_calibrate_stay_out_of_the_holdout(self):
        held = {q.query for q in guide_queries(guide_ids(FULL_DIR)) if q.split == HOLDOUT}
        self.assertTrue(held)
        self.assertFalse(held & {query for query, _ in GUIDE_QUERIES})

    def test_facets_require_only_guides_of_the_corpus(self):
        ids = guide_ids(SEED_DIR)
        requests = facet_requests(ids)
        self.assertTrue(requests)
        for request in requests:
            for alternatives in request.required:
                self.assertTrue(alternatives)
                self.assertLessEqual(set(alternatives), ids)

    def test_event_labels_depend_on_the_corpus(self):
        seed = {e.text: e for e in event_phrases(guide_ids(SEED_DIR))}
        full = {e.text: e for e in event_phrases(guide_ids(FULL_DIR))}
        self.assertFalse(seed["casamiento de día"].covered)
        self.assertTrue(full["casamiento de día"].covered)
        self.assertEqual({t: e.split for t, e in seed.items()}, {t: e.split for t, e in full.items()})

    def test_the_events_hold_enough_of_each_kind(self):
        events = event_phrases(guide_ids(FULL_DIR))
        self.assertGreaterEqual(sum(e.covered and not e.borderline for e in events), 15)
        self.assertGreaterEqual(sum(not e.covered and not e.borderline for e in events), 15)
        self.assertGreaterEqual(sum(e.borderline for e in events), 8)


class AgentFidelityTest(unittest.TestCase):
    def test_occasions_are_searched_with_the_agents_phrases(self):
        for occasion, phrase in rules.OCCASION_PHRASE.items():
            self.assertEqual(OCCASION_TEXT[occasion][1], phrase)


if __name__ == "__main__":
    unittest.main()
