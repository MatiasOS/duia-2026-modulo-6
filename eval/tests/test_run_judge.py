"""The judge runner, without calling a provider: configuration, independence and the run report."""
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
from eval.judge.client import JudgeClient
from eval.metrics import frameworks
from eval.tests.doubles import FakeOpenAI, FlakyLLM
from eval.tests.test_frameworks import FakeEmbeddings
from eval.tests.test_code_language import SPANISH, words

CONFIG = {
    "judge_base_url": None,
    "judge_model": "gpt-4.1-mini",
    "judge_temperature": 0,
    "judge_max_tokens": 4096,
    "judge_reasoning_effort": None,
    "version": judge.VERSION,
}


def judge_reply(_prompt: str) -> str:
    return json.dumps({c: {"verdict": "yes", "reason": "ok"} for c in judge.CRITERIA})


def write_traces(results: Path, run_id: str, cases: list[dict], meta: dict | None = None, repetitions: int = 1) -> None:
    """Write ``<results>/<run_id>/traces.json`` with the mock's trace of each case, once per repetition.

    The records go repetition by repetition, as the benchmark writes them. ``meta``, when given,
    becomes the ``meta`` of every trace.
    """
    runs = [
        {"case_id": c["id"], "repetition": repetition, "trace": harness.run_case(mock_assistant, c).to_dict(), "error": None}
        for repetition in range(1, repetitions + 1)
        for c in cases
    ]
    if meta is not None:
        for run in runs:
            run["trace"]["meta"] = meta
    (results / run_id).mkdir(parents=True)
    (results / run_id / "traces.json").write_text(json.dumps(runs), encoding="utf-8")


class DoubtsLater:
    """A judge ``llm`` that says yes to every criterion on its first ``n`` calls and no to ``grounded_answer`` after."""

    def __init__(self, n: int) -> None:
        self.n = n
        self.calls = 0

    def __call__(self, _prompt: str) -> str:
        self.calls += 1
        verdicts = {c: {"verdict": "yes", "reason": "ok"} for c in judge.CRITERIA}
        if self.calls > self.n:
            verdicts["grounded_answer"] = {"verdict": "no", "reason": "the total is not in the evidence"}
        return json.dumps(verdicts)


def stub_scorer(_backend: str, _client: JudgeClient):
    """A framework scorer that gives every metric 0.75."""
    return lambda _metric, _inputs: 0.75


