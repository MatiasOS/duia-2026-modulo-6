"""Benchmark runner.

Runs every case through an assistant once per repetition, persists the traces,
evaluates them from what was persisted, and writes the input / expected /
observed / validation record the assignment requires.

    python3 eval/run_benchmark.py                                    # mock
    python3 eval/run_benchmark.py --assistant src.agent:OutfitAssistant   # real agent
    python3 eval/run_benchmark.py --repetitions 3 --run-id delivery

Output goes to ``eval/results/<run_id>/``: ``traces.json``, ``results.json``
and ``report.md``. Exit code 0 only when every case passes its hard checks in
every repetition, so the benchmark works as a regression suite.

An assistant whose ``describe()`` reports ``admin_overrides`` (settings saved from
the admin page that differ from the code's) is refused with exit code 2 before
anything is written: such a run does not reproduce from the commit.
``--allow-admin-overrides`` runs it anyway, and the report says so.

Run as a script, it imports through the repo root like everyone else and drops
``eval/`` from ``sys.path``, so ``contract`` is never imported twice.
"""
from __future__ import annotations

import argparse
import json
import platform
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__ in (None, ""):
    sys.path[:] = [str(ROOT)] + [p for p in sys.path if Path(p or ".").resolve() != ROOT / "eval"]

from eval import harness, oracle  # noqa: E402
from eval.contract import CaseTrace  # noqa: E402
from eval.metrics import deterministic, latency  # noqa: E402
from eval.metrics.checks import hard_checks_pass  # noqa: E402
from eval.metrics.conformance import check_conformance  # noqa: E402
from eval.seed import Seed, load  # noqa: E402

CASES = ROOT / "eval" / "fixtures" / "cases.json"
RESULTS = ROOT / "eval" / "results"
DEFAULT_ASSISTANT = "eval.mock_assistant:assistant"
ORDERS = ("semantic", "context", "hybrid")
CHECK_GROUPS = ("conformance", "checks")


def load_cases(path: Path = CASES) -> list[dict]:
    with open(path, encoding="utf-8") as f:
        return json.load(f)["cases"]


def run(assistant, cases: list[dict], repetitions: int) -> list[dict]:
    """One trace per case and repetition.

    A crash of the assistant is recorded as that repetition's error, and a trace
    that cannot be serialized as a malformed trace. Neither is raised.
    """
    runs = []
    for repetition in range(1, repetitions + 1):
        for case in cases:
            record = {"case_id": case["id"], "repetition": repetition, "trace": None, "error": None}
            try:
                trace = harness.run_case(assistant, case)
            except Exception as e:
                record["error"] = f"{type(e).__name__}: {e}"
            else:
                try:
                    data = trace.to_dict()
                    json.dumps(data, ensure_ascii=False).encode("utf-8")
                except Exception as e:
                    record["error"] = _malformed(e)
                else:
                    record["trace"] = data
            runs.append(record)
    return runs


def _observed(trace: CaseTrace, repetition: int) -> dict:
    final = CaseTrace(trace.case_id, [trace.turns[-1]]).to_dict()["turns"][0]
    return {
        "repetition": repetition,
        "decisions": [t.decision for t in trace.turns],
        "responses": [t.response for t in trace.turns],
        "final": {k: final[k] for k in ("context", "recommendation", "missing", "citations")},
    }


def _malformed(error: Exception) -> str:
    """The ``error`` of a repetition whose trace could not be serialized, parsed, checked or measured."""
    return f"malformed trace: {type(error).__name__}: {error}"


def _tally(items: list) -> list[tuple[object, int]]:
    """Each distinct item with how often it appears, most frequent first; ties keep the order of first appearance.

    Items are compared, not hashed, so a list counts like any other value.
    """
    counts: list[list] = []
    for item in items:
        entry = next((c for c in counts if c[0] == item), None)
        if entry is None:
            counts.append([item, 1])
        else:
            entry[1] += 1
    return [(item, count) for item, count in sorted(counts, key=lambda c: -c[1])]


