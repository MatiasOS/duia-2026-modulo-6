"""Tests of src/rag/hybrid.py with the deterministic fake embedder."""
import unittest

from src.infra import seed_data
from src.infra.config import ROOT
from src.rag.hybrid import BM25, HybridIndex, fuse, tokens
from src.rag.variants import VectorIndex
from tests.infra.test_corpus_index import fake_embedder


class TokensTest(unittest.TestCase):
    def test_accents_number_and_gender_do_not_separate_a_word(self):
        self.assertEqual(tokens("Zapatos marrones"), tokens("zapato marrón"))
        self.assertEqual(tokens("camisa negra"), tokens("Camisas negros"))

    def test_short_words_are_kept_whole(self):
        self.assertEqual(tokens("de dos días"), ["de", "dos", "dia"])


class BM25Test(unittest.TestCase):
    def setUp(self):
        self.lexical = BM25({"A": "saco negro de lana", "B": "saco azul de lino", "C": "camisa blanca"})

    def test_the_document_with_the_rare_word_scores_highest(self):
        scores = self.lexical.scores("saco de lino")
        self.assertGreater(scores["B"], scores["A"])
        self.assertNotIn("C", scores)

    def test_a_query_without_known_words_matches_nothing(self):
        self.assertEqual(self.lexical.scores("moño"), {})


class FuseTest(unittest.TestCase):
    def test_a_zero_weight_leaves_the_other_ranking(self):
        self.assertEqual(fuse([(["a", "b", "c"], 1.0), (["c", "b", "a"], 0.0)]), ["a", "b", "c"])

    def test_both_rankings_count(self):
        self.assertEqual(fuse([(["a", "b", "c"], 0.5), (["c"], 0.5)])[0], "c")


class HybridIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = seed_data.load_products(ROOT / "data")
        cls.guides = seed_data.load_guides(ROOT / "data")
        cls.vectors = VectorIndex(cls.products, cls.guides, fake_embedder)
        cls.texts = {p["id"]: p["description"] for p in cls.products}
        cls.texts.update({g["id"]: g["text"] for g in cls.guides})

    def search(self, weight, query="saco de terciopelo", **filters):
        return HybridIndex(self.vectors, self.texts, weight).search(query, 4, **filters)

    def test_without_lexical_weight_it_is_the_vector_search(self):
        self.assertEqual(self.search(0.0, kind="sheet"),
                         self.vectors.search("saco de terciopelo", 4, kind="sheet"))

    def test_the_lexical_side_brings_the_sheet_that_holds_the_word(self):
        self.assertIn("SAC-0602", [h.id for h in self.search(1.0, kind="sheet", product_type="jacket")])

    def test_the_score_stays_the_cosine_similarity(self):
        cosine = {h.id: h.score for h in self.vectors.search("saco de terciopelo", self.vectors.count())}
        for hit in self.search(0.7):
            self.assertEqual(hit.score, cosine[hit.id])


if __name__ == "__main__":
    unittest.main()