def run_main(argv: list[str], llm, results: Path, framework=stub_scorer, openai=None) -> int:
    """``run_judge.main(argv)`` on ``results``, with ``CONFIG`` as settings and ``llm`` behind the judge client.

    ``framework`` replaces ``framework_scorer`` (None keeps the real one); ``openai`` replaces the fake provider.
    """
    openai = openai or FakeOpenAI(lambda request: llm(request["messages"][0]["content"]))
    client = JudgeClient(openai, "gpt-4.1-mini", 0, 4096)
    with contextlib.ExitStack() as stack:
        stack.enter_context(mock.patch.object(run_judge, "RESULTS", results))
        stack.enter_context(mock.patch.object(run_judge, "_load_dotenv"))
        stack.enter_context(mock.patch.object(run_judge, "settings", return_value=CONFIG))
        stack.enter_context(mock.patch.object(run_judge, "judge_client", return_value=client))
        if framework is not None:
            stack.enter_context(mock.patch.object(run_judge, "framework_scorer", framework))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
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
        self.assertNotIn("agent_model", run_judge.settings())
        self.assertEqual(run_judge.configured_agent_model(), "qwen/qwen3.8-27b")
        run_judge.check_independence("openai/gpt-oss-120b", "qwen/qwen3.8-27b")

    def test_the_old_agent_variable_is_still_read(self):
        os.environ["GROQ_MODEL"] = "qwen/other"
        self.assertEqual(run_judge.configured_agent_model(), "qwen/other")

    def test_a_judge_of_the_agents_family_is_refused(self):
        os.environ.update({"JUDGE_MODEL": "openai/gpt-oss-120b", "AGENT_MODEL": "openai/gpt-oss-20b"})
        with self.assertRaises(SystemExit):
            run_judge.check_independence(run_judge.settings()["judge_model"], run_judge.configured_agent_model())

    def test_a_configured_conflict_points_at_env(self):
        with self.assertRaises(SystemExit) as conflict:
            run_judge.check_independence("openai/gpt-oss-120b", "openai/gpt-oss-20b")
        self.assertIn("AGENT_MODEL in .env", str(conflict.exception))

    def test_check_refuses_a_configured_agent_of_the_judges_family(self):
        os.environ.update({"JUDGE_MODEL": "openai/gpt-oss-120b", "AGENT_MODEL": "openai/gpt-oss-20b"})
        groq = mock.Mock()
        with mock.patch.object(run_judge, "judge_client", groq), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                run_judge.main(["--check"])
        groq.assert_not_called()

    def test_same_family_ids_without_a_prefix_are_refused(self):
        with self.assertRaises(SystemExit):
            run_judge.check_independence("llama-3.3-70b-versatile", "llama-3.1-8b-instant")

    def test_a_prefixed_and_an_unprefixed_id_of_one_family_are_refused(self):
        for judge_model, agent_model in [
            ("meta-llama/llama-4-scout-17b", "llama-3.3-70b-versatile"),
            ("qwen-qwq-32b", "qwen/qwen3.8-27b"),
        ]:
            with self.subTest(judge_model=judge_model), self.assertRaises(SystemExit):
                run_judge.check_independence(judge_model, agent_model)

    def test_family_ignores_case_and_prefix_spelling(self):
        with self.assertRaises(SystemExit):
            run_judge.check_independence("Meta-Llama/Llama-4-Scout-17B", "llama-3.3-70b-versatile")

    def test_unprefixed_and_mixed_case_ids_of_different_families_are_accepted(self):
        for judge_model, agent_model in [
            ("llama-3.3-70b-versatile", "qwen/qwen3.8-27b"),
            ("Meta-Llama/Llama-4-Scout-17B", "qwen/qwen3.8-27b"),
            ("qwen-qwq-32b", "openai/gpt-oss-20b"),
        ]:
            with self.subTest(judge_model=judge_model):
                self.assertIsNone(run_judge.check_independence(judge_model, agent_model))

    def test_a_distill_counts_for_every_family_it_names(self):
        with self.assertRaises(SystemExit):
            run_judge.check_independence("deepseek-r1-distill-llama-70b", "llama-3.3-70b-versatile")

    def test_an_unknown_model_is_refused_with_where_to_add_it(self):
        with self.assertRaises(SystemExit) as agent:
            run_judge.check_independence("openai/gpt-oss-20b", "mystery-model-9b")
        self.assertIn("mystery-model-9b", str(agent.exception))
        self.assertIn("MODEL_FAMILIES", str(agent.exception))
        with self.assertRaises(SystemExit) as judge:
            run_judge.check_independence("mystery-judge-1b", "qwen/qwen3.8-27b")
        self.assertIn("mystery-judge-1b", str(judge.exception))

    def test_the_default_pair_is_accepted(self):
        self.assertIsNone(run_judge.check_independence(run_judge.DEFAULT_JUDGE_MODEL, "qwen/qwen3.8-27b"))
        groq = mock.Mock()
        with mock.patch.object(run_judge, "judge_client", groq), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run_judge.main(["--check"]), 0)


    def test_the_provider_comes_from_env(self):
        os.environ.update({
            "JUDGE_BASE_URL": "https://api.groq.com/openai/v1",
            "JUDGE_MODEL": "openai/gpt-oss-20b",
            "JUDGE_API_KEY": "fake-key-value",
        })
        config = run_judge.settings()
        self.assertEqual(config["judge_base_url"], "https://api.groq.com/openai/v1")
        self.assertEqual(config["judge_model"], "openai/gpt-oss-20b")
        self.assertNotIn("fake-key-value", json.dumps(config))

    def test_an_empty_base_url_means_openai(self):
        os.environ["JUDGE_BASE_URL"] = ""
        config = run_judge.settings()
        self.assertIsNone(config["judge_base_url"])
        self.assertEqual(config["judge_model"], "gpt-6-luna")

    def test_the_default_judge_runs_gpt_6_luna_without_reasoning(self):
        config = run_judge.settings()
        self.assertEqual((config["judge_model"], config["judge_reasoning_effort"]), ("gpt-6-luna", "none"))

    def test_another_model_sends_no_reasoning_effort_unless_configured(self):
        os.environ["JUDGE_MODEL"] = "gpt-4.1-mini"
        self.assertIsNone(run_judge.settings()["judge_reasoning_effort"])
        os.environ["JUDGE_REASONING_EFFORT"] = "low"
        self.assertEqual(run_judge.settings()["judge_reasoning_effort"], "low")

    def test_the_client_sends_the_configured_reasoning_effort(self):
        os.environ["JUDGE_API_KEY"] = "fake-key-value"
        fake = FakeOpenAI(lambda request: "{}", models=("gpt-6-luna",))
        config = {**CONFIG, "judge_model": "gpt-6-luna", "judge_reasoning_effort": "none"}
        with mock.patch("openai.OpenAI", return_value=fake):
            run_judge.judge_client(config).complete("hi", "custom")
        self.assertEqual(fake.requests[0]["reasoning_effort"], "none")

    def test_the_token_cap_is_unset_unless_configured(self):
        self.assertIsNone(run_judge.settings()["judge_max_tokens"])
        os.environ["JUDGE_MAX_TOKENS"] = "512"
        self.assertEqual(run_judge.settings()["judge_max_tokens"], 512)

    def test_the_default_judge_is_of_another_family_than_the_agent(self):
        self.assertIsNone(run_judge.check_independence(run_judge.DEFAULT_JUDGE_MODEL, run_judge.DEFAULT_AGENT_MODEL))
        with self.assertRaises(SystemExit):
            run_judge.check_independence("gpt-4.1-mini", "openai/gpt-oss-120b")

    def test_the_client_needs_an_api_key(self):
        with self.assertRaises(SystemExit) as stopped:
            run_judge.judge_client(CONFIG)
        self.assertIn("JUDGE_API_KEY", str(stopped.exception))

    def test_an_unserved_model_stops_before_any_request(self):
        os.environ["JUDGE_API_KEY"] = "fake-key-value"
        fake = FakeOpenAI(lambda request: "{}", models=("gpt-4.1-mini",))
        with mock.patch("openai.OpenAI", return_value=fake):
            with self.assertRaises(SystemExit) as stopped:
                run_judge.judge_client({**CONFIG, "judge_model": "openai/gpt-oss-20b"})
        self.assertIn("openai/gpt-oss-20b", str(stopped.exception))
        self.assertIn("gpt-4.1-mini", str(stopped.exception))
        self.assertEqual(fake.requests, [])

    def test_a_served_model_builds_the_client_with_retries(self):
        os.environ["JUDGE_API_KEY"] = "fake-key-value"
        fake = FakeOpenAI(lambda request: "{}")
        with mock.patch("openai.OpenAI", return_value=fake) as constructor:
            client = run_judge.judge_client(CONFIG)
        self.assertEqual(client.model, "gpt-4.1-mini")
        self.assertEqual(constructor.call_args.kwargs["max_retries"], 5)
        self.assertEqual(constructor.call_args.kwargs["base_url"], "https://api.openai.com/v1")

    def test_check_says_whether_the_key_is_set_without_printing_it(self):
        os.environ["JUDGE_API_KEY"] = "fake-key-value"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(run_judge.main(["--check"]), 0)
        self.assertIn("JUDGE_API_KEY: set", out.getvalue())
        self.assertNotIn("fake-key-value", out.getvalue())