def _check_rates(repetitions: list[dict]) -> dict:
    """Per check, how many of the repetitions that evaluated it passed it.

    ``detail`` is the one of the first repetition that failed the check, or of the first that evaluated it.
    """
    rates: dict = {group: {} for group in CHECK_GROUPS}
    for evaluated in repetitions:
        for group in CHECK_GROUPS:
            for name, check in evaluated[group].items():
                rate = rates[group].setdefault(
                    name, {"hard": check["hard"], "passed": 0, "evaluated": 0, "detail": check["detail"]}
                )
                if not check["passed"] and rate["passed"] == rate["evaluated"]:
                    rate["detail"] = check["detail"]
                rate["evaluated"] += 1
                rate["passed"] += int(check["passed"])
    return rates


def _retrieval_spread(measured: list[dict]) -> dict | None:
    """The retrieval metrics of the repetitions that have them, each as a ``spread``."""
    if not measured:
        return None
    return {key: deterministic.spread([m[key] for m in measured]) for key in ("retrieved", "recall", "precision", "mrr")}


def _ranking_spread(measured: list[dict]) -> dict | None:
    """The ranking metrics of the repetitions that have them: spreads, and how often each item ranked first."""
    if not measured:
        return None
    out: dict = {
        "repetitions": len(measured),
        "viable": measured[0]["viable"],
        "tau_semantic_hybrid": deterministic.spread([m["tau_semantic_hybrid"] for m in measured]),
    }
    for order in ORDERS:
        firsts = [m[order]["order"][0] for m in measured if m[order]["order"]]
        out[order] = {
            "first": [{"id": item, "repetitions": count} for item, count in _tally(firsts)],
            "style_ndcg": deterministic.spread([m[order]["style_ndcg"] for m in measured]),
            "utility_ndcg": deterministic.spread([m[order]["utility_ndcg"] for m in measured]),
        }
    return out


def evaluate(cases: list[dict], runs: list[dict], seed: Seed) -> tuple[list[dict], list[CaseTrace]]:
    """Per case: the checks and metrics of every repetition, and what they add up to.

    ``check_rates``, ``decisions``, ``retrieval`` and ``ranking`` cover every well-formed
    repetition; ``observed`` is the output of the first one. A trace that cannot be parsed,
    checked or measured fails its repetition as a malformed trace and stays out of all of
    them, so one broken field never stops the run. Returns the results and the traces that
    were evaluated.
    """
    results, accepted = [], []
    for case in cases:
        repetitions, traces, observed = [], [], None
        for record in (r for r in runs if r["case_id"] == case["id"]):
            evaluated = {
                "repetition": record["repetition"], "error": record["error"],
                "conformance": {}, "checks": {}, "retrieval": None, "ranking": None,
            }
            if record["trace"] is not None and record["trace"]["turns"]:
                try:
                    trace = CaseTrace.from_dict(record["trace"])
                    conformance = check_conformance(case["input"]["messages"], trace, seed)
                    checks = deterministic.check_case(case, trace, seed)
                    retrieval = deterministic.retrieval_metrics(case, trace)
                    ranking = deterministic.ranking_metrics(case, trace, seed)
                except Exception as e:
                    evaluated["error"] = _malformed(e)
                    evaluated["passed"] = False
                else:
                    evaluated.update(conformance=conformance, checks=checks, retrieval=retrieval, ranking=ranking)
                    evaluated["passed"] = all(hard_checks_pass(evaluated[group]) for group in CHECK_GROUPS)
                    traces.append(trace)
                    if observed is None:
                        observed = _observed(trace, record["repetition"])
            else:
                evaluated["error"] = record["error"] or "the trace has no turns"
                evaluated["passed"] = False
            repetitions.append(evaluated)
        accepted += traces
        results.append({
            "id": case["id"],
            "title": case["title"],
            "type": case["type"],
            "input": case["input"],
            "expected": case["expected"],
            "observed": observed,
            "decisions": [
                {"sequence": sequence, "repetitions": count}
                for sequence, count in _tally([[t.decision for t in trace.turns] for trace in traces])
            ],
            "repetitions": repetitions,
            "passed_repetitions": sum(r["passed"] for r in repetitions),
            "passed": all(r["passed"] for r in repetitions),
            "check_rates": _check_rates(repetitions),
            "retrieval": _retrieval_spread([r["retrieval"] for r in repetitions if r["retrieval"]]),
            "ranking": _ranking_spread([r["ranking"] for r in repetitions if r["ranking"]]),
        })
    return results, accepted


