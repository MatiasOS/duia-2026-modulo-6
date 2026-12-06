"""Tests of src/infra/corpus_index.py with a deterministic fake embedder.

They check the Chroma plumbing (ids, kinds, filters, cosine score, persistence,
model guard) without downloading a model. The real model is exercised in
``test_real_embeddings.py``.
"""
import math
import re
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

try:
    import chromadb  # noqa: F401
except ImportError:  # pragma: no cover
    chromadb = None

from eval.seed import load
from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.corpus_index import (
    COLLECTION_NAME,
    CorpusIndex,
    EmbeddingModelMismatchError,
    IndexNotBuiltError,
    SourceDocument,
    documents_from_seed,
)
from src.infra.representations import occasion_line
from tests.storage import model_download_fails

DIMENSIONS = 64
MODEL = "fake/bag-of-words"


def fake_embedder(texts: list[str]) -> list[list[float]]:
    """Bag of hashed words, L2-normalized: texts that share words are closer."""
    vectors = []
    for text in texts:
        vector = [0.0] * DIMENSIONS
        for word in re.findall(r"\w+", text.lower()):
            vector[zlib.crc32(word.encode("utf-8")) % DIMENSIONS] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        vectors.append([x / norm for x in vector])
    return vectors


def cosine(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


def stored_collection(test: unittest.TestCase, chroma_dir: Path):
    """The collection through Chroma's own client, to look at or damage what was stored."""
    client = chromadb.PersistentClient(path=str(chroma_dir), settings=chromadb.Settings(anonymized_telemetry=False))
    test.addCleanup(client.close)
    return client.get_collection(COLLECTION_NAME, embedding_function=None)


def closest(query: str, documents) -> dict[str, float]:
    """Document id -> cosine similarity of ``query`` with the closest of its vectors."""
    query_vector = fake_embedder([query])[0]
    return {d.id: max(cosine(query_vector, v) for v in fake_embedder(list(d.embedded))) for d in documents}


class SeveralVectorsTest(unittest.TestCase):
    """A source with several vectors is stored once per vector and returned once."""

    def setUp(self):
        if chromadb is None:
            self.skipTest("chromadb is not installed")
        self._tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self._tmp.cleanup)
        self.chroma_dir = Path(self._tmp.name) / "chroma"
        self.index = CorpusIndex(self.chroma_dir, MODEL, embedder=fake_embedder)
        self.addCleanup(self.index.close)
        self.documents = [
            SourceDocument("A", "sheet", "saco azul", {"kind": "sheet"}, ("saco azul", "boda nocturna elegante")),
            SourceDocument("B", "sheet", "camisa blanca", {"kind": "sheet"}),
            SourceDocument("C", "sheet", "pantalón gris", {"kind": "sheet"}),
        ]

    def test_the_count_is_of_sources(self):
        self.assertEqual(self.index.rebuild(self.documents), 3)
        self.assertEqual(self.index.count(), 3)

    def test_the_count_is_of_what_is_stored(self):
        self.index.rebuild(self.documents)
        stored_collection(self, self.chroma_dir).delete(where={"source": "B"})
        self.assertEqual(self.index.count(), 2)

    def test_a_source_is_found_by_any_of_its_vectors_and_returned_once_with_its_text(self):
        self.index.rebuild(self.documents)
        hits = self.index.search("boda nocturna elegante", 3)
        self.assertEqual([h.id for h in hits][0], "A")
        self.assertEqual(sorted(h.id for h in hits), ["A", "B", "C"])
        self.assertEqual(hits[0].text, "saco azul")
        self.assertAlmostEqual(hits[0].score, 1.0, places=3)

    def test_tied_sources_come_in_id_order(self):
        twins = [SourceDocument(i, "sheet", "saco azul", {"kind": "sheet"}) for i in ("Z", "M", "A")]
        self.index.rebuild(twins + self.documents[1:])
        self.assertEqual([h.id for h in self.index.search("saco azul", 3)], ["A", "M", "Z"])

    def test_k_counts_sources_not_vectors(self):
        self.index.rebuild(self.documents)
        self.assertEqual(len(self.index.search("saco azul boda", 2)), 2)

    def test_an_index_of_the_older_layout_asks_to_be_rebuilt(self):
        self.index.rebuild(self.documents)
        collection = stored_collection(self, self.chroma_dir)
        collection.modify(metadata={"embedding_model": MODEL, "note": "older layout"})
        with self.assertRaisesRegex(IndexNotBuiltError, "older layout"):
            self.index.count()


