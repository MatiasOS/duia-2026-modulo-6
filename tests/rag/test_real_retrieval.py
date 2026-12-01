"""Retriever checks with the real embedding model, over our own labeled queries.

Slower than the rest: the first run downloads the model (later runs use the local
cache). Skipped when the libraries are missing or the model cannot be loaded
(offline on the first run, or with a broken cache). The queries are in
``src/rag/sample_queries.py``: written for this check, not the benchmark cases.

The bounds are looser than what was measured (docs/RAG.md) so a small change in
the library versions does not break them, but tight enough to catch a retriever that
stopped finding the guides, or an evidence threshold that no longer separates the
covered events from the uncovered ones.
"""
import tempfile
import unittest
from pathlib import Path

try:
    import chromadb  # noqa: F401
    import sentence_transformers  # noqa: F401
except ImportError:  # pragma: no cover
    sentence_transformers = None

from eval.contract import RequestContext
from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import CorpusIndex, SentenceTransformerEmbedder, documents_from_seed
from src.rag.evaluation import evaluate_retrieval
from src.rag.evidence import EVIDENCE_THRESHOLD
from src.rag.retriever import Retriever
from src.rag.sample_queries import COVERED_EVENTS, GUIDE_QUERIES, SHEET_QUERIES, UNCOVERED_EVENTS


@unittest.skipIf(sentence_transformers is None, "chromadb or sentence-transformers is not installed")
class RealRetrievalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        embedder = SentenceTransformerEmbedder(DEFAULT_EMBEDDING_MODEL)
        try:
            embedder(["probe"])
        except Exception as error:
            raise unittest.SkipTest(f"embedding model not available: {error}") from error
        cls._tmp = tempfile.TemporaryDirectory()
        data_dir = ROOT / "data"
        documents = documents_from_seed(seed_data.load_products(data_dir), seed_data.load_guides(data_dir))
        cls.index = CorpusIndex(Path(cls._tmp.name) / "chroma", DEFAULT_EMBEDDING_MODEL, embedder=embedder)
        cls.index.rebuild(documents)
        cls.retriever = Retriever(cls.index)

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "index"):
            cls.index.close()
            cls._tmp.cleanup()

    def test_the_guides_are_found_by_a_spanish_question(self):
        queries = [q for q, _ in GUIDE_QUERIES]
        gold = [g for _, g in GUIDE_QUERIES]
        metrics = evaluate_retrieval(lambda q, k: self.retriever.search(q, k, kind="guide"), queries, gold, k=3)
        self.assertGreaterEqual(metrics["recall@k"], 0.9)
        self.assertGreaterEqual(metrics["mrr"], 0.85)

    def test_the_sheets_are_found_with_the_garment_filter(self):
        hits, reciprocal = 0, 0.0
        for query, gold, garment in SHEET_QUERIES:
            ids = [c.id for c in self.retriever.search(query, 3, kind="sheet", product_type=garment)]
            if gold in ids:
                hits += 1
                reciprocal += 1 / (ids.index(gold) + 1)
        self.assertGreaterEqual(hits / len(SHEET_QUERIES), 0.9)
        self.assertGreaterEqual(reciprocal / len(SHEET_QUERIES), 0.75)

    def test_the_threshold_separates_the_clear_events(self):
        for event in COVERED_EVENTS:
            with self.subTest(covered=event):
                score = self.retriever.search(event, 1, kind="guide")[0].score
                self.assertGreaterEqual(score, EVIDENCE_THRESHOLD)
        for event in UNCOVERED_EVENTS:
            with self.subTest(uncovered=event):
                score = self.retriever.search(event, 1, kind="guide")[0].score
                self.assertLess(score, EVIDENCE_THRESHOLD)

    def test_a_night_wedding_request_retrieves_its_guide_and_has_evidence(self):
        context = RequestContext(
            event="night_wedding", season="summer", sizes={"jacket": 50, "shirt": "M"}, own_garments=["trousers"]
        )
        retrieval = self.retriever.retrieve(context, own_descriptions=["pantalón negro de vestir"])
        self.assertTrue(retrieval.has_evidence)
        self.assertEqual(retrieval.guides[0].id, "GUIA-07")
        self.assertTrue({c.id[:3] for c in retrieval.sheets} <= {"SAC", "CAM"})

    def test_each_facet_finds_its_guide(self):
        """Each facet finds its guide.

        The whole request as one query misses the season and black-trousers guides; one question
        per facet finds them (docs/RAG.md, "Guías por faceta").
        """
        context = RequestContext(event="night_wedding", season="summer", sizes={"jacket": 50},
                                 own_garments=["trousers"])
        retrieval = self.retriever.retrieve(context, own_descriptions=["pantalón negro de vestir"])
        found = {facet: guide.id for facet, guide in retrieval.facet_guides.items()}
        self.assertEqual(found, {"event": "GUIA-07", "season": "GUIA-03", "own:pantalón negro de vestir": "GUIA-12"})

    def test_an_event_the_guides_do_not_cover_has_no_evidence(self):
        context = RequestContext(event="other", sizes={"jacket": 50})
        retrieval = self.retriever.retrieve(context, event_text="un recital de rock")
        self.assertFalse(retrieval.has_evidence)


if __name__ == "__main__":
    unittest.main()
