"""Tests of src/rag/experiments.py with the deterministic fake embedder.

They check what the runner counts, not the quality of the real embeddings.
"""
import json
import tempfile
import unittest
from pathlib import Path

try:
    import chromadb  # noqa: F401
except ImportError:  # pragma: no cover
    chromadb = None

from src.agent import OutfitAssistant
from src.infra.config import ROOT
from src.rag import experiments
from src.rag.retriever import SHEETS_PER_GARMENT
from src.rag.tuning_set import HOLDOUT, TUNE
from tests.infra.test_corpus_index import MODEL, fake_embedder
from tests.storage import offline_storage


class AgentRuleTest(unittest.TestCase):
    def test_a_large_catalog_gets_a_fifth_of_it_per_garment(self):
        self.assertEqual(experiments.agent_sheets_per_garment(17), SHEETS_PER_GARMENT)
        self.assertEqual(experiments.agent_sheets_per_garment(200), 40)
        self.assertEqual(experiments.agent_sheets_per_garment(201), 41)

    @unittest.skipIf(chromadb is None, "chromadb is not installed")
    def test_it_is_the_rule_the_agent_loads_the_installed_catalog_with(self):
        """The rule is copied from ``src/agent/assistant.py``: this fails if the two drift apart."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            assistant = OutfitAssistant(settings=offline_storage(Path(folder), data_dir=ROOT / "data" / "full"),
                                        mode="off")
            try:
                self.assertEqual(assistant.retriever.sheets_per_garment,
                                 experiments.agent_sheets_per_garment(assistant.stock_counts["products"]))
            finally:
                assistant.close()


class MeanTest(unittest.TestCase):
    def test_undefined_values_are_left_out_and_counted(self):
        self.assertEqual(experiments.mean([1.0, None, 0.0]), {"mean": 0.5, "n": 2})
        self.assertEqual(experiments.mean([None]), {"mean": None, "n": 0})


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class RunTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = experiments.run(ROOT / "data", TUNE, model=MODEL, embedder=fake_embedder)

    def test_the_report_names_what_was_measured(self):
        config = self.report["config"]
        self.assertEqual((config["split"], config["data"], config["products"]), (TUNE, "data", 17))
        self.assertEqual(config["sheets_per_garment"], SHEETS_PER_GARMENT)

    def test_every_block_is_reported(self):
        self.assertEqual(set(self.report), {"config", "sheets", "guides", "facets", "events", "cost"})
        self.assertEqual(set(self.report["sheets"]), {"all", "agent", "ask", "casual"})
        self.assertIn("8", self.report["sheets"]["agent"]["at"])
        self.assertEqual(set(self.report["guides"]), {"queries", "recall@1", "recall@3", "mrr"})
        self.assertEqual(set(self.report["events"]), {"clear", "borderline"})

    def test_the_report_is_json(self):
        json.dumps(self.report)

    def test_the_holdout_is_measured_apart(self):
        held = experiments.run(ROOT / "data", HOLDOUT, model=MODEL, embedder=fake_embedder)
        self.assertNotEqual(held["guides"]["queries"], self.report["guides"]["queries"])

    def test_the_command_writes_the_report_and_leaves_storage_alone(self):
        before = sorted((ROOT / "storage").rglob("*")) if (ROOT / "storage").exists() else []
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "report.json"
            experiments.main(["--data", "data", "--out", str(out)], model=MODEL, embedder=fake_embedder)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["config"]["split"], TUNE)
        after = sorted((ROOT / "storage").rglob("*")) if (ROOT / "storage").exists() else []
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