class JudgeRunTest(unittest.TestCase):
    def setUp(self):
        self.results = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.results)
        env = mock.patch.dict(os.environ, {"AGENT_MODEL": "meta-llama/llama-4-scout-17b"})
        env.start()
        self.addCleanup(env.stop)

    def judged(self, run_id: str) -> tuple[dict, str]:
        """The ``judge.json`` and ``judge.md`` that ``main`` wrote for ``run_id``."""
        folder = self.results / run_id
        return json.loads((folder / "judge.json").read_text(encoding="utf-8")), (folder / "judge.md").read_text(encoding="utf-8")

    def judge_traces(self, config: dict, meta: dict) -> dict:
        write_traces(self.results, "r1", load_cases()[:1], meta)
        with mock.patch.object(run_judge, "RESULTS", self.results):
            return run_judge.judge_run("r1", judge_reply, config)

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

    def test_the_report_names_the_reasoning_effort_when_one_is_sent(self):
        result = self.judge_traces(CONFIG, {})
        effort = run_judge.render({**result, "config": {**CONFIG, "judge_reasoning_effort": "none"}})
        self.assertIn("(temperature 0, reasoning effort none)", effort)
        self.assertNotIn("reasoning effort", run_judge.render(result))

    def test_the_report_names_the_traced_model_not_the_environments(self):
        write_traces(self.results, "r1", load_cases()[:1], {"llm": "groq", "agent_model": "qwen/qwen3.8-27b"})
        run_main(["--run-id", "r1"], judge_reply, self.results)
        saved, report = self.judged("r1")
        self.assertEqual(saved["agent"], {"models": ["qwen/qwen3.8-27b"], "llm": ["groq"]})
        self.assertNotIn("agent_model", saved["config"])
        self.assertIn("`qwen/qwen3.8-27b`", report)
        self.assertNotIn("llama", report)

    def test_an_offline_run_names_no_model(self):
        write_traces(self.results, "r1", load_cases()[:1], {"llm": "offline", "agent_model": "qwen/qwen3.8-27b"})
        run_main(["--run-id", "r1"], judge_reply, self.results)
        saved, report = self.judged("r1")
        self.assertEqual(saved["agent"]["models"], [])
        self.assertIn("agent offline (no LLM wrote the replies)", report)
        self.assertNotIn("qwen", report)

    def test_traces_without_meta_say_the_model_was_not_recorded(self):
        write_traces(self.results, "r1", load_cases()[:1])
        run_main(["--run-id", "r1"], judge_reply, self.results)
        saved, report = self.judged("r1")
        self.assertEqual(saved["agent"], {"models": [], "llm": []})
        self.assertIn("agent model not recorded", report)

    def test_offline_traces_do_not_count_for_independence(self):
        config = {**CONFIG, "judge_model": "qwen/qwen3.8-27b"}
        result = self.judge_traces(config, {"llm": "offline", "agent_model": "qwen/qwen3.8-27b"})
        self.assertEqual(result["agent"]["models"], [])

    def test_a_traced_model_of_the_judges_family_is_refused(self):
        config = {**CONFIG, "judge_model": "qwen/qwen3.8-27b"}
        with self.assertRaises(SystemExit):
            self.judge_traces(config, {"llm": "groq", "agent_model": "qwen/qwen3.8-27b"})

    def test_a_traced_conflict_says_the_model_came_from_the_traces(self):
        config = {**CONFIG, "judge_model": "openai/gpt-oss-120b"}
        with self.assertRaises(SystemExit) as conflict:
            self.judge_traces(config, {"llm": "groq", "agent_model": "openai/gpt-oss-20b"})
        self.assertIn("traces", str(conflict.exception))
        self.assertNotIn("AGENT_MODEL", str(conflict.exception))

    def test_an_unknown_traced_model_says_it_came_from_the_traces(self):
        with self.assertRaises(SystemExit) as unknown:
            self.judge_traces(CONFIG, {"llm": "groq", "agent_model": "mystery-model-9b"})
        self.assertIn("mystery-model-9b", str(unknown.exception))
        self.assertIn("traces", str(unknown.exception))
        self.assertNotIn("AGENT_MODEL", str(unknown.exception))

    def test_a_mixed_run_names_the_model_and_the_offline_cases(self):
        cases = load_cases()[:2]
        write_traces(self.results, "r1", cases)
        path = self.results / "r1" / "traces.json"
        runs = json.loads(path.read_text(encoding="utf-8"))
        runs[0]["trace"]["meta"] = {"llm": "groq", "agent_model": "qwen/qwen3.8-27b"}
        runs[1]["trace"]["meta"] = {"llm": "offline", "agent_model": "qwen/qwen3.8-27b"}
        path.write_text(json.dumps(runs), encoding="utf-8")
        run_main(["--run-id", "r1"], judge_reply, self.results)
        self.assertIn("agent `qwen/qwen3.8-27b` (some cases offline)", self.judged("r1")[1])

    def test_the_older_model_key_is_still_read(self):
        result = self.judge_traces(CONFIG, {"model": "qwen/old"})
        self.assertEqual(result["agent"]["models"], ["qwen/old"])

    def test_only_the_judged_repetition_names_the_agent(self):
        write_traces(self.results, "r1", load_cases()[:1])
        path = self.results / "r1" / "traces.json"
        [first] = json.loads(path.read_text(encoding="utf-8"))
        second = json.loads(json.dumps(first))
        first["trace"]["meta"] = {"llm": "groq", "agent_model": "qwen/a"}
        second.update(repetition=2)
        second["trace"]["meta"] = {"llm": "groq", "agent_model": "qwen/b"}
        failed = {"case_id": "x", "repetition": 1, "trace": None, "error": "boom"}
        path.write_text(json.dumps([first, second, failed]), encoding="utf-8")
        with mock.patch.object(run_judge, "RESULTS", self.results):
            result = run_judge.judge_run("r1", judge_reply, CONFIG, repetition=1)
        self.assertEqual(result["agent"]["models"], ["qwen/a"])


