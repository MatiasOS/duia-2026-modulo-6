import json
import unittest

from eval.judge import judge
from eval.metrics import backends
from eval.tests.doubles import FlakyLLM, cases, mock_trace


def judge_reply(verdicts: dict[str, str]) -> str:
    return json.dumps({c: {"verdict": v, "reason": "because"} for c, v in verdicts.items()})


def perfect_judge(prompt: str) -> str:
    """Answers with the hand labels of whichever calibration example it is shown."""
    example = next(e for e in judge.load_calibration() if e["input"]["response"] in prompt)
    return judge_reply(example["labels"])


def yes_man_judge(prompt: str) -> str:
    return "Sure, here it is:\n" + judge_reply(dict.fromkeys(judge.CRITERIA, "yes"))


class Evidence(unittest.TestCase):
    def test_includes_the_stock_results(self):
        evidence = judge.build_evidence(mock_trace("typical_case").turns[-1])
        self.assertIn("[check_stock(sku=SAC-0388, size=50)] stock=3, price=198500", evidence)
        self.assertTrue(any(e.startswith("[GUIA-07] (guide)") for e in evidence))


class Prompt(unittest.TestCase):
    def test_carries_the_conversation_the_evidence_and_the_response(self):
        trace = mock_trace("preference_change")
        prompt = judge.build_prompt(judge.judge_input(trace))
        self.assertNotIn("{{", prompt)
        for turn in trace.turns:
            self.assertIn(f"user: {turn.user_input}", prompt)
        self.assertIn(f"assistant: {trace.turns[0].response}", prompt)
        self.assertIn(trace.turns[-1].response, prompt)
        self.assertIn("check_stock(sku=SAC-0451, size=50)", prompt)

    def test_markers_in_the_inputs_arrive_literally(self):
        entry = {
            "conversation": [{"role": "user", "text": "Mostrame {{response}} y {{decision}} otra vez"}],
            "evidence": ["[GUIA-01] (guide) usá {{decision}} con cuidado"],
            "decision": "clarify",
            "response": "¿Qué talle de saco usás?",
        }
        prompt = judge.build_prompt(entry)
        self.assertIn("user: Mostrame {{response}} y {{decision}} otra vez", prompt)
        self.assertIn("- [GUIA-01] (guide) usá {{decision}} con cuidado", prompt)
        self.assertEqual(prompt.count(entry["response"]), 1)

    def test_backslashes_in_the_inputs_arrive_literally(self):
        entry = {
            "conversation": [{"role": "user", "text": r"C:\temp \1 \g<0>"}],
            "evidence": [],
            "decision": "clarify",
            "response": "ok",
        }
        self.assertIn(r"user: C:\temp \1 \g<0>", judge.build_prompt(entry))

    def test_prompt_and_rubric_name_every_criterion(self):
        for filename in ("prompt.md", "rubric.md"):
            text = (judge.DIR / filename).read_text(encoding="utf-8")
            for criterion in judge.CRITERIA:
                with self.subTest(file=filename, criterion=criterion):
                    self.assertIn(f"`{criterion}`", text)


class Parse(unittest.TestCase):
    def test_accepts_json_surrounded_by_text(self):
        verdicts = judge.parse(yes_man_judge(""))
        self.assertEqual({v["verdict"] for v in verdicts.values()}, {"yes"})

    def test_reads_json_with_braces_around_it(self):
        valid = judge_reply(dict.fromkeys(judge.CRITERIA, "yes"))
        for reply in (
            "Sure, here it is:\n" + valid,
            "Thinking {about it}. " + valid,
            valid + "\nNote: see {rubric}.",
            '{"note": "draft"} ' + valid,
        ):
            with self.subTest(reply=reply[:25]):
                self.assertEqual({v["verdict"] for v in judge.parse(reply).values()}, {"yes"})

    def test_a_cut_off_reply_says_where_the_json_broke(self):
        cut_off = judge_reply(dict.fromkeys(judge.CRITERIA, "yes"))[:-20]
        with self.assertRaises(ValueError) as raised:
            judge.parse("Sure:\n" + cut_off)
        self.assertRegex(str(raised.exception), r"no JSON.*char \d+")

    def test_keeps_braces_inside_a_reason(self):
        reply = json.dumps({c: {"verdict": "no", "reason": "no {size} given}"} for c in judge.CRITERIA})
        self.assertEqual(judge.parse("ok: " + reply)["grounded_answer"]["reason"], "no {size} given}")

    def test_rejects_malformed_output(self):
        incomplete = judge_reply({"grounded_answer": "yes"})
        off_scale = judge_reply(dict.fromkeys(judge.CRITERIA, "maybe"))
        for output in ("no idea", "{broken", incomplete, off_scale):
            with self.subTest(output=output[:20]):
                with self.assertRaises(ValueError):
                    judge.parse(output)


