"""Run the LLM judge on an OpenAI-compatible provider: calibrate it, or judge a benchmark run.

    python -m eval.judge.run_judge --check                      # configuration only, no LLM call
    python -m eval.judge.run_judge --calibrate                  # agreement with calibration.json
    python -m eval.judge.run_judge --run-id final-groq          # judge and score every repetition of the run
    python -m eval.judge.run_judge --run-id final-groq --repetition 1   # only that repetition

The provider comes from ``.env``: ``JUDGE_BASE_URL`` (empty means OpenAI; Groq is
``https://api.groq.com/openai/v1``, DeepSeek ``https://api.deepseek.com``), ``JUDGE_API_KEY``
and ``JUDGE_MODEL`` (default ``gpt-6-luna``, sent with ``reasoning_effort`` ``none``). To switch
provider, change those three; ``JUDGE_REASONING_EFFORT`` and ``JUDGE_MAX_TOKENS`` are sent only when set.
The agent model is read from the run's traces, which
record the model that ran; ``AGENT_MODEL`` is only checked at start-up and by
``--check``.

``--run-id`` reads ``eval/results/<run_id>/traces.json`` and runs the judge on every trace,
then the ``custom``, ``ragas`` and ``deepeval`` metrics of ``eval/metrics/backends.py``
repetition by repetition. It rewrites ``judge.json`` and ``judge.md`` whole after each stage,
so an interrupted run keeps the finished ones. ``judge.json`` keeps every repetition's
verdicts and scores; ``judge.md`` counts the verdicts and gives each score its mean and range.
A backend that fails leaves n/a scores with the reason and never stops the run. The exit code
is 1 when the judge left a trace without verdicts, any score is an error or there is no trace
to judge, and 0 otherwise.

The judge must not be the agent's model nor of its family (self-preference,
rubric.md). Families come from ``MODEL_FAMILIES``, looked up by any token of the
model id, so a prefixed and an unprefixed id of one family match; an id with no
known token stops the run until it is added. ``judge.py`` stays
provider-agnostic; this module only builds the client that gives it the ``llm(prompt) -> str`` it expects.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Callable, Optional

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from eval import compare  # noqa: E402
from eval.contract import CaseTrace  # noqa: E402
from eval.judge import judge  # noqa: E402
from eval.judge.client import JudgeClient  # noqa: E402
from eval.metrics import backends, deterministic  # noqa: E402
from eval.run_benchmark import load_cases  # noqa: E402

RESULTS = ROOT / "eval" / "results"
DEFAULT_JUDGE_MODEL = "gpt-6-luna"
DEFAULT_JUDGE_REASONING_EFFORT = "none"
"""Sent with the default model only: at any other effort gpt-6-luna rejects temperature 0 (ADR-0011)."""
DEFAULT_AGENT_MODEL = "qwen/qwen3.8-27b"
"""Keep in sync with src/rag/config.py."""


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ROOT / ".env")


def settings() -> dict:
    _load_dotenv()
    model = os.environ.get("JUDGE_MODEL") or DEFAULT_JUDGE_MODEL
    return {
        "judge_base_url": os.environ.get("JUDGE_BASE_URL") or None,
        "judge_model": model,
        "judge_temperature": float(os.environ.get("JUDGE_TEMPERATURE") or 0),
        "judge_max_tokens": int(os.environ["JUDGE_MAX_TOKENS"]) if os.environ.get("JUDGE_MAX_TOKENS") else None,
        "judge_reasoning_effort": os.environ.get("JUDGE_REASONING_EFFORT")
        or (DEFAULT_JUDGE_REASONING_EFFORT if model == DEFAULT_JUDGE_MODEL else None),
        "version": judge.VERSION,
    }


def configured_agent_model() -> str:
    """The agent model the environment configures, after loading ``.env``; a run's traces say which one actually ran."""
    _load_dotenv()
    return os.environ.get("AGENT_MODEL") or os.environ.get("GROQ_MODEL") or DEFAULT_AGENT_MODEL


MODEL_FAMILIES: dict[str, str] = {
    "meta": "meta",
    "llama": "meta",
    "openai": "openai",
    "gpt": "openai",
    "qwen": "qwen",
    "qwq": "qwen",
    "mistralai": "mistral",
    "mistral": "mistral",
    "mixtral": "mistral",
    "google": "google",
    "gemma": "google",
    "gemini": "google",
    "deepseek": "deepseek",
    "moonshotai": "moonshot",
    "kimi": "moonshot",
}
"""Lowercase token of a model id (a run of letters: a provider prefix or a model name) -> family.

A model whose id holds no token listed here is refused until its token is added.
A family is the lab whose weights the model comes from: a fine-tune or distill counts for its base
model's family, so the lookup over every token of the id gives a distill both families.
Never add a generic token (``org``, ``instruct``, ``compound``) that would tag unrelated ids.
"""


