import json
import unittest

from eval import harness
from eval.contract import Assistant, CaseTrace, Product
from eval.mock_adversary import MockAdversary
from eval.mock_assistant import MockAssistant
from eval.tests.doubles import Spy, cases, mock_trace


class RoundTrip(unittest.TestCase):
    def test_trace_survives_json(self):
        for case_id in cases():
            with self.subTest(case=case_id):
                trace = mock_trace(case_id)
                reloaded = CaseTrace.from_dict(json.loads(json.dumps(trace.to_dict())))
                self.assertEqual(reloaded, trace)

    def test_from_dict_rebuilds_products(self):
        trace = mock_trace("typical_case")
        reloaded = CaseTrace.from_dict(json.loads(json.dumps(trace.to_dict())))
        products = reloaded.turns[-1].recommendation.products
        self.assertTrue(products)
        self.assertTrue(all(isinstance(p, Product) for p in products))


class Interface(unittest.TestCase):
    def test_the_mocks_implement_assistant(self):
        self.assertIsInstance(MockAssistant(), Assistant)
        self.assertIsInstance(MockAdversary(), Assistant)

    def test_load_assistant_rejects_what_does_not_implement_the_contract(self):
        with self.assertRaises(TypeError):
            harness.load_assistant("eval.contract:DECISIONS")
        with self.assertRaises(ValueError):
            harness.load_assistant("eval.mock_assistant")

    def test_load_assistant_says_what_it_found(self):
        with self.assertRaises(TypeError) as caught:
            harness.load_assistant("eval.harness:importlib")
        self.assertIn("module", str(caught.exception))


class AntiLeak(unittest.TestCase):
    def test_the_assistant_only_receives_user_id_and_messages(self):
        for case in cases().values():
            with self.subTest(case=case["id"]):
                spy = Spy()
                trace = harness.run_case(spy, case)
                self.assertEqual(spy.user_ids, [case["input"]["user_id"]])
                self.assertEqual(spy.messages, case["input"]["messages"])
                self.assertEqual(len(trace.turns), len(case["input"]["messages"]))

    def test_the_harness_times_every_turn(self):
        trace = mock_trace("typical_case")
        self.assertTrue(all(t.measured_duration_ms is not None and t.measured_duration_ms >= 0 for t in trace.turns))


if __name__ == "__main__":
    unittest.main()
