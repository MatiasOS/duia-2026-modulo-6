"""Tests of src/rag/generator.py with a fake LLM: no network, no key."""
import unittest
from dataclasses import replace
from types import SimpleNamespace
from unittest import mock

import groq
import httpx

from eval.contract import Context
from src.rag import generator
from src.rag.config import LLMSettings
from src.rag.generator import (
    EmptyAnswerError,
    Generator,
    LLMConfigurationError,
    build_llm,
    check_model_available,
    extract_citations,
    invoke_with_retries,
    retry_after,
    unsupported_claims,
)
from src.rag.prompt import NO_EVIDENCE_REPLY, PROMPT_VERSION, describe_product
from tests.groq_fakes import GroqRejectsKey, GroqUnreachable

SETTINGS = LLMSettings(model="fake/model", temperature=0.0, max_tokens=256)
GUIDE = Context(id="GUIA-07", kind="guide", text="Casamiento de noche: saco oscuro con camisa clara.", score=0.7)
SHEET = Context(id="SAC-0417", kind="sheet", text="Saco de lino azul noche.", score=0.8)
FACT = describe_product("SAC-0388", "Saco tropical azul marino", 50, 3, 198500)
"""A line of verified data, as the agent hands it to the generator."""


class FakeLLM:
    """Answers with scripted responses or raises scripted errors, and records the messages."""

    def __init__(self, *script):
        self.script = list(script)
        self.calls = []

    def invoke(self, messages):
        self.calls.append(messages)
        step = self.script.pop(0)
        if isinstance(step, Exception):
            raise step
        return step


def response(text, input_tokens=120, output_tokens=40):
    return SimpleNamespace(content=text, usage_metadata={"input_tokens": input_tokens, "output_tokens": output_tokens})


class RateLimitError(Exception):
    """Named like the Groq SDK exception: that is what the retry looks at."""

    status_code = 429


def limit(wait):
    """A 429 worded as Groq words a daily-limit rejection, asking to wait ``wait`` (a Go duration)."""
    return RateLimitError("Rate limit reached for model `qwen/qwen3.8-27b` on tokens per day (TPD): Limit 200000, "
                          f"Used 199412, Requested 1104. Please try again in {wait}. Need more tokens?")


class CitationsTest(unittest.TestCase):
    def test_only_retrieved_ids_are_cited_in_order_without_repeats(self):
        text = "Usá el saco (SAC-0417) según la guía (GUIA-07); ver GUIA-07 y también GUIA-99 o SAC-0000."
        self.assertEqual(extract_citations(text, [GUIDE, SHEET]), ["SAC-0417", "GUIA-07"])

    def test_an_answer_without_ids_cites_nothing(self):
        self.assertEqual(extract_citations("Te recomiendo un saco oscuro.", [GUIDE]), [])


class UnsupportedClaimsTest(unittest.TestCase):
    """The amounts and ids an answer states that nothing verified backs."""

    def test_an_amount_or_id_nothing_verified_backs_is_flagged_once_in_order(self):
        text = "Hoy está en oferta a $99.000 y quedan 25 unidades; también podés llevar el SAC-9999 (SAC-9999)."
        self.assertEqual(unsupported_claims(text, [FACT], [GUIDE, SHEET], [280000]), ["$99.000", "SAC-9999"])

    def test_the_verified_price_total_budget_and_retrieved_ids_pass(self):
        text = "El SAC-0388 a $198.500 deja el total en $230.000, dentro de tus $280.000 (GUIA-07, SAC-0417)."
        self.assertEqual(unsupported_claims(text, [FACT], [GUIDE, SHEET], [230000, 280000]), [])

    def test_a_verified_price_passes_however_it_is_written(self):
        for text in ("Cuesta $198500.", "Cuesta $ 198.500.", "Cuesta $198.500."):
            with self.subTest(text=text):
                self.assertEqual(unsupported_claims(text, [FACT], [GUIDE]), [])

    def test_a_product_named_in_the_facts_passes_without_being_retrieved(self):
        self.assertEqual(unsupported_claims("El SAC-0388 combina (GUIA-07).", [FACT], [GUIDE]), [])


