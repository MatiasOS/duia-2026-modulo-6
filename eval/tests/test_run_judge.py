"""The Groq judge runner, without calling Groq: configuration, independence and the run report."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from eval import harness
from eval.judge import judge, run_judge
from eval.mock_assistant import assistant as mock_assistant
from eval.run_benchmark import load_cases


def judge_reply(_prompt: str) -> str:
    return json.dumps({c: {"verdict": "yes", "reason": "ok"} for c in judge.CRITERIA})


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
    def test_every_case_is_judged_and_reported(self):
        cases = load_cases()
        runs = [
            {"case_id": c["id"], "repetition": 1, "trace": harness.run_case(mock_assistant, c).to_dict(), "error": None}
            for c in cases
        ]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "r1").mkdir()
            (Path(tmp) / "r1" / "traces.json").write_text(json.dumps(runs), encoding="utf-8")
            with mock.patch.object(run_judge, "RESULTS", Path(tmp)):
                result = run_judge.judge_run("r1", judge_reply, {"judge_model": "j", "judge_temperature": 0,
                                                                "agent_model": "a", "version": judge.VERSION})
        self.assertEqual([j["case_id"] for j in result["judged"]], [c["id"] for c in cases])
        report = run_judge.render(result)
        for case in cases:
            self.assertIn(f"`{case['id']}`", report)

    def test_a_malformed_reply_is_recorded_not_raised(self):
        case = load_cases()[0]
        runs = [{"case_id": case["id"], "repetition": 1, "trace": harness.run_case(mock_assistant, case).to_dict(),
                 "error": None}]
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "r2").mkdir()
            (Path(tmp) / "r2" / "traces.json").write_text(json.dumps(runs), encoding="utf-8")
            with mock.patch.object(run_judge, "RESULTS", Path(tmp)):
                result = run_judge.judge_run("r2", lambda _: "not json", {"judge_model": "j", "judge_temperature": 0,
                                                                          "agent_model": "a", "version": "1"})
        self.assertIsNone(result["judged"][0]["verdicts"])
        self.assertIn("no JSON", result["judged"][0]["error"])


if __name__ == "__main__":
    unittest.main()
