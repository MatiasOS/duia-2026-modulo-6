import contextlib
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import asdict
from pathlib import Path

from eval import run_benchmark
from eval.contract import Turn
from eval.tests import doubles


def run(test: unittest.TestCase, *arguments: str) -> tuple[int, Path, str]:
    """Run the benchmark into a temp dir that ``test`` removes when it finishes.

    Returns (exit code, output dir, stdout).
    """
    output = Path(tempfile.mkdtemp(prefix="benchmark-"))
    test.addCleanup(shutil.rmtree, output, ignore_errors=True)
    console = io.StringIO()
    with contextlib.redirect_stdout(console):
        code = run_benchmark.main(["--output", str(output), "--run-id", "test", *arguments])
    return code, output, console.getvalue()


class RunCleanupTest(unittest.TestCase):
    def test_run_removes_its_output_folder(self):
        inner = unittest.TestCase()
        _, output, _ = run(inner, "--assistant", "eval.tests.doubles:crasher")
        self.assertTrue(output.exists())
        inner.doCleanups()
        self.assertFalse(output.exists())


class FrameworkImportTest(unittest.TestCase):
    def test_the_benchmark_imports_neither_framework(self):
        output = tempfile.mkdtemp(prefix="benchmark-")
        self.addCleanup(shutil.rmtree, output, ignore_errors=True)
        script = (
            "import sys\n"
            "from eval import run_benchmark\n"
            f"code = run_benchmark.main(['--output', {output!r}, '--run-id', 't'])\n"
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ragas', 'deepeval')))\n"
            "raise SystemExit(code)\n"
        )
        done = subprocess.run(
            [sys.executable, "-c", script], cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.strip().splitlines()[-1], "[]")


def null_response(turn: Turn) -> None:
    turn.response = None


def sku_as_list(turn: Turn) -> None:
    for call in turn.tool_calls:
        call.arguments["sku"] = [call.arguments["sku"]]


def null_tool_result(turn: Turn) -> None:
    for call in turn.tool_calls:
        call.result = None


def unknown_stage_key(turn: Turn) -> None:
    turn.stages = [{**asdict(stage), "model": "x"} for stage in turn.stages]


def null_stage_duration(turn: Turn) -> None:
    for stage in turn.stages:
        stage.duration_ms = None


def null_semantic_ranking(turn: Turn) -> None:
    if turn.rankings is not None:
        turn.rankings.semantic = None


def missing_as_set(turn: Turn) -> None:
    turn.missing = set(turn.missing)


def lone_surrogate_response(turn: Turn) -> None:
    turn.response = "half an emoji \ud83d"


def cost_known_on_the_first_turn_only(turn: Turn) -> None:
    turn.usage = {"cost_usd": 0.01 if turn.turn_id == 1 else None}


def no_decision(turn: Turn) -> None:
    turn.decision = None


def one_llm_error(turn: Turn) -> None:
    turn.usage = {"llm_errors": 1}


def other_viable_shirt(turn: Turn) -> None:
    """Recommend another shirt that is viable, with its real stock and price: only soft checks notice."""
    seed = doubles.seed()
    stock, price = seed.stock("CAM-1150", "M"), seed.products["CAM-1150"]["price"]
    for call in turn.tool_calls:
        if call.arguments.get("sku") == "CAM-1102":
            call.arguments["sku"], call.result = "CAM-1150", {"stock": stock, "price": price}
    if turn.recommendation is not None:
        for product in turn.recommendation.products:
            if product.id == "CAM-1102":
                product.id, product.stock, product.price = "CAM-1150", stock, price
        turn.recommendation.total = sum(p.price for p in turn.recommendation.products)


def results_of(output: Path) -> dict:
    return json.loads((output / "results.json").read_text(encoding="utf-8"))


def report_of(output: Path) -> str:
    return (output / "report.md").read_text(encoding="utf-8")


MALFORMED = [
    ("response=None", null_response, "AttributeError"),
    ("sku is a list", sku_as_list, "TypeError"),
    ("result=None", null_tool_result, "TypeError"),
    ("unknown Stage key", unknown_stage_key, "TypeError"),
    ("duration_ms=None", null_stage_duration, "TypeError"),
    ("rankings.semantic=None", null_semantic_ranking, "TypeError"),
    ("missing is a set", missing_as_set, "TypeError"),
    ("lone surrogate in response", lone_surrogate_response, "UnicodeEncodeError"),
]
"""Each corruption is applied to every turn of the first case; the exception it raises downstream."""


