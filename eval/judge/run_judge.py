"""Run the LLM judge on an OpenAI-compatible provider: calibrate it, or judge a benchmark run.

    python -m eval.judge.run_judge --check                      # configuration only, no LLM call
    python -m eval.judge.run_judge --calibrate                  # agreement with calibration.json
    python -m eval.judge.run_judge --run-id delivery            # judge eval/results/delivery/traces.json

The provider comes from ``.env``: ``JUDGE_BASE_URL`` (empty means OpenAI; Groq is
``https://api.groq.com/openai/v1``, DeepSeek ``https://api.deepseek.com``), ``JUDGE_API_KEY``
and ``JUDGE_MODEL`` (default ``gpt-4.1-mini``). To switch provider, change those three.
The agent model is read from the run's traces, which
record the model that ran; ``AGENT_MODEL`` is only checked at start-up and by
``--check``.

The judge must not be the agent's model nor of its family (self-preference,
rubric.md). Families come from ``MODEL_FAMILIES``, looked up by any token of the
model id, so a prefixed and an unprefixed id of one family match; an id with no
known token stops the run until it is added. ``judge.py`` stays
provider-agnostic; this module only builds the client that gives it the ``llm(prompt) -> str`` it expects.
"""
from __future__ import annotations

import argparse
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

from eval.contract import CaseTrace  # noqa: E402
from eval.judge import judge  # noqa: E402
from eval.judge.client import JudgeClient  # noqa: E402

RESULTS = ROOT / "eval" / "results"
DEFAULT_JUDGE_MODEL = "gpt-4.1-mini"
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
    return {
        "judge_base_url": os.environ.get("JUDGE_BASE_URL") or None,
        "judge_model": os.environ.get("JUDGE_MODEL") or DEFAULT_JUDGE_MODEL,
        "judge_temperature": float(os.environ.get("JUDGE_TEMPERATURE") or 0),
        "judge_max_tokens": int(os.environ.get("JUDGE_MAX_TOKENS") or 4096),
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

    client = OpenAI(base_url=config["judge_base_url"], api_key=api_key, max_retries=5)
    served = sorted(m.id for m in client.models.list().data)
    if config["judge_model"] not in served:
        raise SystemExit(f"judge model {config['judge_model']!r} is not served by the provider; served: {served}")
    return JudgeClient(client, config["judge_model"], config["judge_temperature"], config["judge_max_tokens"])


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


def judge_run(run_id: str, llm: Callable[[str], str], config: dict, repetition: int = 1) -> dict:
    """Judge the final turn of every case of a benchmark run (one repetition).

    ``cases`` counts the cases of that repetition with a trace. A malformed judge
    reply is recorded as the case's ``error``, never raised. Any other failure of
    ``llm`` (the API) stops the run: the cases already judged are kept and the
    failure goes to the top-level ``error``, which is ``None`` when every case was
    asked.
    """
    runs = json.loads((RESULTS / run_id / "traces.json").read_text(encoding="utf-8"))
    records = [r for r in runs if r["repetition"] == repetition and r["trace"] is not None]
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
        judged.append({"case_id": trace.case_id, "input": entry, "verdicts": verdicts, "error": error})
    return {
        "run_id": run_id, "repetition": repetition, "config": config, "agent": agent,
        "cases": len(records), "judged": judged, "error": stopped,
    }


def render(result: dict) -> str:
    config = result["config"]
    lines = [
        f"# LLM judge · run `{result['run_id']}`",
        "",
        f"Judge model `{config['judge_model']}` (temperature {config['judge_temperature']}) · "
        f"{agent_phrase(result['agent'])} · prompt and rubric v{config['version']}",
        "",
    ]
    if result["error"]:
        lines += [
            f"**Incomplete run:** the judge stopped after {len(result['judged'])} of {result['cases']} case(s): "
            f"{result['error']}",
            "",
        ]
    lines += [
        "| Case | " + " | ".join(judge.CRITERIA) + " |",
        "| --- |" + " --- |" * len(judge.CRITERIA),
    ]
    for item in result["judged"]:
        if item["verdicts"] is None:
            lines.append(f"| `{item['case_id']}` | error: {item['error']} |" + " |" * (len(judge.CRITERIA) - 1))
            continue
        lines.append(f"| `{item['case_id']}` | " + " | ".join(item["verdicts"][c]["verdict"] for c in judge.CRITERIA) + " |")
    lines += ["", "## Reasons", ""]
    for item in result["judged"]:
        lines.append(f"### `{item['case_id']}`")
        if item["verdicts"] is None:
            lines.append(f"- error: {item['error']}")
        else:
            lines += [f"- **{c}** — {item['verdicts'][c]['verdict']}: {item['verdicts'][c]['reason']}" for c in judge.CRITERIA]
        lines.append("")
    lines.append("Manual review: log at least one of these evaluations in `eval/judge/manual_review.md`.")
    return "\n".join(lines) + "\n"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run the LLM judge.")
    parser.add_argument("--check", action="store_true", help="print the configuration and check the models differ")
    parser.add_argument("--calibrate", action="store_true", help="measure agreement with calibration.json")
    parser.add_argument("--run-id", help="judge eval/results/<run_id>/traces.json")
    parser.add_argument("--repetition", type=int, default=1)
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

    llm = judge_client(config).llm("custom")
    status = 0
    if args.calibrate:
        result = {**judge.calibrate(llm), "config": config, "date": time.strftime("%Y-%m-%d %H:%M:%S")}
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
        (folder / "judge.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        (folder / "judge.md").write_text(render(result), encoding="utf-8")
        with_verdicts = sum(item["verdicts"] is not None for item in result["judged"])
        print(f"judged {with_verdicts} of {result['cases']} case(s) -> {folder / 'judge.md'}")
        if with_verdicts < result["cases"]:
            status = 1
            print(f"incomplete run: {result['cases'] - with_verdicts} case(s) without verdicts", file=sys.stderr)
            if result["error"]:
                print(f"  stopped: {result['error']}", file=sys.stderr)
    return status


if __name__ == "__main__":
    raise SystemExit(main())