class AnswerTest(unittest.TestCase):
    def generator(self, *script, **options):
        self.llm = FakeLLM(*script)
        return Generator(llm=self.llm, settings=SETTINGS, sleep=lambda seconds: self.sleeps.append(seconds), **options)

    def setUp(self):
        self.sleeps = []

    def test_the_answer_carries_text_citations_model_and_usage(self):
        answer = self.generator(response("Saco oscuro con camisa clara (GUIA-07).")).answer_with_context(
            "¿Qué me pongo?", [GUIDE, SHEET]
        )
        self.assertEqual(answer.text, "Saco oscuro con camisa clara (GUIA-07).")
        self.assertEqual(answer.citations, ["GUIA-07"])
        self.assertEqual(answer.usage, {"input_tokens": 120, "output_tokens": 40, "retries": 0})
        self.assertEqual(answer.meta(), {"model": "fake/model", "temperature": 0.0, "prompt_version": PROMPT_VERSION})

    def test_the_prompt_sent_holds_the_sources_the_facts_and_the_question(self):
        self.generator(response("ok")).answer_with_context(
            "¿Qué me pongo?", [GUIDE], facts=["SAC-0417, size 50: 3 units in stock"]
        )
        (messages,) = self.llm.calls
        self.assertIn("[GUIA-07]", messages[0][1])
        self.assertIn("SAC-0417, size 50: 3 units in stock", messages[0][1])
        self.assertEqual(messages[1], ("human", "¿Qué me pongo?"))

    def test_without_sources_the_model_is_not_called(self):
        generator_ = self.generator()
        answer = generator_.answer_with_context("¿Qué me pongo para un evento raro?", [])
        self.assertEqual(self.llm.calls, [])
        self.assertEqual(answer.text, NO_EVIDENCE_REPLY)
        self.assertEqual(answer.citations, [])
        self.assertEqual(answer.usage, {"input_tokens": 0, "output_tokens": 0, "retries": 0})

    def test_a_rate_limit_is_retried_after_waiting_longer_each_time(self):
        script = [RateLimitError("429")] * 3 + [response("ok (GUIA-07)")]
        answer = self.generator(*script, wait_seconds=5.0).answer_with_context("q", [GUIDE])
        self.assertEqual(self.sleeps, [5.0, 10.0, 15.0])
        self.assertEqual(answer.usage["retries"], 3)
        self.assertEqual(len(self.llm.calls), 4)

    def test_the_rate_limit_is_raised_when_the_retries_run_out(self):
        generator_ = self.generator(*[limit("1s")] * 3, retries=2)
        with self.assertRaises(RateLimitError):
            generator_.answer_with_context("q", [GUIDE])
        self.assertEqual(len(self.llm.calls), 3)
        self.assertEqual(self.sleeps, [1.5, 1.5])

    def test_any_other_error_is_raised_at_once(self):
        generator_ = self.generator(ValueError("bad request"))
        with self.assertRaises(ValueError):
            generator_.answer_with_context("q", [GUIDE])
        self.assertEqual(self.sleeps, [])

    def test_an_empty_answer_names_the_cap_to_raise(self):
        generator_ = self.generator(response("  "))
        with self.assertRaisesRegex(EmptyAnswerError, "GROQ_MAX_TOKENS"):
            generator_.answer_with_context("q", [GUIDE])

    def test_reasoning_is_removed_and_the_answer_after_it_kept(self):
        answer = self.generator(response("<think>Maybe SAC-0417 fits.</think>\nSaco oscuro (GUIA-07).")).answer_with_context(
            "q", [GUIDE, SHEET])
        self.assertEqual(answer.text, "Saco oscuro (GUIA-07).")
        self.assertEqual(answer.citations, ["GUIA-07"])

    def test_an_answer_that_is_only_reasoning_names_the_cap_to_raise(self):
        for text in ("<think>The customer wants a jacket for a night wedding. I should mention the guide and",
                     "<think>All reasoning, no answer.</think>"):
            with self.subTest(text=text):
                with self.assertRaisesRegex(EmptyAnswerError, "GROQ_MAX_TOKENS"):
                    self.generator(response(text)).answer_with_context("q", [GUIDE])

    def test_usage_is_zero_when_the_model_reports_none(self):
        answer = self.generator(SimpleNamespace(content="ok", usage_metadata=None)).answer_with_context("q", [GUIDE])
        self.assertEqual((answer.usage["input_tokens"], answer.usage["output_tokens"]), (0, 0))


class RetryAfterTest(unittest.TestCase):
    """The wait a 429 asks for, read from Groq's header or its message, plus a 0.5 s margin."""

    def test_the_wait_is_read_from_hours_minutes_seconds_and_milliseconds(self):
        for wait, seconds in (("850ms", 1.35), ("1.55s", 2.05), ("45s", 45.5), ("7m12s", 432.5),
                              ("13m25.152s", 805.652), ("1h2m3.5s", 3724.0)):
            with self.subTest(wait):
                self.assertAlmostEqual(retry_after(limit(wait), 20.0), seconds)

    def test_the_retry_after_header_of_groqs_error_wins_over_the_text(self):
        request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
        error = groq.RateLimitError(str(limit("13m25.152s")), body=None,
                                    response=httpx.Response(429, headers={"retry-after": "806"}, request=request))
        self.assertEqual(retry_after(error, 20.0), 806.5)

    def test_without_a_wait_the_default_is_used(self):
        self.assertEqual(retry_after(RateLimitError("429"), 20.0), 20.0)