class Benchmark(unittest.TestCase):
    def test_the_mock_passes_and_leaves_the_evidence(self):
        """Each case records the four things the assignment asks to record per case."""
        code, output, console = run(self)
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
        code, _, console = run(self, "--assistant", "eval.mock_adversary:assistant")
        self.assertEqual(code, 1)
        self.assertIn("RESULT: 0/5 cases passed", console)

    def test_a_crashing_assistant_does_not_abort_the_run(self):
        code, output, console = run(self, "--assistant", "eval.tests.doubles:crasher")
        self.assertEqual(code, 1)
        self.assertIn("RuntimeError: no connection to the LLM", console)
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(len(results["cases"]), 5)

    def test_an_assistant_crash_is_not_reported_as_a_malformed_trace(self):
        _, output, _ = run(self, "--assistant", "eval.tests.doubles:crasher")
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["cases"][0]["repetitions"][0]["error"], "RuntimeError: no connection to the LLM")

    def test_a_malformed_trace_fails_the_case_not_the_run(self):
        for name, corrupt, exception in MALFORMED:
            with self.subTest(name):
                doubles.corrupter.arm(corrupt)
                code, output, console = run(self, "--assistant", "eval.tests.doubles:corrupter")
                self.assertEqual(code, 1)
                self.assertIn("RESULT: 4/5 cases passed", console)
                self.assertTrue((output / "traces.json").exists())
                results = json.loads((output / "results.json").read_text(encoding="utf-8"))
                broken, *others = results["cases"]
                self.assertEqual(broken["id"], "typical_case")
                repetition = broken["repetitions"][0]
                self.assertFalse(repetition["passed"])
                self.assertTrue(repetition["error"].startswith(f"malformed trace: {exception}: "), repetition["error"])
                self.assertIsNone(broken["observed"])
                self.assertIsNone(broken["retrieval"])
                self.assertIsNone(broken["ranking"])
                self.assertTrue(all(c["passed"] for c in others))
                remaining_turns = sum(len(c["input"]["messages"]) for c in others)
                self.assertEqual(results["summary"]["latency"]["measured_turns"]["n"], remaining_turns)
                self.assertEqual(broken["check_rates"], {"conformance": {}, "checks": {}})
                self.assertEqual(broken["decisions"], [])
                self.assertIn(f"**Error (repetition 1):** {repetition['error']}", report_of(output))

    def test_a_non_string_decision_fails_the_case_and_still_renders(self):
        doubles.corrupter.arm(lambda turn: setattr(turn, "decision", None))
        code, output, console = run(self, "--assistant", "eval.tests.doubles:corrupter")
        self.assertEqual(code, 1)
        self.assertIn("RESULT: 4/5 cases passed", console)
        broken = json.loads((output / "results.json").read_text(encoding="utf-8"))["cases"][0]
        self.assertIsNone(broken["repetitions"][0]["error"])
        self.assertFalse(broken["repetitions"][0]["conformance"]["decision"]["passed"])
        self.assertIn("None → None → None", (output / "report.md").read_text(encoding="utf-8"))

    def test_a_non_numeric_usage_value_is_left_out_of_the_totals(self):
        doubles.corrupter.arm(cost_known_on_the_first_turn_only)
        code, output, console = run(self, "--assistant", "eval.tests.doubles:corrupter")
        self.assertEqual(code, 0)
        self.assertIn("RESULT: 5/5 cases passed", console)
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["summary"]["usage"], {"cost_usd": 0.01})

    def test_metrics_aggregate_every_well_formed_repetition(self):
        doubles.corrupter.arm(null_response)
        code, output, _ = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        self.assertEqual(code, 1)
        results = results_of(output)
        broken, *others = results["cases"]
        self.assertEqual(broken["passed_repetitions"], 1)
        self.assertEqual(broken["observed"]["repetition"], 2)
        self.assertIsNone(broken["repetitions"][0]["retrieval"])
        self.assertEqual(broken["repetitions"][1]["retrieval"]["recall"], 1.0)
        self.assertEqual(broken["retrieval"]["recall"], {"mean": 1.0, "min": 1.0, "max": 1.0, "n": 1})
        self.assertEqual({rate["evaluated"] for rate in broken["check_rates"]["checks"].values()}, {1})
        labeled = [c for c in others if c["retrieval"]]
        self.assertEqual([c["id"] for c in labeled], ["unmet_constraint", "preference_change"])
        self.assertEqual({c["retrieval"]["recall"]["n"] for c in labeled}, {2})
        self.assertEqual(labeled[1]["ranking"]["hybrid"]["first"], [{"id": "SAC-0451", "repetitions": 2}])
        all_turns = sum(len(c["input"]["messages"]) for c in results["cases"])
        self.assertEqual(results["summary"]["latency"]["measured_turns"]["n"], 2 * all_turns - 3)

    def test_a_metric_that_varies_reports_its_mean_and_range(self):
        """Reversed, the first conversation's retrieval opens with a relevant source: MRR 1.0 against the mock's 0.5."""
        doubles.corrupter.arm(lambda turn: turn.retrieved_contexts.reverse())
        _, output, _ = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        typical = results_of(output)["cases"][0]
        self.assertEqual(typical["retrieval"]["mrr"], {"mean": 0.75, "min": 0.5, "max": 1.0, "n": 2})
        self.assertIn("- typical_case: n=2 · 16 retrieved · recall 1.000 · precision 0.438 · MRR 0.750 [0.500–1.000]", report_of(output))

    def test_each_check_reports_the_fraction_of_repetitions_that_pass(self):
        doubles.corrupter.arm(no_decision)
        code, output, console = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        self.assertEqual(code, 1)
        broken, *others = results_of(output)["cases"]
        rate = broken["check_rates"]["conformance"]["decision"]
        self.assertEqual((rate["passed"], rate["evaluated"], rate["hard"]), (1, 2, True))
        for case in others:
            for group in ("conformance", "checks"):
                self.assertEqual({(r["passed"], r["evaluated"]) for r in case["check_rates"][group].values()}, {(2, 2)})
        self.assertIn("| `conformance.decision` | hard | FAIL | 1/2 |", report_of(output))
        self.assertIn("conformance.decision: FAIL (1/2)", console)

    def test_differing_decision_sequences_are_counted(self):
        doubles.corrupter.arm(no_decision)
        _, output, _ = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        broken, other, *_ = results_of(output)["cases"]
        self.assertEqual(broken["decisions"], [
            {"sequence": [None, None, None], "repetitions": 1},
            {"sequence": ["clarify", "recommend", "recommend"], "repetitions": 1},
        ])
        self.assertEqual(other["decisions"], [{"sequence": ["clarify"], "repetitions": 2}])
        report = report_of(output)
        self.assertIn("| None → None → None (1/2); clarify → recommend → recommend (1/2) |", report)
        self.assertIn("| `missing_data` | missing_data | clarify | 2/2 |", report)

    def test_a_soft_check_that_differs_does_not_fail_the_case(self):
        doubles.corrupter.arm(other_viable_shirt)
        code, output, _ = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        self.assertEqual(code, 0)
        typical = results_of(output)["cases"][0]
        self.assertTrue(typical["passed"])
        rate = typical["check_rates"]["checks"]["preferred_combination"]
        self.assertEqual((rate["passed"], rate["evaluated"], rate["hard"]), (1, 2, False))
        self.assertIn("CAM-1150", rate["detail"])
        self.assertIn("| `checks.preferred_combination` | soft | DIFFERS | 1/2 |", report_of(output))

    def test_the_report_counts_the_turns_with_llm_errors(self):
        doubles.corrupter.arm(one_llm_error)
        _, output, console = run(self, "--assistant", "eval.tests.doubles:corrupter", "--repetitions", "2")
        results = results_of(output)
        all_turns = sum(len(c["input"]["messages"]) for c in results["cases"])
        self.assertEqual(results["summary"]["llm_error_turns"], {"turns": 3, "of": 2 * all_turns})
        self.assertIn(
            f"- turns with `llm_errors` (the LLM failed and rules answered): 3 of {2 * all_turns}", report_of(output)
        )
        self.assertIn(f"3 of {2 * all_turns}", console)

    def test_a_run_without_llm_errors_counts_no_turn(self):
        _, output, _ = run(self)
        results = results_of(output)
        all_turns = sum(len(c["input"]["messages"]) for c in results["cases"])
        self.assertEqual(results["summary"]["llm_error_turns"], {"turns": 0, "of": all_turns})

    def test_the_report_names_the_repetition_it_shows_and_how_often_each_item_ranks_first(self):
        _, output, _ = run(self, "--repetitions", "2")
        report = report_of(output)
        self.assertIn("### Observed output (repetition 1)", report)
        self.assertIn("    - hybrid: first SAC-0388 (2/2) · style NDCG 0.936 · utility NDCG 1.000", report)
        self.assertIn("    - semantic: first SAC-0417 (2/2) ·", report)

    def test_each_case_runs_once_per_repetition(self):
        doubles.spy.user_ids.clear()
        code, output, _ = run(self, "--assistant", "eval.tests.doubles:spy", "--repetitions", "2")
        self.assertEqual(code, 0)
        self.assertEqual(len(doubles.spy.user_ids), 5 * 2)
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertTrue(all(len(c["repetitions"]) == 2 for c in results["cases"]))

    def test_a_usage_key_the_assistant_reports_reaches_the_report(self):
        code, output, console = run(self, "--assistant", "eval.tests.doubles:reports_usage")
        turns = sum(len(c["input"]["messages"]) for c in doubles.cases().values())
        self.assertEqual(code, 0)
        self.assertIn(f"explanations_rejected={turns}", (output / "report.md").read_text(encoding="utf-8"))
        self.assertIn(f"explanations_rejected={turns}", console)

    def test_admin_overrides_refuse_the_run_naming_the_sections(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code, output, _ = run(self, "--assistant", "eval.tests.doubles:altered")
        self.assertEqual(code, 2)
        self.assertIn("llm, prompts", errors.getvalue())
        self.assertIn("--allow-admin-overrides", errors.getvalue())
        self.assertFalse((output / "traces.json").exists())

    def test_with_the_flag_admin_overrides_run_and_the_report_says_so(self):
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code, output, _ = run(self, "--assistant", "eval.tests.doubles:altered", "--allow-admin-overrides")
        self.assertEqual(code, 0)
        self.assertIn("warning: running with admin overrides in llm, prompts", errors.getvalue())
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["summary"]["admin_overrides"], ["llm", "prompts"])
        self.assertIn("**Admin overrides: llm, prompts.**", (output / "report.md").read_text(encoding="utf-8"))

    def test_an_assistant_without_admin_overrides_runs_unmarked(self):
        """An assistant that reports a model but no ``admin_overrides`` runs as before."""
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            code, output, _ = run(self, "--assistant", "eval.tests.doubles:unaltered")
        self.assertEqual(code, 0)
        self.assertEqual(errors.getvalue(), "")
        results = json.loads((output / "results.json").read_text(encoding="utf-8"))
        self.assertEqual(results["summary"]["admin_overrides"], [])
        self.assertNotIn("Admin overrides", (output / "report.md").read_text(encoding="utf-8"))