def families(model: str) -> frozenset[str]:
    """The families of every token of ``model`` found in ``MODEL_FAMILIES``; empty when none is."""
    tokens = re.findall(r"[a-z]+", model.lower())
    return frozenset(MODEL_FAMILIES[token] for token in tokens if token in MODEL_FAMILIES)


def check_independence(judge_model: str, agent_model: str, traced: bool = False) -> None:
    """Stop the run when a model has no known family or the judge shares one with the agent.

    ``traced`` says the agent model was read from a run's traces rather than from ``.env``,
    so the message does not tell the reader to change ``AGENT_MODEL``, which would change nothing.
    """
    traced_note = " (the agent model comes from the run's traces)" if traced else ""
    for model, note in ((judge_model, ""), (agent_model, traced_note)):
        if not families(model):
            raise SystemExit(
                f"the family of {model} is unknown{note}: add its token to MODEL_FAMILIES in eval/judge/run_judge.py"
            )
    if judge_model == agent_model or families(judge_model) & families(agent_model):
        fix = (
            "the agent model comes from the run's traces, so change JUDGE_MODEL in .env"
            if traced
            else "change JUDGE_MODEL or AGENT_MODEL in .env"
        )
        raise SystemExit(f"the judge ({judge_model}) must be of another family than the agent ({agent_model}): {fix}")


def judge_client(config: dict) -> JudgeClient:
    """The judge's client on the configured provider, after checking that it serves the model.

    The SDK retries 429 and 5xx answers and honours ``Retry-After``.
    """
    api_key = os.environ.get("JUDGE_API_KEY")
    if not api_key:
        raise SystemExit("JUDGE_API_KEY is not set: put it in .env (see .env.example)")
    from openai import OpenAI

    client = OpenAI(base_url=config["judge_base_url"] or "https://api.openai.com/v1", api_key=api_key, max_retries=5)
    served = sorted(m.id for m in client.models.list().data)
    if config["judge_model"] not in served:
        raise SystemExit(f"judge model {config['judge_model']!r} is not served by the provider; served: {served}")
    return JudgeClient(
        client, config["judge_model"], config["judge_temperature"], config["judge_max_tokens"],
        config.get("judge_reasoning_effort"),
    )


def traced_agent(records: list) -> dict:
    """What the traces' ``meta`` say about the agent: ``models`` that ran and the ``llm`` modes seen.

    A trace whose ``llm`` is ``offline`` was written by templates, so its
    configured model is not counted among ``models``. Records without a trace
    or without ``meta`` contribute nothing.
    """
    models, modes = set(), set()
    for record in records:
        meta = (record.get("trace") or {}).get("meta") or {}
        if meta.get("llm"):
            modes.add(meta["llm"])
        model = meta.get("agent_model") or meta.get("model")
        if model and meta.get("llm") != "offline":
            models.add(model)
    return {"models": sorted(models), "llm": sorted(modes)}


def agent_phrase(agent: dict) -> str:
    """The report's words for the agent: a model ran, the run was offline, or nothing was recorded."""
    if agent["models"]:
        offline = " (some cases offline)" if "offline" in agent["llm"] else ""
        return "agent " + ", ".join(f"`{m}`" for m in agent["models"]) + offline
    if "offline" in agent["llm"]:
        return "agent offline (no LLM wrote the replies)"
    return "agent model not recorded"


def framework_scorer(backend: str, client: JudgeClient) -> backends.Scorer:
    """The scorer of a framework backend; the framework is imported here, so only this run pays for it.

    An import failure raises, and the caller turns it into that backend's n/a.
    """
    from eval.metrics import frameworks

    return frameworks.scorer(backend, client)


def _records(run_id: str, repetition: Optional[int] = None) -> list[dict]:
    """The records of a run that hold a trace, in file order: of one repetition, or of every one."""
    runs = json.loads((RESULTS / run_id / "traces.json").read_text(encoding="utf-8"))
    return [r for r in runs if r["trace"] is not None and repetition in (None, r["repetition"])]