class MetricsRunTest(unittest.TestCase):
    def setUp(self):
        self.results = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.results)
        env = mock.patch.dict(os.environ, {"AGENT_MODEL": "meta-llama/llama-4-scout-17b"})
        env.start()
        self.addCleanup(env.stop)
        self.cases = load_cases()
        write_traces(self.results, "r1", self.cases)

    def saved(self) -> dict:
        return json.loads((self.results / "r1" / "judge.json").read_text(encoding="utf-8"))

    def test_every_case_is_scored_by_every_backend(self):
        status = run_main(["--run-id", "r1"], judge_reply, self.results)
        metrics = self.saved()["metrics"]
        faithfulness = metrics["scores"]["1"]["typical_case"]["faithfulness"]
        self.assertEqual({b: s["value"] for b, s in faithfulness.items()}, {"ragas": 0.75, "deepeval": 0.75, "custom": 1.0})
        self.assertNotIn("custom", metrics["scores"]["1"]["typical_case"]["answer_relevancy"])
        self.assertEqual(len(metrics["comparison"]["faithfulness"]), 3)
        self.assertEqual(metrics["usage"]["custom"]["calls"], len(self.cases))
        self.assertEqual(status, 0)

    def test_a_failing_metric_is_na_with_its_reason_and_the_run_finishes(self):
        def ragas_fails(backend, _client):
            def score(metric, _inputs):
                if backend == "ragas" and metric == "context_recall":
                    raise RuntimeError("429 Too Many Requests")
                return 0.75
            return score

        status = run_main(["--run-id", "r1"], judge_reply, self.results, framework=ragas_fails)
        scores = self.saved()["metrics"]["scores"]["1"]["typical_case"]["context_recall"]
        self.assertIsNone(scores["ragas"]["value"])
        self.assertTrue(scores["ragas"]["error"])
        self.assertIn("429", scores["ragas"]["reason"])
        self.assertEqual(scores["deepeval"]["value"], 0.75)
        self.assertEqual(status, 1)
        self.assertIn("429 Too Many Requests", (self.results / "r1" / "judge.md").read_text(encoding="utf-8"))

    def test_a_provider_without_json_schema_leaves_the_verdicts_and_na_framework_metrics(self):
        def reply(request: dict) -> str:
            if "response_format" in request:
                raise RuntimeError("response_format json_schema is not supported")
            return judge_reply(request["messages"][0]["content"])

        with mock.patch.object(frameworks, "local_embeddings", FakeEmbeddings):
            status = run_main(["--run-id", "r1"], judge_reply, self.results, framework=None, openai=FakeOpenAI(reply))
        saved = self.saved()
        self.assertTrue(all(item["verdicts"] for item in saved["judged"]))
        for case_id, by_metric in saved["metrics"]["scores"]["1"].items():
            for metric, by_backend in by_metric.items():
                for backend, score in by_backend.items():
                    label = (case_id, metric, backend)
                    if backend == "custom":
                        if score["value"] is None:
                            self.assertFalse(score["error"], label)
                    elif (backend, metric) == ("deepeval", "tool_correctness"):
                        if score["reason"] is None:
                            self.assertIsNotNone(score["value"], label)
                    elif not score["error"] and score["value"] is None:
                        self.assertTrue(score["reason"], label)
                    else:
                        self.assertIsNone(score["value"], label)
                        self.assertIn("response_format json_schema is not supported", score["reason"], label)
        typical = saved["metrics"]["scores"]["1"]["typical_case"]
        self.assertIsNotNone(typical["faithfulness"]["custom"]["value"])
        self.assertIsNotNone(typical["tool_correctness"]["deepeval"]["value"])
        self.assertIsNone(typical["answer_relevancy"]["ragas"]["value"])
        self.assertEqual(status, 1)

    def test_a_framework_that_cannot_be_built_leaves_error_cells_and_the_others_their_values(self):
        def deepeval_missing(backend, _client):
            if backend == "deepeval":
                raise ImportError("no module named deepeval")
            return lambda _metric, _inputs: 0.75

        status = run_main(["--run-id", "r1"], judge_reply, self.results, framework=deepeval_missing)
        scores = self.saved()["metrics"]["scores"]["1"]["typical_case"]
        for metric in ("faithfulness", "answer_relevancy", "context_precision", "context_recall", "tool_correctness"):
            if "deepeval" in scores[metric]:
                cell = scores[metric]["deepeval"]
                self.assertIsNone(cell["value"])
                self.assertTrue(cell["error"])
                self.assertIn("ImportError", cell["reason"])
        self.assertEqual(scores["faithfulness"]["ragas"]["value"], 0.75)
        self.assertEqual(scores["faithfulness"]["custom"]["value"], 1.0)
        self.assertEqual(status, 1)

    def test_the_report_prefixes_backend_errors_and_says_a_backend_did_not_run(self):
        run_main(["--run-id", "r1"], judge_reply, self.results, framework=lambda b, _c: (_ for _ in ()).throw(RuntimeError("429 slow")))
        report = (self.results / "r1" / "judge.md").read_text(encoding="utf-8")
        self.assertIn("- faithfulness / ragas: error: RuntimeError: 429 slow", report)
        self.assertIn("- context_recall / custom: the case has no relevant_contexts", report)
        self.assertNotIn("custom: error", report)

    def test_a_backend_that_never_ran_reads_not_run(self):
        run_main(["--run-id", "r1"], judge_reply, self.results)
        saved = self.saved()
        for by_metric in saved["metrics"]["scores"]["1"].values():
            for by_b in by_metric.values():
                by_b.pop("deepeval", None)
        lines = run_judge.semantic_section(saved["metrics"], CONFIG)
        stage_row = next(line for line in lines if line.startswith("| tools | tool_correctness"))
        self.assertTrue(stage_row.startswith("| tools | tool_correctness | - | not run | 1.00 (n="), stage_row)
        case_row = next(line for line in lines if line.startswith("| tool_correctness |") and "vs" not in line)
        self.assertIn("not run", case_row)
        self.assertNotIn("n/a", stage_row)

    def test_calibrating_and_judging_one_run_charge_calibration_apart(self):
        run_main(["--calibrate", "--run-id", "r1"], judge_reply, self.results)
        self.assertEqual(self.saved()["metrics"]["usage"]["custom"]["calls"], len(self.cases))

    def test_an_interrupted_run_keeps_the_finished_stages(self):
        def interrupted(backend, _client):
            def score(_metric, _inputs):
                if backend == "deepeval":
                    raise KeyboardInterrupt
                return 0.75
            return score

        with self.assertRaises(KeyboardInterrupt):
            run_main(["--run-id", "r1"], judge_reply, self.results, framework=interrupted)
        saved = self.saved()
        self.assertTrue(saved["judged"])
        backends_seen = {b for by_metric in saved["metrics"]["scores"]["1"].values() for by_b in by_metric.values() for b in by_b}
        self.assertEqual(backends_seen, {"ragas", "custom"})
        self.assertEqual(saved["metrics"]["scores"]["1"]["typical_case"]["faithfulness"]["ragas"]["value"], 0.75)

    def test_the_report_reads_by_stage_case_usage_and_agreement(self):
        run_main(["--run-id", "r1"], judge_reply, self.results)
        report = (self.results / "r1" / "judge.md").read_text(encoding="utf-8")
        for text in (
            "## Semantic metrics",
            "| Stage | Metric | ragas | deepeval | custom |",
            "| retriever |",
            "#### `typical_case`",
            "| Backend | Calls |",
            "ragas vs deepeval",
        ):
            self.assertIn(text, report)

    def test_a_trace_without_its_case_is_na_with_the_reason(self):
        write_traces(self.results, "r2", self.cases[:1])
        path = self.results / "r2" / "traces.json"
        runs = json.loads(path.read_text(encoding="utf-8"))
        runs[0]["trace"]["case_id"] = "gone"
        path.write_text(json.dumps(runs), encoding="utf-8")
        status = run_main(["--run-id", "r2"], judge_reply, self.results)
        saved = json.loads((self.results / "r2" / "judge.json").read_text(encoding="utf-8"))
        score = saved["metrics"]["scores"]["1"]["gone"]["faithfulness"]["ragas"]
        self.assertIsNone(score["value"])
        self.assertIn("KeyError", score["reason"])
        self.assertEqual(status, 1)