def git(repo: Path, *arguments: str) -> str:
    """Run git in ``repo`` with a throwaway identity, no hooks and no signing; return its output."""
    command = ["git", "-c", "user.name=test", "-c", "user.email=test@example.com",
               "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null", *arguments]
    return subprocess.run(command, cwd=repo, capture_output=True, text=True, check=True).stdout.strip()


def write(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{path.name} changed at {len(path.parts)}\n", encoding="utf-8")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class CommitTest(unittest.TestCase):
    """The commit a run records says whether the tree it ran from had uncommitted changes."""

    def make_repo(self) -> Path:
        """A committed repo with a file in ``src/``, ``run.py``, a versioned run and a file outside the tracked folders."""
        repo = Path(tempfile.mkdtemp(prefix="commit-"))
        self.addCleanup(shutil.rmtree, repo)
        git(repo, "init", "-q")
        for name in ("src/agent.py", "run.py", "README.md", "eval/results/old/report.md"):
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text("committed\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "init")
        return repo

    def test_a_clean_tree_records_the_short_hash(self):
        repo = self.make_repo()
        self.assertEqual(run_benchmark._commit(repo), git(repo, "rev-parse", "--short", "HEAD"))

    def test_a_change_in_src_eval_data_or_run_py_marks_the_commit_dirty(self):
        for name in ("src/agent.py", "src/new.py", "eval/metrics.py", "data/new.json", "run.py"):
            with self.subTest(name):
                repo = self.make_repo()
                write(repo / name)
                self.assertEqual(run_benchmark._commit(repo), git(repo, "rev-parse", "--short", "HEAD") + "-dirty")

    def test_a_new_module_counts_even_where_git_hides_untracked_files(self):
        repo = self.make_repo()
        git(repo, "config", "status.showUntrackedFiles", "no")
        write(repo / "src" / "new.py")
        self.assertEqual(run_benchmark._commit(repo), git(repo, "rev-parse", "--short", "HEAD") + "-dirty")

    def test_results_and_files_outside_the_tracked_folders_do_not_count(self):
        """A versioned run is written before the commit is read, so regenerating it must not mark itself."""
        repo = self.make_repo()
        for name in ("eval/results/new/traces.json", "eval/results/old/report.md", "notes.pdf", "README.md"):
            write(repo / name)
        self.assertEqual(run_benchmark._commit(repo), git(repo, "rev-parse", "--short", "HEAD"))

    def test_outside_a_git_checkout_there_is_no_commit(self):
        folder = Path(tempfile.mkdtemp(prefix="no-git-"))
        self.addCleanup(shutil.rmtree, folder)
        self.assertIsNone(run_benchmark._commit(folder))


if __name__ == "__main__":
    unittest.main()
