"""Smoke tests of the RAG index with the real embedding model.

They are slower than the rest: the first run downloads the model from Hugging
Face (the next ones use the local cache). They are skipped when the libraries
are missing or the model cannot be loaded (for example, offline on the first
run). The queries are ours, written for this check; they are not the benchmark
cases (``eval/fixtures/`` is the evaluation's ground truth).
"""
import tempfile
import unittest
from pathlib import Path

try:
    import chromadb  # noqa: F401
    import sentence_transformers  # noqa: F401
except ImportError:  # pragma: no cover
    sentence_transformers = None

from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import CorpusIndex, SentenceTransformerEmbedder, documents_from_seed


@unittest.skipIf(sentence_transformers is None, "chromadb or sentence-transformers is not installed")
class RealEmbeddingsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.embedder = SentenceTransformerEmbedder(DEFAULT_EMBEDDING_MODEL)
        try:
            cls.dimensions = len(cls.embedder(["probe"])[0])
        except Exception as error:  # offline on the first run, or a broken cache
            raise unittest.SkipTest(f"embedding model not available: {error}")
        cls._tmp = tempfile.TemporaryDirectory()
        data_dir = ROOT / "data"
        documents = documents_from_seed(seed_data.load_products(data_dir), seed_data.load_guides(data_dir))
        cls.index = CorpusIndex(Path(cls._tmp.name) / "chroma", DEFAULT_EMBEDDING_MODEL, embedder=cls.embedder)
        cls.index.rebuild(documents)
        cls.total = len(documents)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "index"):
            cls.index.close()
            cls._tmp.cleanup()

    def test_the_model_has_384_dimensions(self):
        self.assertEqual(self.dimensions, 384)

    def test_every_document_is_indexed(self):
        self.assertEqual(self.index.count(), self.total)

    def test_a_dark_summer_jacket_query_finds_the_navy_tropical_jacket(self):
        hits = self.index.search("saco azul oscuro liviano para verano", k=3, product_type="jacket")
        self.assertIn("SAC-0388", [h.id for h in hits])

    def test_a_winter_query_finds_the_wool_jacket_first(self):
        hits = self.index.search("saco de invierno de lana", k=3, product_type="jacket")
        self.assertEqual(hits[0].id, "SAC-0187")

    def test_the_product_type_filter_excludes_other_garments(self):
        hits = self.index.search("camisa clara para casamiento de noche", k=self.total, product_type="shirt")
        self.assertTrue(hits and all(h.id.startswith("CAM-") for h in hits))

    def test_guides_are_found_by_a_spanish_question(self):
        night = self.index.search("¿qué me pongo para un casamiento de noche?", k=1, kind="guide")
        colors = self.index.search("qué colores combinan con pantalón negro", k=1, kind="guide")
        self.assertEqual(night[0].id, "GUIA-07")
        self.assertEqual(colors[0].id, "GUIA-12")

    def test_scores_tell_a_covered_event_from_an_uncovered_one(self):
        covered = self.index.search("¿qué me pongo para un casamiento de noche?", k=1, kind="guide")[0].score
        uncovered = self.index.search("gala de disfraces espacial en la playa", k=1, kind="guide")[0].score
        self.assertGreater(covered, uncovered)


if __name__ == "__main__":
    unittest.main()
