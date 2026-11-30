"""The Groq judge runner, without calling Groq: configuration, independence and the run report."""
import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eval import harness
from eval.judge import judge, run_judge
from eval.mock_assistant import assistant as mock_assistant
from eval.run_benchmark import load_cases
from eval.tests.doubles import FlakyLLM

CONFIG = {"judge_model": "j", "judge_temperature": 0, "agent_model": "a", "version": judge.VERSION}


def judge_reply(_prompt: str) -> str:
    return json.dumps({c: {"verdict": "yes", "reason": "ok"} for c in judge.CRITERIA})


def write_traces(results: Path, run_id: str, cases: list[dict]) -> None:
    """Write ``<results>/<run_id>/traces.json`` with the mock's trace of each case, at repetition 1."""
    runs = [
        {"case_id": c["id"], "repetition": 1, "trace": harness.run_case(mock_assistant, c).to_dict(), "error": None}
        for c in cases
    ]
    (results / run_id).mkdir(parents=True)
    (results / run_id / "traces.json").write_text(json.dumps(runs), encoding="utf-8")


def run_main(argv: list[str], llm, results: Path) -> int:
    """``run_judge.main(argv)`` on ``results``, with ``CONFIG`` as settings and ``llm`` as the Groq judge."""
    with mock.patch.object(run_judge, "RESULTS", results), \
            mock.patch.object(run_judge, "settings", return_value=CONFIG), \
            mock.patch.object(run_judge, "groq_llm", return_value=llm), \
            contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return run_judge.main(argv)


class ConfigurationTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ, {}, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        dotenv = mock.patch.object(run_judge, "_load_dotenv")
        dotenv.start()
        self.addCleanup(dotenv.stop)

    def test_the_judge_and_the_agent_are_configured_apart(self):
        os.environ.update({"JUDGE_MODEL": "openai/gpt-oss-120b", "AGENT_MODEL": "qwen/qwen3.8-27b"})
        config = run_judge.settings()
        self.assertEqual((config["judge_model"], config["agent_model"]), ("openai/gpt-oss-120b", "qwen/qwen3.8-27b"))
        run_judge.check_independence(config)

    def test_the_old_agent_variable_is_still_read(self):
        os.environ["GROQ_MODEL"] = "qwen/other"
        self.assertEqual(run_judge.settings()["agent_model"], "qwen/other")

    def test_a_judge_of_the_agents_family_is_refused(self):
        os.environ.update({"JUDGE_MODEL": "openai/gpt-oss-120b", "AGENT_MODEL": "openai/gpt-oss-20b"})
        with self.assertRaises(SystemExit):
            run_judge.check_independence(run_judge.settings())


class JudgeRunTest(unittest.TestCase):
    def setUp(self):
        self.results = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.results)

    def test_every_case_is_judged_and_reported(self):
        cases = load_cases()
        write_traces(self.results, "r1", cases)
        with mock.patch.object(run_judge, "RESULTS", self.results):
            result = run_judge.judge_run("r1", judge_reply, CONFIG)
        self.assertEqual([j["case_id"] for j in result["judged"]], [c["id"] for c in cases])
        report = run_judge.render(result)
        for case in cases:
            self.assertIn(f"`{case['id']}`", report)

    def test_a_malformed_reply_is_recorded_not_raised(self):
        write_traces(self.results, "r2", load_cases()[:1])
        with mock.patch.object(run_judge, "RESULTS", self.results):
            result = run_judge.judge_run("r2", lambda _: "not json", CONFIG)
        self.assertIsNone(result["judged"][0]["verdicts"])
        self.assertIn("no JSON", result["judged"][0]["error"])

    def test_an_api_error_keeps_the_verdicts_already_judged(self):
        cases, llm = load_cases(), FlakyLLM(4, RuntimeError("503 Service Unavailable"), judge_reply)
        write_traces(self.results, "r1", cases)
        with mock.patch.object(run_judge, "RESULTS", self.results):
            result = run_judge.judge_run("r1", llm, CONFIG)
        self.assertEqual(len(llm.prompts), 4)
        self.assertEqual([j["case_id"] for j in result["judged"]], [c["id"] for c in cases[:3]])
        self.assertTrue(all(j["verdicts"] for j in result["judged"]))
        self.assertEqual(result["cases"], len(cases))
        self.assertIn("503 Service Unavailable", result["error"])
        self.assertIn(result["error"], run_judge.render(result))

    def test_main_writes_a_partial_run_and_returns_1(self):
        write_traces(self.results, "r1", load_cases())
        llm = FlakyLLM(4, RuntimeError("503 Service Unavailable"), judge_reply)
        status = run_main(["--run-id", "r1"], llm, self.results)
        saved = json.loads((self.results / "r1" / "judge.json").read_text(encoding="utf-8"))
        self.assertEqual((status, len(saved["judged"])), (1, 3))
        self.assertIn("503 Service Unavailable", saved["error"])
        self.assertIn("503 Service Unavailable", (self.results / "r1" / "judge.md").read_text(encoding="utf-8"))

    def test_main_returns_1_unless_every_case_is_judged(self):
        for run_id, llm, expected in (("complete", judge_reply, 0), ("malformed", lambda _: "not json", 1)):
            with self.subTest(run=run_id):
                write_traces(self.results, run_id, load_cases())
                self.assertEqual(run_main(["--run-id", run_id], llm, self.results), expected)

    def test_main_writes_a_partial_calibration_and_returns_1(self):
        llm = FlakyLLM(4, RuntimeError("503 Service Unavailable"), judge_reply)
        status = run_main(["--calibrate"], llm, self.results)
        [saved] = (self.results / "judge").glob("calibration-*.json")
        data = json.loads(saved.read_text(encoding="utf-8"))
        self.assertEqual((status, data["judged"]), (1, 3))
        self.assertIn("503 Service Unavailable", data["error"])


if __name__ == "__main__":
    unittest.main()