def _admin_overrides(assistant) -> list[str]:
    """The admin sections the assistant runs with, as its ``describe()`` reports them; none without one."""
    describe = getattr(assistant, "describe", None)
    if not callable(describe):
        return []
    return list(describe().get("admin_overrides") or [])


def _commit(root: Path = ROOT) -> str | None:
    """The short hash of ``HEAD`` in ``root``, with ``-dirty`` when what the run depends on has uncommitted changes.

    Only ``src/``, ``eval/``, ``data/`` and ``run.py`` count, so stray files elsewhere in the
    checkout do not mark the run. ``eval/results/`` is left out because a run writes its
    ``traces.json`` there before this is read. ``None`` outside a git checkout or without git.
    """
    def git(*arguments: str) -> str:
        return subprocess.run(["git", *arguments], cwd=root, capture_output=True, text=True, timeout=5).stdout.strip()

    try:
        commit = git("rev-parse", "--short", "HEAD")
        if not commit:
            return None
        changes = git("status", "--porcelain", "--untracked-files=all",
                      "--", "src", "eval", "data", "run.py", ":(exclude)eval/results")
    except (OSError, subprocess.SubprocessError):
        return None
    return f"{commit}-dirty" if changes else commit


def summarize(cases: list[dict], traces: list[CaseTrace], results: list[dict], seed: Seed, args, run_id: str) -> dict:
    """The run's totals over every evaluated trace: one per case and well-formed repetition."""
    ranked = [repetition["ranking"] for r in results for repetition in r["repetitions"] if repetition["ranking"]]
    budgets = sorted({c["context"]["budget"] for c in cases if c["context"]["budget"]})
    usages = [
        {key: value for key, value in t.usage.items() if isinstance(value, (int, float))}
        for trace in traces
        for t in trace.turns
    ]
    return {
        "run_id": run_id,
        "date": time.strftime("%Y-%m-%d %H:%M:%S"),
        "assistant": args.assistant,
        "repetitions": args.repetitions,
        "python": platform.python_version(),
        "commit": _commit(),
        "agent_meta": next((trace.meta for trace in traces if trace.meta), {}),
        "cases": len(results),
        "cases_passed": sum(r["passed"] for r in results),
        "first_viable": {
            order: deterministic.first_viable_rate([(r[order]["order"], set(r["viable"])) for r in ranked])
            for order in ORDERS
        },
        "latency": {
            "measured_turns": latency.aggregate_turns(traces),
            "reported_stages": latency.aggregate_stages(traces),
        },
        "usage": {
            key: sum(u.get(key, 0) for u in usages)
            for key in sorted({k for u in usages for k in u})
        },
        "llm_error_turns": {"turns": sum(1 for u in usages if u.get("llm_errors", 0) > 0), "of": len(usages)},
        "fairness_by_size": {
            "budgets": budgets,
            "groups": deterministic.fairness_by_group(oracle.coverage_by_size(seed, budgets)),
        },
    }


def _num(value, spec: str = ".3f") -> str:
    return "n/a" if value is None else format(value, spec)


def _money(amount: float) -> str:
    return "$" + f"{amount:,.0f}".replace(",", ".")


def _spread(stats: dict | None, spec: str = ".3f") -> str:
    """A ``deterministic.spread`` as ``mean [min–max]``; the value alone when it never varied, n/a without values."""
    if stats is None:
        return "n/a"
    mean = format(stats["mean"], spec)
    if stats["min"] == stats["max"]:
        return mean
    return f"{mean} [{format(stats['min'], spec)}–{format(stats['max'], spec)}]"


