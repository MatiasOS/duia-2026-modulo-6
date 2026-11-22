"""The SQLite base as the stock tool of the contract, checked by the evaluation itself.

The evaluation's mock assistant answers ``check_stock`` from the in-memory seed.
Here the same mock answers it from the SQLite base instead, and the benchmark
cases are replayed through the evaluation's own harness. The contract
invariants about products and stock calls (docs/CONTRACT.md, invariants 6 and
7) must hold exactly as they do with the seed.

This test belongs to ``tests/``, not to ``src/``: reading the cases is the
evaluator's side of the work (AGENTS.md, hard rule 2 is about ``src/``).
"""
import tempfile
import unittest
from pathlib import Path

from eval.contract import STOCK_TOOL, ToolCall
from eval.harness import run_case
from eval.metrics.checks import hard_checks_pass
from eval.metrics.conformance import check_conformance
from eval.mock_assistant import MockAssistant
from eval.run_benchmark import load_cases
from eval.seed import load
from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.stock_db import StockDB, build_stock_db


class StockBackedMock(MockAssistant):
    """The evaluation's mock, with the stock tool answered by the SQLite base."""

    def __init__(self, stock_db: StockDB) -> None:
        super().__init__()
        self._stock_db = stock_db

    def _check_stock(self, sku: str, size) -> ToolCall:
        result = self._stock_db.check_stock(sku, size)
        return ToolCall(name=STOCK_TOOL, arguments={"sku": sku, "size": size}, result=result)


class StockToolConformsToTheContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        db_path = Path(cls._tmp.name) / "outfit.db"
        build_stock_db(db_path, seed_data.load_products(ROOT / "data"))
        cls.stock_db = StockDB(db_path)
        cls.assistant = StockBackedMock(cls.stock_db)
        cls.seed = load()
        cls.cases = load_cases()

    @classmethod
    def tearDownClass(cls):
        cls.stock_db.close()
        cls._tmp.cleanup()

    def test_every_benchmark_case_conforms_with_the_sqlite_stock_tool(self):
        for case in self.cases:
            with self.subTest(case=case["id"]):
                trace = run_case(self.assistant, case)
                checks = check_conformance(case["input"]["messages"], trace, self.seed)
                failed = {name: c["detail"] for name, c in checks.items() if c["hard"] and not c["passed"]}
                self.assertEqual(failed, {})
                self.assertTrue(hard_checks_pass(checks))

    def test_recommendations_are_backed_by_calls_to_the_sqlite_tool(self):
        calls = []
        for case in self.cases:
            trace = run_case(self.assistant, case)
            calls += [c for turn in trace.turns for c in turn.tool_calls]
        self.assertTrue(calls)
        for call in calls:
            self.assertEqual(call.name, STOCK_TOOL)
            self.assertEqual(call.result, self.stock_db.check_stock(**call.arguments))


if __name__ == "__main__":
    unittest.main()