def judge_run(run_id: str, llm: Callable[[str], str], config: dict, repetition: Optional[int] = None) -> dict:
    """Judge the final turn of every case of a benchmark run, in every repetition or in one.

    ``repetitions`` lists the repetitions judged and ``cases`` counts their traces. A
    malformed judge reply is recorded as that trace's ``error``, never raised. Any other
    failure of ``llm`` (the API) stops the run: the traces already judged are kept and the
    failure goes to the top-level ``error``, which is ``None`` when every trace was asked.
    """
    records = _records(run_id, repetition)
    agent = traced_agent(records)
    for model in agent["models"]:
        check_independence(config["judge_model"], model, traced=True)
    judged, stopped = [], None
    for record in records:
        trace = CaseTrace.from_dict(record["trace"])
        entry = judge.judge_input(trace)
        try:
            verdicts, error = judge.judge(entry, llm), None
        except ValueError as e:
            verdicts, error = None, str(e)
        except Exception as e:
            stopped = f"{type(e).__name__}: {e}"
            break
        judged.append({
            "case_id": trace.case_id, "repetition": record["repetition"], "input": entry, "verdicts": verdicts, "error": error,
        })
    return {
        "run_id": run_id, "repetitions": sorted({r["repetition"] for r in records}), "config": config, "agent": agent,
        "cases": len(records), "judged": judged, "error": stopped,
    }


def _by_case(items: list[dict]) -> dict[str, list[dict]]:
    """The judged traces of each case, cases in order of first appearance."""
    grouped: dict[str, list[dict]] = {}
    for item in items:
        grouped.setdefault(item["case_id"], []).append(item)
    return grouped


def _verdict_cell(items: list[dict], criterion: str) -> str:
    """How many of a case's judged traces got each verdict on ``criterion``; one without verdicts counts as ``error``."""
    given = [item["verdicts"][criterion]["verdict"] if item["verdicts"] else "error" for item in items]
    return " · ".join(f"{v} {given.count(v)}/{len(given)}" for v in (*judge.VERDICTS, "error") if v in given)


def _spread_cell(scores: list[dict], computes: bool) -> str:
    """A case's scores of one metric and backend over the repetitions: mean, and the range when they vary."""
    if not computes:
        return "-"
    if not scores:
        return "not run"
    stats = deterministic.spread([s["value"] for s in scores])
    if stats is None:
        return "n/a"
    if stats["min"] == stats["max"]:
        return f"{stats['mean']:.2f}"
    return f"{stats['mean']:.2f} [{stats['min']:.2f}–{stats['max']:.2f}]"


def _mean_cell(by_repetition: list[list[dict]]) -> str:
    """A stage's scores of one metric and backend: the mean over every case and repetition.

    ``by_repetition`` holds the scores of each repetition. When the repetitions' own means
    differ, their range follows.
    """
    means = [
        sum(values) / len(values)
        for values in ([s["value"] for s in scores if s["value"] is not None] for scores in by_repetition)
        if values
    ]
    values = [s["value"] for scores in by_repetition for s in scores if s["value"] is not None]
    if not any(by_repetition):
        return "not run"
    if not values:
        return "n/a"
    across = f"; {min(means):.2f}–{max(means):.2f} across repetitions" if min(means) != max(means) else ""
    return f"{sum(values) / len(values):.2f} (n={len(values)}{across})"


def _usage_rows(usage: dict) -> list[str]:
    rows, calls, prompt, completion, costs = [], 0, 0, 0, []
    for backend in backends.BACKENDS:
        used = usage.get(backend)
        if used is None:
            rows.append(f"| {backend} | 0 | 0 | 0 | 0 |")
            continue
        cost = "n/a" if used["cost_usd"] is None else f"{used['cost_usd']:.4f}"
        rows.append(f"| {backend} | {used['calls']} | {used['prompt_tokens']} | {used['completion_tokens']} | {cost} |")
        calls, prompt, completion = calls + used["calls"], prompt + used["prompt_tokens"], completion + used["completion_tokens"]
        costs.append(used["cost_usd"])
    total = "n/a" if any(c is None for c in costs) else f"{sum(costs):.4f}"
    return rows + [f"| total | {calls} | {prompt} | {completion} | {total} |"]