def _status(rate: dict) -> str:
    """PASS only when the check passed in every repetition that evaluated it."""
    if rate["passed"] == rate["evaluated"]:
        return "PASS"
    return "FAIL" if rate["hard"] else "DIFFERS"


def _fraction(rate: dict) -> str:
    return f"{rate['passed']}/{rate['evaluated']}"


def _decisions_cell(decisions: list[dict]) -> str:
    """The decisions of a case: the sequence alone when every repetition took it, else each one with its share."""
    def arrows(sequence: list) -> str:
        return " → ".join(map(str, sequence))

    if not decisions:
        return "—"
    if len(decisions) == 1:
        return arrows(decisions[0]["sequence"])
    total = sum(d["repetitions"] for d in decisions)
    return "; ".join(f"{arrows(d['sequence'])} ({d['repetitions']}/{total})" for d in decisions)


def _check_lines(rates: dict) -> list[str]:
    """Console lines for one case: failures in full with their fraction, groups that always pass collapsed."""
    lines = []
    for group, prefix, label in (
        ("conformance", "", "contract invariants hold"),
        ("checks", "context.", "slots match the reference"),
    ):
        checks = rates[group]
        collapsible = [n for n in checks if n.startswith(prefix)]
        if collapsible and all(_status(checks[n]) == "PASS" for n in collapsible):
            lines.append(f"    - {group}.{prefix.rstrip('.') or '*'}: PASS · {len(collapsible)} {label}")
        else:
            collapsible = []
        lines += [
            f"    - {group}.{name}: {_status(rate)} ({_fraction(rate)}) · {rate['detail']}"
            for name, rate in checks.items()
            if name not in collapsible
        ]
    return lines


def _metric_lines(summary: dict, results: list[dict]) -> list[str]:
    """Metric sections, shared by the console and the markdown report."""
    lines = ["", "## Retrieval (final turn, against `relevant_contexts`)", ""]
    with_retrieval = [r for r in results if r["retrieval"]]
    for r in with_retrieval:
        m = r["retrieval"]
        lines.append(
            f"- {r['id']}: n={m['retrieved']['n']} · {_spread(m['retrieved'], '.0f')} retrieved · "
            f"recall {_spread(m['recall'])} · precision {_spread(m['precision'])} · MRR {_spread(m['mrr'])}"
        )
    if not with_retrieval:
        lines.append("- no case has labeled retrieval")

    lines += ["", "## Ordering: semantic vs. context vs. hybrid (NDCG@5)", ""]
    for r in (r for r in results if r["ranking"]):
        m = r["ranking"]
        lines.append(
            f"- {r['id']}: n={m['repetitions']} · τ(semantic, hybrid) {_spread(m['tau_semantic_hybrid'])} · "
            f"viable {m['viable'] or 'none'}"
        )
        for order in ORDERS:
            firsts = ", ".join(f"{f['id']} ({f['repetitions']}/{m['repetitions']})" for f in m[order]["first"])
            lines.append(
                f"    - {order}: first {firsts or '—'} · "
                f"style NDCG {_spread(m[order]['style_ndcg'])} · utility NDCG {_spread(m[order]['utility_ndcg'])}"
            )
    rates = " · ".join(f"{order} {_num(summary['first_viable'][order], '.0%')}" for order in ORDERS)
    lines.append(f"- queries whose first item is viable (only where something is viable): {rates}")

    fairness = summary["fairness_by_size"]
    lines += ["", "## Catalog coverage by size (night wedding, summer)", ""]
    lines.append(f"Budget grid: {fairness['budgets']}. Agent-independent: it measures the stock.")
    lines.append("")
    for size, group in fairness["groups"].items():
        price = group["avg_price"]
        cheapest = "no viable jacket" if price is None else f"cheapest viable jacket, on average {_money(price)}"
        lines.append(f"- size {size}: coverage {group['coverage']:.0%} of {group['queries']} queries · {cheapest}")

    lines += ["", "## Latency", ""]
    turns = summary["latency"]["measured_turns"]
    if turns:
        p95 = "n/a" if turns["p95"] is None else f"{turns['p95']:.2f} ms"
        lines.append(
            f"- turn (measured by the harness): n={turns['n']} · p50 {turns['p50']:.2f} ms · "
            f"mean {turns['mean']:.2f} ms · p95 {p95} · max {turns['max']:.2f} ms"
        )
    for name, s in summary["latency"]["reported_stages"].items():
        lines.append(
            f"- {name} (reported by the agent): n={s['n']} · p50 {s['p50']:.2f} ms · "
            f"mean {s['mean']:.2f} ms · max {s['max']:.2f} ms"
        )
    lines.append(f"- p95 is reported from {latency.MIN_SAMPLES_P95} samples on; with fewer it is just the maximum.")
    usage = summary["usage"]
    lines.append("- usage: " + (", ".join(f"{k}={v}" for k, v in usage.items()) if usage else "the assistant reports no tokens or cost"))
    fallbacks = summary["llm_error_turns"]
    lines.append(f"- turns with `llm_errors` (the LLM failed and rules answered): {fallbacks['turns']} of {fallbacks['of']}")
    return lines