class RetryBudgetTest(unittest.TestCase):
    """A call sleeps at most 30 s on 429s in total; a wait past that raises at once, without sleeping."""

    def setUp(self):
        self.sleeps = []

    def run_call(self, llm):
        return invoke_with_retries(lambda: llm.invoke([]), sleep=self.sleeps.append)

    def test_a_wait_longer_than_the_budget_raises_at_once_without_sleeping(self):
        llm = FakeLLM(limit("13m25.152s"), response("ok"))
        with self.assertRaises(RateLimitError):
            self.run_call(llm)
        self.assertEqual((self.sleeps, len(llm.calls)), ([], 1))

    def test_a_short_wait_is_slept_and_the_call_retried(self):
        llm = FakeLLM(limit("17.2s"), response("ok"))
        _, retries = self.run_call(llm)
        self.assertEqual(retries, 1)
        self.assertEqual(len(self.sleeps), 1)
        self.assertAlmostEqual(self.sleeps[0], 17.7)

    def test_the_budget_counts_every_sleep_of_the_call(self):
        llm = FakeLLM(RateLimitError("429"), limit("9.5s"), limit("1s"), response("ok"))
        with self.assertRaises(RateLimitError):
            self.run_call(llm)
        self.assertEqual((self.sleeps, len(llm.calls)), ([20.0, 10.0], 3))

    def test_rate_limits_without_a_wait_sleep_at_most_the_budget(self):
        llm = FakeLLM(*[RateLimitError("429")] * 4)
        with self.assertRaises(RateLimitError):
            self.run_call(llm)
        self.assertEqual(self.sleeps, [20.0])


class ModelCheckTest(unittest.TestCase):
    @staticmethod
    def client(*model_ids):
        return SimpleNamespace(models=SimpleNamespace(list=lambda: SimpleNamespace(data=[SimpleNamespace(id=i) for i in model_ids])))

    def test_an_available_model_passes(self):
        check_model_available(self.client("a/one", "qwen/qwen3.8-27b"), "qwen/qwen3.8-27b")

    def test_a_missing_model_fails_with_the_available_ones_and_no_fallback(self):
        with self.assertRaises(LLMConfigurationError) as caught:
            check_model_available(self.client("b/two", "a/one"), "qwen/qwen3.8-27b")
        message = str(caught.exception)
        self.assertIn("qwen/qwen3.8-27b", message)
        self.assertIn("['a/one', 'b/two']", message)

    def test_groq_unreachable_or_rejecting_the_key_is_a_configuration_error_naming_the_cause(self):
        for fake, cause in ((GroqUnreachable, "APIConnectionError"), (GroqRejectsKey, "AuthenticationError")):
            with self.subTest(cause):
                with self.assertRaises(LLMConfigurationError) as caught:
                    check_model_available(fake(), "qwen/qwen3.8-27b")
                self.assertIn(cause, str(caught.exception))

    def test_an_error_that_is_not_groqs_is_not_relabelled(self):
        client = SimpleNamespace(models=SimpleNamespace(list=mock.Mock(side_effect=RuntimeError("bug"))))
        with self.assertRaises(RuntimeError):
            check_model_available(client, "qwen/qwen3.8-27b")

    def test_building_the_model_without_a_key_explains_where_to_put_it(self):
        with mock.patch.object(generator, "read_api_key", return_value=None):
            with self.assertRaisesRegex(LLMConfigurationError, "GROQ_API_KEY"):
                build_llm(SETTINGS)

    def test_check_builds_the_model_so_startup_fails_early(self):
        with mock.patch.object(generator, "read_api_key", return_value=None):
            with self.assertRaises(LLMConfigurationError):
                Generator(settings=SETTINGS).check()

    def test_an_injected_model_is_never_rebuilt(self):
        """An injected model is never rebuilt.

        ``check()`` does not raise: there is nothing to build.
        """
        llm = FakeLLM()
        Generator(llm=llm, settings=SETTINGS).check()
        self.assertEqual(llm.calls, [])


class TimeoutTest(unittest.TestCase):
    """The chat model ``build_llm`` returns gives up after ``settings.timeout`` seconds.

    ``llm.client._client`` is the Groq SDK client that ``ChatGroq`` sends every request
    through: its ``timeout`` is what the HTTP calls wait at most. ``None`` there means
    no limit, which is how a hung call froze the API.
    """

    def build(self, settings):
        """build_llm with a key and a passing model check; returns the chat model and the model-check client."""
        with mock.patch.object(generator, "read_api_key", return_value="test-key"), \
                mock.patch.object(generator, "check_model_available") as check:
            llm = build_llm(settings)
        return llm, check.call_args.args[0]

    def test_the_chat_model_waits_at_most_the_configured_timeout(self):
        llm, _ = self.build(replace(SETTINGS, timeout=12.5))
        self.assertEqual(llm.client._client.timeout, 12.5)

    def test_the_model_check_still_gives_up_connecting_within_5_seconds(self):
        """The startup check keeps the SDK's short connect limit.

        It runs under the assistant's lock on every reload, and the SDK retries it twice:
        with a 30 s connect limit an unreachable Groq would hold every conversation for
        about 90 s instead of about 16 s.
        """
        _, model_check = self.build(replace(SETTINGS, timeout=30.0))
        self.assertLessEqual(httpx.Timeout(model_check.timeout).connect, 5.0)

    def test_the_default_settings_never_wait_without_limit(self):
        llm, _ = self.build(SETTINGS)
        self.assertEqual(llm.client._client.timeout, 30.0)


if __name__ == "__main__":
    unittest.main()