def semantic_section(metrics: Optional[dict], config: dict) -> list[str]:
    """The ``## Semantic metrics`` lines of the report, empty before any backend has scored.

    ``metrics["scores"]`` holds one block per repetition; every cell adds the repetitions up.
    """
    if not metrics or not any(metrics["scores"].values()):
        return []
    by_repetition = list(metrics["scores"].values())
    versions = ", ".join(f"{name} {version or 'not installed'}" for name, version in metrics["versions"].items())
    lines = [
        "",
        "## Semantic metrics",
        "",
        f"Judge model `{config['judge_model']}` at `{config['judge_base_url'] or 'OpenAI'}` · {versions}. "
        "n/a means the metric had no input or its backend failed (the reason is listed under the case, "
        "prefixed with error: when the backend failed); not run means the backend produced no score; "
        "- means the backend does not compute the metric.",
        "",
        "### By stage",
        "",
        "| Stage | Metric | " + " | ".join(backends.BACKENDS) + " |",
        "| --- |" + " --- |" * (len(backends.BACKENDS) + 1),
    ]
    for stage, names in backends.STAGES.items():
        for metric in names:
            cells = [
                _mean_cell([
                    [by_metric[metric][b] for by_metric in scores.values() if b in by_metric.get(metric, {})]
                    for scores in by_repetition
                ])
                if b in backends.METRIC_BACKENDS[metric] else "-"
                for b in backends.BACKENDS
            ]
            lines.append(f"| {stage} | {metric} | " + " | ".join(cells) + " |")
    lines += [
        "",
        "### Agreement",
        "",
        "| Metric | Pair | n | Mean abs. diff | Pearson |",
        "| --- | --- | --- | --- | --- |",
    ]
    for metric, pairs in metrics["comparison"].items():
        for pair in pairs:
            mad = "n/a" if pair["mad"] is None else f"{pair['mad']:.2f}"
            pearson = "-" if pair["pearson"] is None else f"{pair['pearson']:.2f}"
            lines.append(f"| {metric} | {pair['pair']} | {pair['n']} | {mad} | {pearson} |")
    lines += ["", "### Per case", ""]
    for case_id in dict.fromkeys(case_id for scores in by_repetition for case_id in scores):
        lines += [
            f"#### `{case_id}`",
            "",
            "| Metric | " + " | ".join(backends.BACKENDS) + " |",
            "| --- |" + " --- |" * len(backends.BACKENDS),
        ]
        reasons: list[str] = []
        for metric, names in backends.METRIC_BACKENDS.items():
            rows = [scores[case_id][metric] for scores in by_repetition if metric in scores.get(case_id, {})]
            if not rows:
                continue
            cells = [_spread_cell([row[b] for row in rows if b in row], b in names) for b in backends.BACKENDS]
            lines.append(f"| {metric} | " + " | ".join(cells) + " |")
            for row in rows:
                for b in backends.BACKENDS:
                    if b in row and row[b]["value"] is None and row[b]["reason"]:
                        reason = f"- {metric} / {b}: {'error: ' if row[b]['error'] else ''}{' '.join(str(row[b]['reason']).split())}"
                        if reason not in reasons:
                            reasons.append(reason)
        lines += [""] + reasons + ([""] if reasons else [])
    lines += [
        "### Usage",
        "",
        "| Backend | Calls | Prompt tokens | Completion tokens | Cost (USD) |",
        "| --- | --- | --- | --- | --- |",
        *_usage_rows(metrics["usage"]),
    ]
    return lines


def _effort(config: dict) -> str:
    """``, reasoning effort <value>`` when the run sent one; older runs do not record it."""
    effort = config.get("judge_reasoning_effort")
    return f", reasoning effort {effort}" if effort else ""


