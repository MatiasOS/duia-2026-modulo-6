"""Tests of src/rag/variants.py with the deterministic fake embedder."""
import tempfile
import unittest
from pathlib import Path

try:
    import chromadb  # noqa: F401
except ImportError:  # pragma: no cover
    chromadb = None

from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.corpus_index import CorpusIndex, documents_from_seed
from src.rag.variants import (
    GUIDE_VARIANTS,
    SHEET_VARIANTS,
    APPLIED_GUIDES,
    APPLIED_SHEETS,
    CachedEmbedder,
    VectorIndex,
    attribute_line,
    clauses,
    sentences,
)
from tests.infra.test_corpus_index import MODEL, fake_embedder


class TextTest(unittest.TestCase):
    def test_the_attributes_of_a_product_are_written_out(self):
        product = {"type": "jacket", "color_name": "gris", "season": "all", "occasions": ["office", "cocktail"]}
        self.assertEqual(
            attribute_line(product), "Saco color gris para oficina y entrevistas, cóctel. Temporada: verano e invierno."
        )

    def test_a_product_without_occasions_names_none(self):
        product = {"type": "shirt", "color_name": "rosa", "season": "summer"}
        self.assertEqual(attribute_line(product), "Camisa color rosa. Temporada: verano.")

    def test_sentences_and_clauses(self):
        self.assertEqual(sentences("Saco negro. Lana fría."), ["Saco negro", "Lana fría"])
        self.assertEqual(clauses("En verano: lino; nada de lana."), ["En verano", "lino", "nada de lana"])

    def test_every_variant_gives_every_source_some_text(self):
        data = ROOT / "data" / "full"
        for variants, sources in ((SHEET_VARIANTS, seed_data.load_products(data)),
                                  (GUIDE_VARIANTS, seed_data.load_guides(data))):
            for name, represent in variants.items():
                with self.subTest(variant=name):
                    self.assertTrue(all(represent(s) and all(represent(s)) for s in sources))


class CachedEmbedderTest(unittest.TestCase):
    def test_a_text_is_embedded_once(self):
        asked = []

        def embedder(texts):
            asked.extend(texts)
            return fake_embedder(texts)

        cached = CachedEmbedder(embedder)
        first = cached(["a b", "a b", "c"])
        self.assertEqual(first, cached(["a b", "a b", "c"]))
        self.assertEqual(asked, ["a b", "c"])


class VectorIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.products = seed_data.load_products(ROOT / "data")
        cls.guides = seed_data.load_guides(ROOT / "data")

    @unittest.skipIf(chromadb is None, "chromadb is not installed")
    def test_with_the_applied_texts_it_scores_like_the_applications_index(self):
        memory = VectorIndex(self.products, self.guides, fake_embedder, sheets=APPLIED_SHEETS,
                             guide_variant=APPLIED_GUIDES)
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            stored = CorpusIndex(Path(tmp) / "chroma", MODEL, embedder=fake_embedder)
            stored.rebuild(documents_from_seed(self.products, self.guides))
            try:
                for filters in ({"kind": "guide"}, {"kind": "sheet", "product_type": "shirt"}):
                    expected = stored.search("camisa para casamiento de noche", 5, **filters)
                    found = memory.search("camisa para casamiento de noche", 5, **filters)
                    with self.subTest(**filters):
                        for left, right in zip(found, expected, strict=True):
                            self.assertAlmostEqual(left.score, right.score, places=3)
            finally:
                stored.close()

    def test_several_vectors_give_one_hit_with_the_original_text(self):
        index = VectorIndex(self.products, self.guides, fake_embedder, sheets="description_and_occasions")
        hits = index.search("saco para casamiento de noche", index.count(), kind="sheet", product_type="jacket")
        jackets = [p for p in self.products if p["type"] == "jacket"]
        self.assertEqual(sorted(h.id for h in hits), sorted(p["id"] for p in jackets))
        self.assertEqual({h.text for h in hits}, {p["description"] for p in jackets})
        self.assertEqual([h.score for h in hits], sorted((h.score for h in hits), reverse=True))

    def test_a_source_scores_its_closest_vector(self):
        whole = VectorIndex(self.products, self.guides, fake_embedder)
        both = VectorIndex(self.products, self.guides, fake_embedder, guide_variant="text_and_clauses")
        query = "casamiento de noche"
        before = {h.id: h.score for h in whole.search(query, whole.count(), kind="guide")}
        for hit in both.search(query, both.count(), kind="guide"):
            self.assertGreaterEqual(hit.score, before[hit.id])


if __name__ == "__main__":
    unittest.main()
