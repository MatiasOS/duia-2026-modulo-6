"""RAGAS scorer: scores from scripted LLM replies, no network and no real embedding model."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

from pydantic import ValidationError
from ragas.embeddings.base import BaseRagasEmbedding

from eval.judge.client import JudgeClient
from eval.metrics import frameworks
from eval.metrics.backends import ragas_row
from eval.tests.doubles import FakeOpenAI, cases, mock_trace

ROOT = Path(__file__).resolve().parents[2]


class FakeEmbeddings(BaseRagasEmbedding):
    """Embeds every text as the same vector."""

    def embed_text(self, text: str, **kwargs) -> list[float]:
        return [1.0, 0.0]

    async def aembed_text(self, text: str, **kwargs) -> list[float]:
        return [1.0, 0.0]


def schema_of(request: dict) -> str:
    return request["response_format"]["json_schema"]["name"]


def scripted(replies: dict) -> FakeOpenAI:
    return FakeOpenAI(lambda request: json.dumps(replies[schema_of(request)]))


def row() -> dict:
    return ragas_row(cases()["typical_case"], mock_trace("typical_case"))


def build(fake: FakeOpenAI, embeddings=FakeEmbeddings):
    client = JudgeClient(fake, "gpt-4.1-mini", 0, 4096)
    return client, frameworks.ragas_scorer(client, embeddings)


def verdict(statement: str, value: int) -> dict:
    return {"statement": statement, "reason": "r", "verdict": value}


class RagasScorerTest(unittest.TestCase):
    def test_faithfulness_is_the_share_of_supported_statements(self) -> None:
        _, score = build(
            scripted(
                {
                    "StatementGeneratorOutput": {"statements": ["a", "b"]},
                    "NLIStatementOutput": {"statements": [verdict("a", 1), verdict("b", 0)]},
                }
            )
        )
        self.assertEqual(score("faithfulness", row()), 0.5)

    def test_answer_relevancy_uses_the_injected_embeddings(self) -> None:
        for noncommittal, expected in ((0, 1.0), (1, 0.0)):
            with self.subTest(noncommittal=noncommittal):
                _, score = build(
                    scripted({"AnswerRelevanceOutput": {"question": "q", "noncommittal": noncommittal}})
                )
                self.assertAlmostEqual(score("answer_relevancy", row()), expected)

    def test_context_precision_with_every_context_useful_is_one(self) -> None:
        _, score = build(scripted({"ContextPrecisionOutput": {"reason": "r", "verdict": 1}}))
        self.assertAlmostEqual(score("context_precision", row()), 1.0)

    def test_context_recall_is_the_share_of_attributed_statements(self) -> None:
        classifications = [
            {"statement": "a", "reason": "r", "attributed": 1},
            {"statement": "b", "reason": "r", "attributed": 0},
        ]
        _, score = build(scripted({"ContextRecallOutput": {"classifications": classifications}}))
        self.assertEqual(score("context_recall", row()), 0.5)

    def test_every_ragas_request_goes_to_the_shared_client(self) -> None:
        fake = scripted(
            {
                "StatementGeneratorOutput": {"statements": ["a"]},
                "NLIStatementOutput": {"statements": [verdict("a", 1)]},
            }
        )
        client, score = build(fake)
        score("faithfulness", row())
        self.assertTrue(fake.requests)
        for request in fake.requests:
            self.assertEqual(request["model"], "gpt-4.1-mini")
            self.assertEqual(request["temperature"], 0)
            self.assertEqual(request["response_format"]["type"], "json_schema")
        self.assertEqual(client.usage()["ragas"]["calls"], len(fake.requests))

    def test_a_reply_that_breaks_the_schema_raises_and_the_scorer_still_works(self) -> None:
        good = {
            "StatementGeneratorOutput": {"statements": ["a"]},
            "NLIStatementOutput": {"statements": [verdict("a", 1)]},
        }
        broken = [True]

        def reply(request: dict) -> str:
            return "{" if broken[0] else json.dumps(good[schema_of(request)])

        _, score = build(FakeOpenAI(reply))
        with self.assertRaises(ValidationError):
            score("faithfulness", row())
        broken[0] = False
        self.assertEqual(score("faithfulness", row()), 1.0)

    def test_embeddings_that_cannot_load_fail_only_answer_relevancy(self) -> None:
        def unavailable():
            raise OSError("model not found")

        _, score = build(
            scripted(
                {
                    "AnswerRelevanceOutput": {"question": "q", "noncommittal": 0},
                    "StatementGeneratorOutput": {"statements": ["a"]},
                    "NLIStatementOutput": {"statements": [verdict("a", 1)]},
                }
            ),
            unavailable,
        )
        with self.assertRaises(OSError):
            score("answer_relevancy", row())
        self.assertEqual(score("faithfulness", row()), 1.0)

    def test_importing_the_module_turns_ragas_telemetry_off(self) -> None:
        env = {k: v for k, v in os.environ.items() if k != "RAGAS_DO_NOT_TRACK"}
        code = "import eval.metrics.frameworks; from ragas._analytics import do_not_track; print(do_not_track())"
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True
        )
        self.assertEqual(out.stdout.strip().splitlines()[-1], "True")


if __name__ == "__main__":
    unittest.main()