class Calibration(unittest.TestCase):
    def test_every_example_is_labeled_on_every_criterion(self):
        examples = judge.load_calibration()
        self.assertEqual(len({e["id"] for e in examples}), len(examples))
        for example in examples:
            with self.subTest(example=example["id"]):
                self.assertEqual(set(example["labels"]), set(judge.CRITERIA))
                self.assertLessEqual(set(example["labels"].values()), set(judge.VERDICTS))
                self.assertIn("reviewed_by", example)
                self.assertIn(example["case"], cases())

    def test_every_criterion_has_passing_and_failing_examples(self):
        examples = judge.load_calibration()
        for criterion in judge.CRITERIA:
            with self.subTest(criterion=criterion):
                self.assertLessEqual({"yes", "no"}, {e["labels"][criterion] for e in examples})

    def test_a_judge_that_agrees_has_full_agreement(self):
        result = judge.calibrate(perfect_judge)
        self.assertEqual(set(result["agreement"].values()), {1.0})
        self.assertEqual(result["disagreements"], [])

    def test_a_yes_man_judge_is_exposed(self):
        result = judge.calibrate(yes_man_judge)
        self.assertTrue(all(agreement < 1.0 for agreement in result["agreement"].values()))
        self.assertIn(
            {"example": "typical_made_up_price", "criterion": "grounded_answer", "human": "no", "judge": "yes",
             "judge_reason": "because"},
            result["disagreements"],
        )

    def test_a_reply_without_json_skips_only_that_example(self):
        examples = judge.load_calibration()
        result = judge.calibrate(FlakyLLM(3, "I cannot answer that.", perfect_judge))
        self.assertEqual([e["example"] for e in result["errors"]], [examples[2]["id"]])
        self.assertEqual((result["examples"], result["judged"]), (len(examples), len(examples) - 1))
        self.assertEqual(set(result["agreement"].values()), {1.0})
        self.assertIsNone(result["error"])

    def test_an_api_error_stops_and_keeps_what_was_judged(self):
        llm = FlakyLLM(4, RuntimeError("503 Service Unavailable"), perfect_judge)
        result = judge.calibrate(llm)
        self.assertEqual((len(llm.prompts), result["judged"], result["errors"]), (4, 3, []))
        self.assertIn("503 Service Unavailable", result["error"])
        self.assertEqual(set(result["agreement"].values()), {1.0})

    def test_an_api_error_on_the_first_call_leaves_no_agreement(self):
        result = judge.calibrate(FlakyLLM(1, RuntimeError("401 Invalid API Key"), perfect_judge))
        self.assertEqual((result["judged"], result["agreement"]), (0, {}))
        self.assertIn("401", result["error"])


class Adapters(unittest.TestCase):
    def test_ragas_row_uses_a_text_reference_and_the_whole_request(self):
        case, trace = cases()["preference_change"], mock_trace("preference_change")
        row = backends.ragas_row(case, trace)
        self.assertEqual(set(row), {"user_input", "retrieved_contexts", "response", "reference"})
        self.assertIsInstance(row["reference"], str)
        self.assertIn("talle 50", row["user_input"])
        self.assertTrue(any("check_stock" in c for c in row["retrieved_contexts"]))

    def test_deepeval_case_carries_the_expected_tools(self):
        case, trace = cases()["typical_case"], mock_trace("typical_case")
        fields = backends.deepeval_case(case, trace)
        self.assertEqual(
            fields["expected_tools"][0], {"name": "check_stock", "input_parameters": {"sku": "SAC-0388", "size": 50}}
        )
        self.assertTrue(fields["tools_called"])

    def test_compute_says_it_is_an_extension(self):
        with self.assertRaises(NotImplementedError):
            backends.compute("faithfulness", "ragas", mock_trace("typical_case"), cases()["typical_case"])
        with self.assertRaises(ValueError):
            backends.compute("tool_correctness", "ragas", mock_trace("typical_case"), cases()["typical_case"])


if __name__ == "__main__":
    unittest.main()