class RepetitionsTest(unittest.TestCase):
    """A run with two repetitions of every case: what the judge covers and how the report adds them up."""

    def setUp(self):
        self.results = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.results)
        env = mock.patch.dict(os.environ, {"AGENT_MODEL": "meta-llama/llama-4-scout-17b"})
        env.start()
        self.addCleanup(env.stop)
        self.cases = load_cases()
        write_traces(self.results, "r1", self.cases, repetitions=2)

    def saved(self) -> dict:
        return json.loads((self.results / "r1" / "judge.json").read_text(encoding="utf-8"))

    def report(self) -> str:
        return (self.results / "r1" / "judge.md").read_text(encoding="utf-8")

    def row(self, start: str) -> str:
        return next(line for line in self.report().splitlines() if line.startswith(start))

    def test_every_repetition_is_judged_by_default(self):
        status = run_main(["--run-id", "r1"], judge_reply, self.results)
        saved = self.saved()
        self.assertEqual(status, 0)
        self.assertEqual(saved["repetitions"], [1, 2])
        self.assertEqual(
            [(j["repetition"], j["case_id"]) for j in saved["judged"]],
            [(repetition, c["id"]) for repetition in (1, 2) for c in self.cases],
        )
        self.assertEqual(set(saved["metrics"]["scores"]), {"1", "2"})
        self.assertIn("Judged repetition(s): 1, 2", self.report())

    def test_one_repetition_can_be_judged_alone(self):
        run_main(["--run-id", "r1", "--repetition", "2"], judge_reply, self.results)
        saved = self.saved()
        self.assertEqual(saved["repetitions"], [2])
        self.assertEqual({j["repetition"] for j in saved["judged"]}, {2})
        self.assertEqual(set(saved["metrics"]["scores"]), {"2"})

    def test_a_repetition_the_run_does_not_have_is_refused_before_any_call(self):
        llm = FlakyLLM(0, "unused", judge_reply)
        status = run_main(["--run-id", "r1", "--repetition", "9"], llm, self.results)
        self.assertEqual(status, 1)
        self.assertEqual(llm.prompts, [])
        self.assertFalse((self.results / "r1" / "judge.json").exists())

    def test_the_report_counts_each_verdict_across_repetitions(self):
        run_main(["--run-id", "r1"], DoubtsLater(len(self.cases)), self.results)
        self.assertEqual(
            self.row("| `typical_case` |"),
            "| `typical_case` | yes 2/2 | yes 1/2 · no 1/2 | yes 2/2 | yes 2/2 | yes 2/2 |",
        )

    def test_a_verdict_that_changes_is_listed_with_its_repetition_and_reason(self):
        run_main(["--run-id", "r1"], DoubtsLater(len(self.cases)), self.results)
        report = self.report()
        self.assertEqual(
            report.count("- **grounded_answer** (repetition 2) — no: the total is not in the evidence"), len(self.cases)
        )
        self.assertEqual(report.count("- **right_action** — yes: ok"), len(self.cases))
        self.assertNotIn("**right_action** (repetition 2)", report)

    def test_scores_are_kept_per_repetition_and_summarised_per_case(self):
        run_main(["--run-id", "r1"], DoubtsLater(len(self.cases)), self.results)
        metrics = self.saved()["metrics"]
        self.assertEqual(metrics["scores"]["1"]["typical_case"]["faithfulness"]["custom"]["value"], 1.0)
        self.assertEqual(metrics["scores"]["2"]["typical_case"]["faithfulness"]["custom"]["value"], 0.0)
        summary = metrics["summary"]
        self.assertEqual(summary["typical_case"]["faithfulness"]["custom"], {"mean": 0.5, "min": 0.0, "max": 1.0, "n": 2})
        self.assertEqual(summary["typical_case"]["faithfulness"]["ragas"], {"mean": 0.75, "min": 0.75, "max": 0.75, "n": 2})
        self.assertIsNone(summary["missing_data"]["context_recall"]["custom"])

    def test_the_report_gives_each_score_its_mean_and_range(self):
        run_main(["--run-id", "r1"], DoubtsLater(len(self.cases)), self.results)
        report = self.report()
        self.assertTrue(
            self.row("| generator | faithfulness |").endswith("| 0.50 (n=10; 0.00–1.00 across repetitions) |"),
            self.row("| generator | faithfulness |"),
        )
        self.assertEqual(self.row("| response | answer_relevancy |"), "| response | answer_relevancy | 0.75 (n=10) | 0.75 (n=10) | - |")
        self.assertIn("| faithfulness | 0.75 | 0.75 | 0.50 [0.00–1.00] |", report)
        self.assertEqual(report.count("- context_recall / custom: the case has no relevant_contexts"), 2)

    def test_agreement_pairs_every_case_of_every_repetition(self):
        run_main(["--run-id", "r1"], judge_reply, self.results)
        [pair] = [p for p in self.saved()["metrics"]["comparison"]["answer_relevancy"] if p["pair"] == "ragas vs deepeval"]
        self.assertEqual(pair["n"], 2 * len(self.cases))

    def test_an_api_error_in_a_later_repetition_keeps_the_finished_ones(self):
        llm = FlakyLLM(len(self.cases) + 2, RuntimeError("503 Service Unavailable"), judge_reply)
        status = run_main(["--run-id", "r1"], llm, self.results)
        saved = self.saved()
        self.assertEqual(status, 1)
        self.assertEqual(
            [(j["repetition"], j["case_id"]) for j in saved["judged"]],
            [(1, c["id"]) for c in self.cases] + [(2, self.cases[0]["id"])],
        )
        self.assertIn("503 Service Unavailable", saved["error"])
        self.assertEqual(self.row("| `typical_case` |"), "| `typical_case` | yes 2/2 | yes 2/2 | yes 2/2 | yes 2/2 | yes 2/2 |")
        self.assertEqual(self.row("| `missing_data` |"), "| `missing_data` | yes 1/1 | yes 1/1 | yes 1/1 | yes 1/1 | yes 1/1 |")