def print_summary(summary: dict, results: list[dict]) -> None:
    print("=" * 78)
    print(f"BENCHMARK · {summary['assistant']} · run {summary['run_id']} · {summary['repetitions']} repetition(s)")
    print("=" * 78)
    for r in results:
        verdict = "PASSED" if r["passed"] else "FAILED"
        print(f"\n[{r['id']}] {r['title']} — {verdict} ({r['passed_repetitions']}/{len(r['repetitions'])} repetitions)")
        lines = [
            f"    - ERROR (repetition {evaluated['repetition']}): {evaluated['error']}"
            for evaluated in r["repetitions"]
            if evaluated["error"]
        ]
        print("\n".join(lines + _check_lines(r["check_rates"])))
    print("\n".join(line.replace("## ", "").replace("`", "") for line in _metric_lines(summary, results)))
    print("\n" + "=" * 78)
    print(f"RESULT: {summary['cases_passed']}/{summary['cases']} cases passed")


def render_report(summary: dict, results: list[dict]) -> str:
    def block(data) -> list[str]:
        return ["```json", json.dumps(data, ensure_ascii=False, indent=2), "```"]

    lines = [
        "# Benchmark · Outfit assistant",
        "",
        f"Run `{summary['run_id']}` · {summary['date']} · assistant `{summary['assistant']}` · "
        f"{summary['repetitions']} repetition(s) · Python {summary['python']} · commit `{summary['commit'] or 'n/a'}`",
        "",
        "Agent: " + (", ".join(f"{k} `{v}`" for k, v in summary["agent_meta"].items()) or "no metadata reported"),
        "",
    ]
    if summary["admin_overrides"]:
        lines += [
            f"**Admin overrides: {', '.join(summary['admin_overrides'])}.** This run used settings saved from the "
            "admin page; it does not reproduce from the commit alone.",
            "",
        ]
    lines += [
        f"**Result: {summary['cases_passed']}/{summary['cases']} cases passed.** "
        "A case passes when every hard check (contract conformance and case checks) passes in every repetition. "
        "Soft checks are reported as DIFFERS and never fail a case.",
        "",
        "| Case | Type | Observed decisions | Repetitions passed | Result |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r in results:
        lines.append(
            f"| `{r['id']}` | {r['type']} | {_decisions_cell(r['decisions'])} | "
            f"{r['passed_repetitions']}/{len(r['repetitions'])} | {'PASSED' if r['passed'] else 'FAILED'} |"
        )

    for r in results:
        user_id = r["input"]["user_id"]
        who = f"user `{user_id}`" if user_id else "new user, no history"
        lines += ["", f"## `{r['id']}` — {r['title']}", "", f"### Input ({who})", ""]
        lines += [f"{i}. {m}" for i, m in enumerate(r["input"]["messages"], start=1)]
        lines += ["", "### Expected result", ""] + block(r["expected"])
        if r["observed"]:
            lines += ["", f"### Observed output (repetition {r['observed']['repetition']})", ""]
            for i, (decision, response) in enumerate(zip(r["observed"]["decisions"], r["observed"]["responses"]), start=1):
                lines += [f"{i}. **{decision}** — {response}"]
            lines += ["", "Final turn:", ""] + block(r["observed"]["final"])
        else:
            lines += ["", "### Observed output", "", "No trace."]
        lines += ["", "### Validation result", ""]
        rates = [(group, name, rate) for group in CHECK_GROUPS for name, rate in r["check_rates"][group].items()]
        if rates:
            lines += [
                "Repetitions: how many of the repetitions that evaluated the check passed it. "
                "Detail: the first repetition that did not pass, or the first one.",
                "",
                "| Check | Kind | Result | Repetitions | Detail |",
                "| --- | --- | --- | --- | --- |",
            ]
            for group, name, rate in rates:
                detail = rate["detail"].replace("|", "\\|")
                lines.append(
                    f"| `{group}.{name}` | {'hard' if rate['hard'] else 'soft'} | {_status(rate)} | {_fraction(rate)} | {detail} |"
                )
            lines.append("")
        for evaluated in r["repetitions"]:
            if evaluated["error"]:
                lines += [f"**Error (repetition {evaluated['repetition']}):** {evaluated['error']}", ""]
    lines += _metric_lines(summary, results)
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point; returns the exit code.

    It persists the traces first, then evaluates what was persisted: the files are the evidence.
    """
    parser = argparse.ArgumentParser(description="Run the outfit assistant benchmark.")
    parser.add_argument("--assistant", default=DEFAULT_ASSISTANT, help="module:attribute of the assistant")
    parser.add_argument("--repetitions", type=int, default=1, help="times each case is run")
    parser.add_argument("--run-id", default=None, help="name of the run (default: date and time)")
    parser.add_argument("--output", default=None, help="output directory (default: eval/results/<run_id>)")
    parser.add_argument("--allow-admin-overrides", action="store_true",
                        help="run an assistant that reports admin overrides; the report marks the run")
    args = parser.parse_args(argv)
    if args.repetitions < 1:
        parser.error("--repetitions must be at least 1")

    cases, seed = load_cases(), load()
    assistant = harness.load_assistant(args.assistant)
    overrides = _admin_overrides(assistant)
    if overrides and not args.allow_admin_overrides:
        print(f"benchmark refused: the assistant runs with admin overrides in {', '.join(overrides)}. "
              "Reset those sections from the admin page or delete admin_settings.json from the storage, "
              "or pass --allow-admin-overrides to run anyway; the report will say so.", file=sys.stderr)
        return 2
    if overrides:
        print(f"warning: running with admin overrides in {', '.join(overrides)} (--allow-admin-overrides); "
              "report.md marks this run", file=sys.stderr)
    run_id = args.run_id or time.strftime("%Y%m%d-%H%M%S")
    output = Path(args.output) if args.output else RESULTS / run_id
    output.mkdir(parents=True, exist_ok=True)

    traces_path = output / "traces.json"
    traces_path.write_text(
        json.dumps(run(assistant, cases, args.repetitions), ensure_ascii=False, indent=2), encoding="utf-8"
    )
    runs = json.loads(traces_path.read_text(encoding="utf-8"))

    results, traces = evaluate(cases, runs, seed)
    summary = summarize(cases, traces, results, seed, args, run_id)
    summary["admin_overrides"] = overrides
    (output / "results.json").write_text(
        json.dumps({"summary": summary, "cases": results}, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output / "report.md").write_text(render_report(summary, results), encoding="utf-8")

    print_summary(summary, results)
    print(f"Evidence: {output}")
    return 0 if summary["cases_passed"] == summary["cases"] else 1


if __name__ == "__main__":
    sys.exit(main())
