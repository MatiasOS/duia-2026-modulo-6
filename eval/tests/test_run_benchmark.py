import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from eval import run_benchmark
from eval.tests import doubles


def run(*arguments: str) -> tuple[int, Path, str]:
    """Run the benchmark into a temp dir. Returns (exit code, output dir, stdout)."""
    output = Path(tempfile.mkdtemp(prefix="benchmark-"))
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        code = run_benchmark.main(["--output", str(output), "--run-id", "test", *arguments])
    return code, output, console.getvalue()


class Benchmark(unittest.TestCase):
    def test_the_mock_passes_and_leaves_the_evidence(self):
        """Each case records the four things the assignment asks to record per case."""
        code, output, console = run()
        self.assertEqual(code, 0)
        self.assertIn("RESULT: 5/5 cases passed", console)

        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["summary"]["cases_passed"], 5)
        for case in results["cases"]:
            self.assertTrue(case["input"]["messages"])
            self.assertTrue(case["expected"])
            self.assertTrue(case["observed"]["responses"][-1])
            self.assertTrue(case["repetitions"][0]["checks"])

        traces = json.loads((output / "traces.json").read_text(encoding="utf-8"))
        self.assertEqual(len(traces), 5)
        report = (output / "report.md").read_text(encoding="utf-8")
        for case in results["cases"]:
            self.assertIn(case["input"]["messages"][0], report)

    def test_the_adversary_fails_with_a_non_zero_exit_code(self):
        code, _, console = run("--assistant", "eval.mock_adversary:assistant")
        self.assertEqual(code, 1)
        self.assertIn("RESULT: 0/5 cases passed", console)

    def test_a_crashing_assistant_does_not_abort_the_run(self):
        code, output, console = run("--assistant", "eval.tests.doubles:crasher")
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: no connection to the LLM", console)
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(len(results["cases"]), 5)

    def test_each_case_runs_once_per_repetition(self):
        doubles.spy.user_ids.clear()
        code, output, _ = run("--assistant", "eval.tests.doubles:spy", "--repetitions", "2")
        self.assertEqual(code, 0)
        self.assertEqual(len(doubles.spy.user_ids), 5 * 2)
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertTrue(all(len(c["repetitions"]) == 2 for c in results["cases"]))


if __name__ == "__main__":
    unittest.main()
