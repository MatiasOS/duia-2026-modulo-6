"""Tests of src/rag/retriever.py with the deterministic fake embedder.

They check the plumbing (query, filters, contract objects, evidence flag), not the
quality of the real embeddings: that is ``test_real_retrieval.py``.
"""
import tempfile
import unittest
from pathlib import Path

try:
    import chromadb  # noqa: F401
except ImportError:  # pragma: no cover
    chromadb = None

from eval.contract import Context, RequestContext
from eval.seed import load
from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.corpus_index import CorpusIndex, documents_from_seed
from src.rag.retriever import (
    Retrieval,
    Retriever,
    build_query,
    event_phrase,
    facet_queries,
    garments_to_search,
)
from tests.infra.test_corpus_index import MODEL, fake_embedder


def night_wedding(**changes) -> RequestContext:
    values = dict(event="night_wedding", season="summer", sizes={"jacket": 50, "shirt": "M"}, budget=280000)
    values.update(changes)
    return RequestContext(**values)


class QueryTest(unittest.TestCase):
    def test_garments_start_with_the_jacket_then_the_other_sizes(self):
        self.assertEqual(garments_to_search(night_wedding()), ["jacket", "shirt"])
        self.assertEqual(garments_to_search(RequestContext()), ["jacket"])

    def test_a_garment_the_user_already_owns_is_not_searched(self):
        context = night_wedding(own_garments=["shirt"])
        self.assertEqual(garments_to_search(context), ["jacket"])

    def test_the_event_is_the_modeled_one_or_the_users_own_words(self):
        self.assertEqual(event_phrase(night_wedding()), "casamiento de noche")
        self.assertEqual(event_phrase(RequestContext(event="other"), "  recital de rock "), "recital de rock")
        self.assertEqual(event_phrase(RequestContext()), "")

    def test_the_query_says_what_for_when_and_with_what(self):
        context = night_wedding(own_garments=["trousers"], color="verde")
        self.assertEqual(
            build_query(context, own_descriptions=["pantalón negro de vestir"], with_own=True),
            "saco y camisa para casamiento de noche en verano con pantalón negro de vestir color verde",
        )

    def test_by_default_the_query_leaves_the_own_garments_out_as_the_retriever_does(self):
        context = night_wedding(own_garments=["trousers"])
        self.assertEqual(
            build_query(context, own_descriptions=["pantalón negro de vestir"]),
            "saco y camisa para casamiento de noche en verano",
        )

    def test_without_descriptions_the_query_names_the_own_garment_types(self):
        query = build_query(night_wedding(own_garments=["trousers", "shoes"]), with_own=True)
        self.assertIn("con pantalón y zapatos", query)

    def test_the_query_is_standalone(self):
        """The query is standalone.

        The context is accumulated by the agent: a later turn that only changes the color still
        names the event, the season and the garments.
        """
        query = build_query(night_wedding(color="verde"))
        for fragment in ("saco", "camisa", "casamiento de noche", "verano", "color verde"):
            self.assertIn(fragment, query)

    def test_an_empty_context_searches_for_a_jacket_only(self):
        self.assertEqual(build_query(RequestContext()), "saco")

    def test_one_question_per_facet(self):
        queries = facet_queries(night_wedding(own_garments=["trousers"]), own_descriptions=["pantalón negro"])
        self.assertEqual(queries, {
            "event": "casamiento de noche",
            "season": "qué telas usar en verano",
            "own:pantalón negro": "colores que combinan con pantalón negro",
        })
        self.assertEqual(facet_queries(RequestContext()), {})


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class RetrieveTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        data_dir = ROOT / "data"
        documents = documents_from_seed(seed_data.load_products(data_dir), seed_data.load_guides(data_dir))
        cls.index = CorpusIndex(Path(cls._tmp.name) / "chroma", MODEL, embedder=fake_embedder)
        cls.index.rebuild(documents)
        cls.seed = load()
        cls.jackets = {i for i, p in cls.seed.products.items() if p["type"] == "jacket"}
        cls.shirts = {i for i, p in cls.seed.products.items() if p["type"] == "shirt"}

    @classmethod
    def tearDownClass(cls):
        cls.index.close()
        cls._tmp.cleanup()

    def retriever(self, **options):
        return Retriever(self.index, **options)

    def test_search_returns_contract_contexts(self):
        hits = self.retriever().search("casamiento de noche", k=3, kind="guide")
        self.assertTrue(hits and all(isinstance(h, Context) and h.kind == "guide" for h in hits))
        self.assertTrue(all(h.score is not None for h in hits))

    def test_sheets_are_searched_once_per_garment(self):
        retrieval = self.retriever(sheets_per_garment=3).retrieve(night_wedding())
        ids = [c.id for c in retrieval.sheets]
        self.assertEqual(len([i for i in ids if i in self.jackets]), 3)
        self.assertEqual(len([i for i in ids if i in self.shirts]), 3)
        self.assertEqual(len(ids), 6)

    def test_without_a_shirt_size_only_jackets_are_retrieved(self):
        retrieval = self.retriever().retrieve(night_wedding(sizes={"jacket": 50}))
        self.assertTrue(retrieval.sheets and all(c.id in self.jackets for c in retrieval.sheets))

    def test_every_source_exists_in_the_corpus_with_its_kind(self):
        retrieval = self.retriever().retrieve(night_wedding(own_garments=["trousers"]))
        for source in retrieval.contexts:
            with self.subTest(id=source.id):
                self.assertEqual(self.seed.source_kind(source.id), source.kind)

    def every_facet(self) -> Retrieval:
        """One guide from the query, so the event and facet guides are added on top of it."""
        retriever = self.retriever(guides_per_query=1, facet_threshold=-1.0, evidence_threshold=-1.0)
        return retriever.retrieve(night_wedding(own_garments=["trousers"]))

    def similarity_to(self, query: str) -> dict[str, float]:
        return {c.id: c.score for kind in ("sheet", "guide") for c in self.retriever().search(query, 100, kind=kind)}

    def test_every_source_carries_its_similarity_to_the_query_closest_first(self):
        """``Context.score`` is the similarity to ``retrieval_query`` (CONTRACT.md), whatever search found it."""
        retrieval = self.every_facet()
        self.assertGreater(len(retrieval.guides), 1)
        expected = self.similarity_to(retrieval.query)
        for source in retrieval.contexts:
            with self.subTest(id=source.id):
                self.assertEqual(source.score, expected[source.id])
        scores = [c.score for c in retrieval.contexts]
        self.assertEqual(scores, sorted(scores, reverse=True))
        ids = [c.id for c in retrieval.contexts]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(retrieval.contexts), len(retrieval.sheets) + len(retrieval.guides))

    def test_a_facet_guide_keeps_the_score_of_its_own_question(self):
        """``FACET_THRESHOLD`` judges the short question, so the facet keeps that question's score."""
        season = self.every_facet().facet_guides["season"]
        closest = self.retriever().search("qué telas usar en verano", 1, kind="guide")[0]
        self.assertEqual((season.id, season.score), (closest.id, closest.score))

    def test_find_scores_one_source_against_a_query(self):
        query = "saco para casamiento de noche"
        guide = self.retriever().search(query, 100, kind="guide")[-1]
        found = self.retriever().find(query, guide.id, "guide")
        self.assertEqual((found.id, found.kind, found.score), (guide.id, "guide", guide.score))
        self.assertIsNone(self.retriever().find(query, "SAC-9999", "sheet"))

    def test_the_turns_query_leaves_the_own_garments_out_and_keeps_their_facet(self):
        context = night_wedding(own_garments=["trousers"])
        retrieval = self.retriever(facet_threshold=0.0).retrieve(context, own_descriptions=["pantalón negro de vestir"])
        self.assertNotIn("pantalón", retrieval.query)
        self.assertIn("own:pantalón negro de vestir", retrieval.facet_guides)

    def test_the_query_is_returned_for_the_trace(self):
        retrieval = self.retriever().retrieve(night_wedding())
        self.assertEqual(retrieval.query, build_query(night_wedding()))

    def test_the_guide_that_covers_the_event_is_always_among_the_guides(self):
        retrieval = self.retriever(guides_per_query=1).retrieve(night_wedding())
        closest_to_event = self.retriever().search("casamiento de noche", 1, kind="guide")[0]
        self.assertIn(closest_to_event.id, [g.id for g in retrieval.guides])
        self.assertEqual(retrieval.event_score, closest_to_event.score)

    def test_constraints_do_not_filter_the_candidates(self):
        """Constraints do not filter the candidates.

        The rankings must order the same candidates: size, budget, color and season are applied
        later, in the ranking stage.
        """
        everything = self.retriever(sheets_per_garment=100)
        for context in (
            night_wedding(),
            night_wedding(season="winter", budget=1, color="verde", sizes={"jacket": 56}),
        ):
            with self.subTest(context=context):
                ids = {c.id for c in everything.retrieve(context).sheets}
                self.assertEqual(ids & self.jackets, self.jackets)

    def test_evidence_follows_the_threshold(self):
        self.assertTrue(self.retriever(evidence_threshold=0.0).retrieve(night_wedding()).has_evidence)
        self.assertFalse(self.retriever(evidence_threshold=1.01).retrieve(night_wedding()).has_evidence)

    def test_an_event_in_the_users_words_is_searched_as_given(self):
        context = RequestContext(event="other", sizes={"jacket": 50})
        retrieval = self.retriever().retrieve(context, event_text="recital de rock")
        self.assertIn("recital de rock", retrieval.query)
        self.assertIsNotNone(retrieval.event_score)

    def test_facet_guides_are_retrieved_and_cleared_by_the_threshold(self):
        context = night_wedding(own_garments=["trousers"])
        everything = self.retriever(facet_threshold=-1.0, evidence_threshold=-1.0).retrieve(context)
        self.assertEqual(set(everything.facet_guides), {"event", "season", "own:pantalón"})
        retrieved = {g.id for g in everything.guides}
        self.assertTrue({g.id for g in everything.grounding_guides} <= retrieved)
        self.assertEqual(self.retriever(facet_threshold=1.01).retrieve(context).facet_guides, {})

    def test_without_evidence_the_event_covers_no_facet(self):
        retrieval = self.retriever(facet_threshold=-1.0, evidence_threshold=1.01).retrieve(night_wedding())
        self.assertNotIn("event", retrieval.facet_guides)

    def test_without_an_event_there_is_no_evidence(self):
        retrieval = self.retriever(evidence_threshold=0.0).retrieve(RequestContext(sizes={"jacket": 50}))
        self.assertIsNone(retrieval.event_score)
        self.assertFalse(retrieval.has_evidence)


if __name__ == "__main__":
    unittest.main()