def render(result: dict) -> str:
    config = result["config"]
    lines = [
        f"# LLM judge · run `{result['run_id']}`",
        "",
        f"Judge model `{config['judge_model']}` (temperature {config['judge_temperature']}{_effort(config)}) · "
        f"{agent_phrase(result['agent'])} · prompt and rubric v{config['version']}",
        "",
    ]
    several = len(result["repetitions"]) > 1
    lines += [f"Judged repetition(s): {', '.join(map(str, result['repetitions']))}", ""]
    if several:
        lines += ["Each cell counts the verdicts a case got over the repetitions judged for it.", ""]
    if result["error"]:
        lines += [
            f"**Incomplete run:** the judge stopped after {len(result['judged'])} of {result['cases']} trace(s): "
            f"{result['error']}",
            "",
        ]
    lines += [
        "| Case | " + " | ".join(judge.CRITERIA) + " |",
        "| --- |" + " --- |" * len(judge.CRITERIA),
    ]
    by_case = _by_case(result["judged"])
    for case_id, items in by_case.items():
        if several:
            lines.append(f"| `{case_id}` | " + " | ".join(_verdict_cell(items, c) for c in judge.CRITERIA) + " |")
            continue
        for item in items:
            if item["verdicts"] is None:
                lines.append(f"| `{case_id}` | error: {item['error']} |" + " |" * (len(judge.CRITERIA) - 1))
            else:
                lines.append(f"| `{case_id}` | " + " | ".join(item["verdicts"][c]["verdict"] for c in judge.CRITERIA) + " |")
    lines += semantic_section(result.get("metrics"), config)
    lines += ["", "## Reasons", ""]
    if several:
        lines += ["Each case lists the reasons of its first judged repetition, then every later verdict that differs.", ""]
    for case_id, items in by_case.items():
        lines.append(f"### `{case_id}`")
        reference = None
        for item in items:
            verdicts = item["verdicts"]
            if verdicts is None:
                where = f" (repetition {item['repetition']})" if several else ""
                lines.append(f"- error{where}: {item['error']}")
            elif reference is None:
                reference = verdicts
                lines += [f"- **{c}** — {verdicts[c]['verdict']}: {verdicts[c]['reason']}" for c in judge.CRITERIA]
            else:
                lines += [
                    f"- **{c}** (repetition {item['repetition']}) — {verdicts[c]['verdict']}: {verdicts[c]['reason']}"
                    for c in judge.CRITERIA
                    if verdicts[c]["verdict"] != reference[c]["verdict"]
                ]
        lines.append("")
    lines.append("Manual review: log at least one of these evaluations in `eval/judge/manual_review.md`.")
    return "\n".join(lines) + "\n"


def save(folder: Path, result: dict) -> None:
    """Write ``judge.json`` and ``judge.md`` whole, each through a temp file and ``os.replace``."""
    for name, text in (
        ("judge.json", json.dumps(result, ensure_ascii=False, indent=2)),
        ("judge.md", render(result)),
    ):
        temporary = folder / f"{name}.tmp"
        temporary.write_text(text, encoding="utf-8")
        os.replace(temporary, folder / name)


def _version(package: str) -> Optional[str]:
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def _once(build: Callable[[], Optional[backends.Scorer]]) -> Callable[[], Optional[backends.Scorer]]:
    """``build`` run at most once: later calls return the scorer it made, or raise the error it raised."""
    outcome: list[tuple[Optional[backends.Scorer], Optional[Exception]]] = []

    def remembered() -> Optional[backends.Scorer]:
        if not outcome:
            try:
                outcome.append((build(), None))
            except Exception as e:
                outcome.append((None, e))
        scorer, error = outcome[0]
        if error is not None:
            raise error
        return scorer

    return remembered


def _summary(scores: dict[int, dict[str, dict[str, dict[str, backends.Score]]]]) -> dict:
    """case id -> metric -> backend -> ``spread`` of that score over the repetitions, None when none has a value."""
    values: dict[str, dict[str, dict[str, list[Optional[float]]]]] = {}
    for by_case in scores.values():
        for case_id, by_metric in by_case.items():
            for metric, by_backend in by_metric.items():
                for backend, score in by_backend.items():
                    values.setdefault(case_id, {}).setdefault(metric, {}).setdefault(backend, []).append(score.value)
    return {
        case_id: {m: {b: deterministic.spread(v) for b, v in by_backend.items()} for m, by_backend in by_metric.items()}
        for case_id, by_metric in values.items()
    }


