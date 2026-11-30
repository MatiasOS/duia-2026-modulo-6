"""Tests of src/rag/config.py. The repository's .env is never read: it would make them depend on a machine."""
import os
import unittest
from unittest import mock

from src.rag import config


def clean_environment():
    """No GROQ_* variables and no .env: only the defaults and what each test sets."""
    stack = mock.patch.dict(os.environ, {}, clear=True)
    return stack


class LLMSettingsTest(unittest.TestCase):
    def setUp(self):
        for patcher in (clean_environment(), mock.patch.object(config, "load_env_file")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_defaults_are_the_decided_agent_model(self):
        settings = config.load_llm_settings()
        self.assertEqual(settings.model, "qwen/qwen3.8-27b")
        self.assertEqual(settings.temperature, 0.0)
        self.assertEqual(settings.max_tokens, 1024)

    def test_the_model_is_configurable_without_touching_the_code(self):
        os.environ["GROQ_MODEL"] = "openai/gpt-oss-120b"
        self.assertEqual(config.load_llm_settings().model, "openai/gpt-oss-120b")

    def test_temperature_and_max_tokens_are_configurable(self):
        os.environ.update({"GROQ_TEMPERATURE": "0.2", "GROQ_MAX_TOKENS": "256"})
        settings = config.load_llm_settings()
        self.assertEqual((settings.temperature, settings.max_tokens), (0.2, 256))

    def test_empty_variables_fall_back_to_the_defaults(self):
        os.environ.update({"GROQ_MODEL": "", "GROQ_TEMPERATURE": " ", "GROQ_MAX_TOKENS": "", "GROQ_TIMEOUT": " "})
        self.assertEqual(config.load_llm_settings(), config.LLMSettings("qwen/qwen3.8-27b", 0.0, 1024))

    def test_an_invalid_number_names_the_variable(self):
        os.environ["GROQ_TEMPERATURE"] = "warm"
        with self.assertRaisesRegex(ValueError, "GROQ_TEMPERATURE"):
            config.load_llm_settings()

    def test_the_timeout_defaults_to_30_seconds_and_is_configurable(self):
        self.assertEqual(config.load_llm_settings().timeout, 30.0)
        os.environ["GROQ_TIMEOUT"] = "12.5"
        self.assertEqual(config.load_llm_settings().timeout, 12.5)

    def test_an_invalid_timeout_names_the_variable(self):
        """Zero, negative and non-finite values are refused too: ``inf`` would be no limit at all."""
        for raw in ("slow", "2,5", "0", "-1", "inf", "nan"):
            with self.subTest(raw=raw):
                os.environ["GROQ_TIMEOUT"] = raw
                with self.assertRaisesRegex(ValueError, "GROQ_TIMEOUT"):
                    config.load_llm_settings()

    def test_the_api_key_is_none_when_it_is_not_set(self):
        self.assertIsNone(config.read_api_key())
        os.environ["GROQ_API_KEY"] = ""
        self.assertIsNone(config.read_api_key())

    def test_the_api_key_is_read_from_the_environment(self):
        os.environ["GROQ_API_KEY"] = "test-key"
        self.assertEqual(config.read_api_key(), "test-key")


if __name__ == "__main__":
    unittest.main()