class DocumentsTest(unittest.TestCase):
    def setUp(self):
        self.products = seed_data.load_products(ROOT / "data")
        self.guides = seed_data.load_guides(ROOT / "data")
        self.documents = documents_from_seed(self.products, self.guides)

    def test_one_document_per_sheet_and_per_guide(self):
        self.assertEqual(len(self.documents), len(self.products) + len(self.guides))
        self.assertEqual(len({d.id for d in self.documents}), len(self.documents))

    def test_ids_and_kinds_match_the_seed(self):
        seed = load()
        for document in self.documents:
            with self.subTest(id=document.id):
                self.assertEqual(document.kind, seed.source_kind(document.id))
                self.assertEqual(document.metadata["kind"], document.kind)

    def test_sheet_text_is_the_description_and_guide_text_is_the_guide(self):
        seed = load()
        for document in self.documents:
            expected = seed.products[document.id]["description"] if document.kind == "sheet" else seed.guides[document.id]["text"]
            self.assertEqual(document.text, expected)

    def test_metadata_has_no_none_values(self):
        for document in self.documents:
            self.assertNotIn(None, document.metadata.values())


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class CorpusIndexTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.chroma_dir = Path(cls._tmp.name) / "chroma"
        products = seed_data.load_products(ROOT / "data")
        guides = seed_data.load_guides(ROOT / "data")
        cls.documents = documents_from_seed(products, guides)
        cls.index = CorpusIndex(cls.chroma_dir, MODEL, embedder=fake_embedder)
        cls.indexed = cls.index.rebuild(cls.documents)

    @classmethod
    def tearDownClass(cls):
        cls.index.close()
        cls._tmp.cleanup()

    def test_every_document_is_indexed(self):
        self.assertEqual(self.indexed, len(self.documents))
        self.assertEqual(self.index.count(), len(self.documents))

    def test_rebuilding_does_not_duplicate_documents(self):
        self.assertEqual(self.index.rebuild(self.documents), len(self.documents))

    def test_search_returns_the_closest_document_first(self):
        target = next(d for d in self.documents if d.id == "SAC-0388")
        hits = self.index.search(target.text, k=3)
        self.assertEqual(hits[0].id, "SAC-0388")
        self.assertEqual(hits[0].kind, "sheet")
        self.assertEqual(hits[0].text, target.text)

    def test_score_is_the_cosine_similarity_of_the_closest_vector(self):
        query = "saco azul liviano para verano"
        hits = self.index.search(query, k=len(self.documents))
        expected = closest(query, self.documents)
        self.assertEqual(len(hits), len(self.documents))
        for hit in hits:
            with self.subTest(id=hit.id):
                self.assertAlmostEqual(hit.score, expected[hit.id], places=3)

    def test_hits_come_ordered_by_decreasing_score(self):
        scores = [h.score for h in self.index.search("casamiento de noche", k=10)]
        self.assertEqual(scores, sorted(scores, reverse=True))

    def test_kind_filter_returns_only_that_kind(self):
        guides = self.index.search("casamiento de noche", k=len(self.documents), kind="guide")
        sheets = self.index.search("casamiento de noche", k=len(self.documents), kind="sheet")
        self.assertTrue(guides and all(h.kind == "guide" and h.id.startswith("GUIA-") for h in guides))
        self.assertTrue(sheets and all(h.kind == "sheet" for h in sheets))
        self.assertEqual(len(guides) + len(sheets), len(self.documents))

    def test_product_type_filter_keeps_only_that_garment(self):
        seed = load()
        jackets = self.index.search("saco", k=len(self.documents), product_type="jacket")
        self.assertEqual({h.id for h in jackets}, {i for i, p in seed.products.items() if p["type"] == "jacket"})

    def test_filters_can_be_combined(self):
        hits = self.index.search("camisa", k=len(self.documents), kind="sheet", product_type="shirt")
        self.assertTrue(hits and all(h.id.startswith("CAM-") for h in hits))
        self.assertEqual(self.index.search("camisa", k=5, kind="guide", product_type="shirt"), [])

    def test_asking_for_more_than_the_corpus_returns_everything(self):
        self.assertEqual(len(self.index.search("saco", k=1000)), len(self.documents))

    def test_the_index_persists_and_keeps_the_cosine_metric(self):
        reopened = CorpusIndex(self.chroma_dir, MODEL, embedder=fake_embedder)
        self.addCleanup(reopened.close)
        self.assertEqual(reopened.count(), len(self.documents))
        target = next(d for d in self.documents if d.id == "GUIA-07")
        hit = reopened.search(target.text, k=1)[0]
        self.assertEqual(hit.id, "GUIA-07")
        self.assertAlmostEqual(hit.score, 1.0, places=3)
        query = "saco azul liviano para verano"
        expected = closest(query, self.documents)
        for hit in reopened.search(query, k=len(self.documents)):
            with self.subTest(id=hit.id):
                self.assertAlmostEqual(hit.score, expected[hit.id], places=3)

    def test_opening_with_another_model_is_refused(self):
        other = CorpusIndex(self.chroma_dir, "another/model", embedder=fake_embedder)
        self.addCleanup(other.close)
        with self.assertRaises(EmbeddingModelMismatchError):
            other.count()


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class IndexLifecycleTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.chroma_dir = Path(tmp.name) / "chroma"
        self.documents = documents_from_seed(
            seed_data.load_products(ROOT / "data"), seed_data.load_guides(ROOT / "data")
        )

    def open_index(self, embedder=fake_embedder) -> CorpusIndex:
        index = CorpusIndex(self.chroma_dir, MODEL, embedder=embedder)
        self.addCleanup(index.close)
        return index

    def test_failed_rebuild_keeps_the_previous_documents(self):
        self.open_index().rebuild(self.documents)
        with self.assertRaises(OSError):
            self.open_index(model_download_fails).rebuild(self.documents)
        reopened = self.open_index()
        self.assertEqual(reopened.count(), len(self.documents))
        target = next(d for d in self.documents if d.id == "GUIA-07")
        self.assertEqual(reopened.search(target.text, k=1)[0].id, "GUIA-07")

    def test_rebuilding_with_other_data_forgets_what_is_gone(self):
        products = seed_data.load_products(ROOT / "data")
        guides = seed_data.load_guides(ROOT / "data")
        changed = next(p for p in products if p.get("occasions"))
        removed = next(p for p in products if p is not changed)
        gone_line = occasion_line(changed, changed["occasions"][0])
        index = self.open_index()

        def score(source_id: str) -> float:
            return next(h.score for h in index.search(gone_line, index.count()) if h.id == source_id)

        index.rebuild(documents_from_seed(products, guides))
        self.assertAlmostEqual(score(changed["id"]), 1.0, places=3)
        kept = [{**p, "occasions": p["occasions"][1:]} if p is changed else p for p in products if p is not removed]
        self.assertEqual(index.rebuild(documents_from_seed(kept, guides)), len(products) + len(guides) - 1)
        self.assertEqual(index.count(), len(products) + len(guides) - 1)
        self.assertNotIn(removed["id"], [h.id for h in index.search(removed["description"], index.count())])
        self.assertLess(score(changed["id"]), 0.999)

    def test_failed_first_build_leaves_no_index(self):
        index = self.open_index(model_download_fails)
        with self.assertRaises(OSError):
            index.rebuild(self.documents)
        with self.assertRaises(IndexNotBuiltError):
            index.count()
        external = chromadb.PersistentClient(
            path=str(self.chroma_dir), settings=chromadb.Settings(anonymized_telemetry=False)
        )
        self.addCleanup(external.close)
        self.assertEqual(list(external.list_collections()), [])

    def test_reading_an_unbuilt_index_names_the_build_command(self):
        index = self.open_index()
        with self.assertRaises(IndexNotBuiltError) as counted:
            index.count()
        with self.assertRaises(IndexNotBuiltError) as searched:
            index.search("casamiento de noche")
        self.assertIn("python -m src.infra.build", str(counted.exception))
        self.assertIn("python -m src.infra.build", str(searched.exception))

    def test_reading_an_empty_index_is_refused(self):
        index = self.open_index()
        self.assertEqual(index.rebuild([]), 0)
        with self.assertRaises(IndexNotBuiltError):
            index.count()
        with self.assertRaises(IndexNotBuiltError):
            index.search("saco")

    def test_a_delete_error_other_than_not_found_propagates(self):
        index = self.open_index()
        index.rebuild(self.documents)
        with mock.patch.object(index._client, "delete_collection", side_effect=RuntimeError("database is locked")):
            with self.assertRaises(RuntimeError):
                index.rebuild(self.documents)
        self.assertEqual(index.count(), len(self.documents))


if __name__ == "__main__":
    unittest.main()