def score_run(result: dict, client: JudgeClient, folder: Path) -> int:
    """Score every judged repetition with every backend in turn; returns the number of failed scores.

    ``judge.json`` and ``judge.md`` are saved after each repetition of each backend, so an
    interrupted run keeps what was scored. A framework's scorer is built once per backend.
    ``comparison`` pairs every case of every repetition.
    """
    repetitions = result["repetitions"]
    records = [r for r in _records(result["run_id"]) if r["repetition"] in repetitions]
    traces = {n: [CaseTrace.from_dict(r["trace"]) for r in records if r["repetition"] == n] for n in repetitions}
    cases = {case["id"]: case for case in load_cases()}
    verdicts = {
        n: {item["case_id"]: item["verdicts"] for item in result["judged"] if item["repetition"] == n} for n in repetitions
    }
    pairs = [(n, trace.case_id) for n in repetitions for trace in traces[n]]
    scores: dict[int, dict[str, dict[str, dict[str, backends.Score]]]] = {n: {} for n in repetitions}
    metrics = {
        "scores": {}, "summary": {}, "usage": {}, "comparison": {},
        "versions": {n: _version(n) for n in ("ragas", "deepeval")},
    }
    result["metrics"] = metrics
    for backend in ("custom", "ragas", "deepeval"):
        build = _once((lambda: None) if backend == "custom" else (lambda backend=backend: framework_scorer(backend, client)))
        for n in repetitions:
            for case_id, by_metric in backends.score_backend(backend, traces[n], cases, verdicts[n], build).items():
                for metric, score in by_metric.items():
                    scores[n].setdefault(case_id, {}).setdefault(metric, {})[backend] = score
            metrics["scores"] = {
                str(repetition): {
                    case_id: {m: {b: s.to_dict() for b, s in by_b.items()} for m, by_b in by_metric.items()}
                    for case_id, by_metric in by_case.items()
                }
                for repetition, by_case in scores.items()
            }
            metrics["summary"] = _summary(scores)
            metrics["usage"] = client.usage()
            flat = {(repetition, case_id): by_metric for repetition, by_case in scores.items() for case_id, by_metric in by_case.items()}
            metrics["comparison"] = compare.compare_scores(backends.scores_for_comparison(flat, pairs))
            save(folder, result)
    every = [s for by_case in scores.values() for by_metric in by_case.values() for by_b in by_metric.values() for s in by_b.items()]
    failed = {b: sum(score.error for backend, score in every if backend == b) for b in backends.BACKENDS}
    for backend, count in failed.items():
        if count:
            print(f"{count} failed score(s) for {backend}", file=sys.stderr)
    return sum(failed.values())


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the LLM judge.")
    parser.add_argument("--check", action="store_true", help="print the configuration and check the models differ")
    parser.add_argument("--calibrate", action="store_true", help="measure agreement with calibration.json")
    parser.add_argument("--run-id", help="judge eval/results/<run_id>/traces.json")
    parser.add_argument("--repetition", type=int, default=None, help="judge only this repetition (default: every one)")
    args = parser.parse_args(argv)

    config = settings()
    agent_model = configured_agent_model()
    check_independence(config["judge_model"], agent_model)
    print(json.dumps(config, indent=2))
    print(f"configured agent model: {agent_model} (a run's traces name the model that ran)")
    if args.check:
        print(f"JUDGE_API_KEY: {'set' if os.environ.get('JUDGE_API_KEY') else 'missing'}")
    if args.check or not (args.calibrate or args.run_id):
        return 0
    if args.run_id and not _records(args.run_id, args.repetition):
        where = f" (repetition {args.repetition})" if args.repetition is not None else ""
        print(f"no traces to judge in {args.run_id}{where}", file=sys.stderr)
        return 1

    client = judge_client(config)
    llm = client.llm("custom")
    status = 0
    if args.calibrate:
        result = {**judge.calibrate(client.llm("calibration")), "config": config, "date": time.strftime("%Y-%m-%d %H:%M:%S")}
        output = RESULTS / "judge" / f"calibration-{time.strftime('%Y%m%d-%H%M%S')}.json"
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result["agreement"], indent=2))
        print(f"{len(result['disagreements'])} disagreement(s) -> {output}")
        if result["judged"] < result["examples"]:
            status = 1
            print(f"incomplete calibration: judged {result['judged']} of {result['examples']} example(s)", file=sys.stderr)
            for item in result["errors"]:
                print(f"  example {item['example']}: {item['error']}", file=sys.stderr)
            if result["error"]:
                print(f"  stopped: {result['error']}", file=sys.stderr)
    if args.run_id:
        result = judge_run(args.run_id, llm, config, args.repetition)
        folder = RESULTS / args.run_id
        save(folder, result)
        with_verdicts = sum(item["verdicts"] is not None for item in result["judged"])
        print(
            f"judged {with_verdicts} of {result['cases']} trace(s) in {len(result['repetitions'])} repetition(s) "
            f"-> {folder / 'judge.md'}"
        )
        if with_verdicts < result["cases"]:
            status = 1
            print(f"incomplete run: {result['cases'] - with_verdicts} trace(s) without verdicts", file=sys.stderr)
            if result["error"]:
                print(f"  stopped: {result['error']}", file=sys.stderr)
        if score_run(result, client, folder):
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
