"""LLM judge for what code cannot check: the prose of the answer.

Deterministic checks read the structured trace; the judge reads the text.
It is provider-agnostic: the model is a callable ``llm(prompt) -> str`` handed
in by the caller, so choosing the judge model touches no code here.

A judge is a model too. Before trusting it, run ``calibrate`` against the
hand-labeled examples and log a manual review (``manual_review.md``).
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable

from eval.contract import CaseTrace, Turn

DIR = Path(__file__).resolve().parent

VERSION = "1"
"""Bump when prompt.md or rubric.md change, and record it with every result."""

CRITERIA = (
    "relevant_evidence",
    "grounded_answer",
    "right_action",
    "explains_fit",
    "separates_own_garments",
)
"""One verdict each; defined in rubric.md."""
VERDICTS = ("yes", "no", "na")

LLM = Callable[[str], str]


def build_evidence(turn: Turn) -> list[str]:
    """Everything the answer may lean on: retrieved sources and tool results.

    Prices and stock come from the stock tool, not from the product sheets.
    Leaving the tool results out would make a correct answer look like a
    hallucination.
    """
    evidence = [f"[{c.id}] ({c.kind}) {c.text}" for c in turn.retrieved_contexts]
    for tc in turn.tool_calls:
        arguments = ", ".join(f"{k}={v}" for k, v in tc.arguments.items())
        result = ", ".join(f"{k}={v}" for k, v in tc.result.items())
        evidence.append(f"[{tc.name}({arguments})] {result}")
    return evidence


def judge_input(trace: CaseTrace) -> dict:
    """What the judge sees to assess the final turn of a trace."""
    final = trace.turns[-1]
    conversation = []
    for turn in trace.turns[:-1]:
        conversation += [
            {"role": "user", "text": turn.user_input},
            {"role": "assistant", "text": turn.response},
        ]
    conversation.append({"role": "user", "text": final.user_input})
    return {
        "conversation": conversation,
        "evidence": build_evidence(final),
        "decision": final.decision,
        "response": final.response,
    }


MARKER = re.compile(r"\{\{(\w+)\}\}")
"""A ``{{name}}`` placeholder in prompt.md."""


def build_prompt(entry: dict) -> str:
    """Fill prompt.md's markers in a single pass over the template.

    Inserted text is never scanned again, so a message or an evidence text that
    contains a marker reaches the judge as written. A marker with no field stays
    as it is.
    """
    fields = {
        "conversation": "\n".join(f"{m['role']}: {m['text']}" for m in entry["conversation"]),
        "evidence": "\n".join(f"- {e}" for e in entry["evidence"]) or "(none)",
        "decision": entry["decision"],
        "response": entry["response"],
    }
    template = (DIR / "prompt.md").read_text(encoding="utf-8")
    return MARKER.sub(lambda marker: fields.get(marker.group(1), marker.group(0)), template)


def find_verdicts_object(output: str) -> dict:
    """The first JSON object in the reply that names a criterion, wherever it starts and ends.

    Decoding starts at each ``{`` and stops where the object closes, so braces in
    the text before or after it, or another object without criteria, do not hide it.
    Raises ValueError when there is none, with the first decoding error if any
    (where a reply cut off at the token limit broke), since the reply is not kept.
    """
    decoder = json.JSONDecoder()
    first_error = None
    for start in (i for i, char in enumerate(output) if char == "{"):
        try:
            data, _ = decoder.raw_decode(output, start)
        except json.JSONDecodeError as e:
            first_error = first_error or e
            continue
        if isinstance(data, dict) and any(criterion in data for criterion in CRITERIA):
            return data
    detail = f": {first_error}" if first_error else ""
    raise ValueError(f"the judge returned no JSON{detail}")


def parse(output: str) -> dict:
    """Parse the judge's JSON into {criterion: {verdict, reason}}. Raises ValueError if malformed.

    Text around the JSON object is ignored, braces included.
    """
    data = find_verdicts_object(output)
    verdicts = {}
    for criterion in CRITERIA:
        item = data.get(criterion)
        if not isinstance(item, dict) or item.get("verdict") not in VERDICTS:
            raise ValueError(f"invalid verdict for {criterion}: {item!r}")
        verdicts[criterion] = {"verdict": item["verdict"], "reason": str(item.get("reason", ""))}
    return verdicts


def judge(entry: dict, llm: LLM) -> dict:
    """One judgment: {criterion: {verdict, reason}}."""
    return parse(llm(build_prompt(entry)))


def load_calibration() -> list[dict]:
    with open(DIR / "calibration.json", encoding="utf-8") as f:
        return json.load(f)["examples"]


def calibrate(llm: LLM, examples: list[dict] | None = None) -> dict:
    """Agreement of the judge with the hand labels, per criterion, plus every disagreement.

    Agreement is measured over the ``judged`` examples, reported next to the
    ``examples`` asked for so a partial calibration does not pass for a full one.
    A malformed reply skips that example and is listed in ``errors``. Any other
    failure of ``llm`` (the API) stops the calibration: what was judged is kept and
    the failure goes to ``error``, which is ``None`` when every example was asked.
    """
    examples = load_calibration() if examples is None else examples
    hits = dict.fromkeys(CRITERIA, 0)
    disagreements, errors, error, judged = [], [], None, 0
    for example in examples:
        try:
            verdicts = judge(example["input"], llm)
        except ValueError as e:
            errors.append({"example": example["id"], "error": str(e)})
            continue
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
            break
        judged += 1
        for criterion in CRITERIA:
            verdict, human = verdicts[criterion]["verdict"], example["labels"][criterion]
            if verdict == human:
                hits[criterion] += 1
            else:
                disagreements.append({
                    "example": example["id"], "criterion": criterion, "human": human, "judge": verdict,
                    "judge_reason": verdicts[criterion]["reason"],
                })
    return {
        "version": VERSION,
        "examples": len(examples),
        "judged": judged,
        "agreement": {c: hits[c] / judged for c in CRITERIA} if judged else {},
        "disagreements": disagreements,
        "errors": errors,
        "error": error,
    }
