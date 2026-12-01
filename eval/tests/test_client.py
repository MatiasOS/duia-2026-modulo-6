"""The judge client: what it sends to the provider and how it meters the tokens per backend."""
import unittest

from pydantic import BaseModel

from eval.judge.client import JudgeClient
from eval.tests.doubles import FakeOpenAI


def client_on(model: str = "gpt-4.1-mini") -> tuple[JudgeClient, FakeOpenAI]:
    fake = FakeOpenAI(lambda request: "{}")
    return JudgeClient(fake, model, 0, 4096), fake


class JudgeClientTest(unittest.TestCase):
    def test_every_call_sends_the_configured_model_and_temperature(self):
        client, fake = client_on()
        self.assertEqual(client.complete("hi", "custom"), "{}")
        request = fake.requests[0]
        self.assertEqual(request["model"], "gpt-4.1-mini")
        self.assertEqual(request["temperature"], 0)
        self.assertEqual(request["messages"], [{"role": "user", "content": "hi"}])
        self.assertNotIn("response_format", request)

    def test_without_a_cap_no_token_limit_is_sent(self):
        fake = FakeOpenAI(lambda request: "{}", models=("gpt-6-luna",))
        JudgeClient(fake, "gpt-6-luna", 0, None).complete("hi", "custom")
        self.assertNotIn("max_tokens", fake.requests[0])
        self.assertNotIn("max_completion_tokens", fake.requests[0])

    def test_a_reasoning_effort_is_sent_only_when_set(self):
        fake = FakeOpenAI(lambda request: "{}", models=("gpt-6-luna",))
        JudgeClient(fake, "gpt-6-luna", 0, None, "none").complete("hi", "custom")
        self.assertEqual(fake.requests[0]["reasoning_effort"], "none")
        client, fake = client_on()
        client.complete("hi", "custom")
        self.assertNotIn("reasoning_effort", fake.requests[0])

    def test_gpt_6_luna_has_a_price(self):
        fake = FakeOpenAI(lambda request: "{}", models=("gpt-6-luna",))
        client = JudgeClient(fake, "gpt-6-luna", 0)
        client.complete("hi", "custom")
        self.assertAlmostEqual(client.usage()["custom"]["cost_usd"], 10 * 0.10 / 1e6 + 5 * 0.50 / 1e6)

    def test_a_configured_cap_is_sent_as_max_tokens(self):
        client, fake = client_on()
        client.complete("hi", "custom")
        self.assertEqual(fake.requests[0]["max_tokens"], 4096)

    def test_a_schema_asks_for_that_json_schema(self):
        class Verdict(BaseModel):
            verdict: int

        client, fake = client_on()
        client.complete("hi", "ragas", Verdict)
        self.assertEqual(
            fake.requests[0]["response_format"],
            {"type": "json_schema", "json_schema": {"name": "Verdict", "schema": Verdict.model_json_schema()}},
        )

    def test_usage_is_counted_per_backend(self):
        client, _ = client_on()
        custom = client.llm("custom")
        custom("a")
        custom("b")
        client.complete("c", "ragas")
        usage = client.usage()
        self.assertEqual(usage["custom"]["calls"], 2)
        self.assertEqual(usage["custom"]["prompt_tokens"], 20)
        self.assertEqual(usage["custom"]["completion_tokens"], 10)
        self.assertAlmostEqual(usage["custom"]["cost_usd"], 20 * 0.40 / 1e6 + 10 * 1.60 / 1e6)
        self.assertEqual(usage["ragas"]["calls"], 1)
        self.assertNotIn("deepeval", usage)

    def test_an_unpriced_model_counts_tokens_and_no_cost(self):
        client, _ = client_on("openai/gpt-oss-20b")
        client.complete("hi", "custom")
        usage = client.usage()["custom"]
        self.assertIsNone(usage["cost_usd"])
        self.assertEqual(usage["prompt_tokens"], 10)


if __name__ == "__main__":
    unittest.main()