class RenderLanguageTest(unittest.TestCase):
    def setUp(self):
        self.results = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.results)

    def test_the_report_text_is_english(self):
        write_traces(self.results, "r1", load_cases()[:1])
        with mock.patch.object(run_judge, "RESULTS", self.results):
            result = run_judge.judge_run("r1", judge_reply, CONFIG)
        result["judged"].append(
            {"case_id": "missing_data", "repetition": 1, "input": {}, "verdicts": None, "error": "the judge returned no JSON"}
        )
        result["error"] = "RuntimeError: 503 Service Unavailable"
        case_id = result["judged"][0]["case_id"]
        result["metrics"] = {
            "scores": {"1": {case_id: {
                "faithfulness": {
                    "ragas": {"value": None, "reason": "RuntimeError: 429 Too Many Requests", "error": True},
                    "deepeval": {"value": 0.5, "reason": None, "error": False},
                    "custom": {"value": 1.0, "reason": None, "error": False},
                },
                "answer_relevancy": {"ragas": {"value": 0.7, "reason": None, "error": False}},
            }}},
            "usage": {"custom": {"calls": 2, "prompt_tokens": 20, "completion_tokens": 10, "cost_usd": None}},
            "comparison": {"faithfulness": [{"pair": "deepeval vs custom", "n": 1, "mad": 0.5, "pearson": None}]},
            "versions": {"ragas": "0.4.4", "deepeval": "4.3.4"},
        }
        text = run_judge.render(result)
        self.assertEqual(words(text) & SPANISH, set())
        self.assertEqual([w for w in words(text) if not w.isascii()], [])
        for line in (
            f"# LLM judge · run `{result['run_id']}`",
            "| Case | " + " | ".join(judge.CRITERIA) + " |",
            "## Reasons",
            "## Semantic metrics",
            "| Stage | Metric | ragas | deepeval | custom |",
            "429 Too Many Requests",
            "**Incomplete run:**",
            "Manual review: log at least one of these evaluations in `eval/judge/manual_review.md`.",
        ):
            self.assertIn(line, text)


if __name__ == "__main__":
    unittest.main()
