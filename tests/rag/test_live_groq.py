"""Live check against Groq: opt-in, because it spends free-plan tokens and needs a key.

    RUN_LIVE_LLM_TESTS=1 python3 -m unittest tests.rag.test_live_groq

It is skipped otherwise, so ``python3 -m unittest discover -s tests -t .`` never
calls the network. The key comes from ``.env`` or the environment (``GROQ_API_KEY``).
"""
import os
import unittest

from eval.contract import Context
from src.rag.config import read_api_key
from src.rag.generator import Generator

GUIDE = Context(
    id="GUIA-07",
    kind="guide",
    text="Casamiento de noche: saco oscuro con camisa clara; corbata opcional en verano; evitar blanco total como invitado.",
    score=0.7,
)


@unittest.skipUnless(os.environ.get("RUN_LIVE_LLM_TESTS") == "1", "set RUN_LIVE_LLM_TESTS=1 to call Groq")
@unittest.skipUnless(read_api_key(), "GROQ_API_KEY is not set")
class LiveGroqTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """Build the generator and check its model.

        The check fails with the available models if the configured one is gone.
        """
        cls.generator = Generator()
        cls.generator.check()

    def test_the_answer_is_grounded_and_cites_the_guide(self):
        answer = self.generator.answer_with_context("¿Qué me pongo para un casamiento de noche en verano?", [GUIDE])
        self.assertTrue(answer.text)
        self.assertEqual(answer.citations, ["GUIA-07"])
        self.assertGreater(answer.usage["output_tokens"], 0)

    def test_two_runs_at_temperature_zero_cite_the_same_sources(self):
        """Two runs at temperature 0 cite the same sources.

        The wording is NOT guaranteed to repeat, even at temperature 0 (observed on Groq: same
        prompt, two different texts). What must hold is what the answer rests on.
        """
        question = "¿Qué me pongo para un casamiento de noche en verano?"
        first = self.generator.answer_with_context(question, [GUIDE])
        second = self.generator.answer_with_context(question, [GUIDE])
        self.assertEqual(first.citations, second.citations)
        self.assertEqual(first.citations, ["GUIA-07"])


if __name__ == "__main__":
    unittest.main()
