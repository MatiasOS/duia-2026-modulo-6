"""The rule reader with admin vocabularies that hold regex metacharacters."""
import unittest
from unittest import mock

from src.agent import rules, understanding


class VocabularyWordsTest(unittest.TestCase):
    def test_a_color_word_with_an_unclosed_parenthesis_is_read(self):
        with mock.patch.object(rules, "COLOR_WORDS", {"azul (marino": "azul"}):
            self.assertEqual(rules.read("un saco en azul (marino").color, "azul")
            self.assertIsNone(rules.read("hola").color)

    def test_a_color_word_ending_in_a_parenthesis_is_read_as_a_whole_word(self):
        with mock.patch.object(rules, "COLOR_WORDS", {"azul (marino)": "azul"}):
            self.assertEqual(rules.read("un saco en azul (marino)").color, "azul")
            self.assertEqual(rules.read("un saco en azul (marino), talle 50").color, "azul")

    def test_a_rejected_color_word_with_a_parenthesis_is_excluded(self):
        with mock.patch.object(rules, "COLOR_WORDS", {"azul (marino": "azul"}):
            self.assertEqual(rules.read("que no sea azul (marino").excluded_colors, ["azul"])

    def test_a_dot_in_a_color_word_matches_only_a_dot(self):
        with mock.patch.object(rules, "COLOR_WORDS", {"a.ul": "azul"}):
            self.assertIsNone(rules.read("un saco en abul").color)
            self.assertEqual(rules.read("un saco en a.ul").color, "azul")

    def test_a_month_word_with_a_parenthesis_gives_its_season(self):
        with mock.patch.object(rules, "SEASON_MONTHS", {"ene(ro": "summer"}):
            self.assertEqual(rules.read("una boda en ene(ro").season, "summer")
            self.assertIsNone(rules.read("hola").season)

    def test_an_option_color_word_ending_in_a_parenthesis_is_read_whole(self):
        with mock.patch.object(rules, "COLOR_WORDS", {"azul (marino)": "marino", "azul": "azul"}):
            self.assertEqual(rules.option_color("busco azul (marino)", "jacket", False), "marino")
        with mock.patch.object(rules, "COLOR_WORDS", {"(marino)": "marino"}):
            self.assertEqual(rules.option_color("busco (marino)", "jacket", False), "marino")

    def test_an_event_word_with_parentheses_is_read(self):
        with mock.patch.object(rules, "OTHER_EVENT_WORDS", ("(gala)",)):
            self.assertEqual(rules.read("tengo una (gala) el sabado").event, "other")
            self.assertIsNone(rules.read("hola").event)

    def test_a_shirt_size_word_with_parentheses_is_validated(self):
        with mock.patch.object(rules, "SIZE_WORDS", {"(mediana)": "M"}):
            reading = rules.Reading(sizes={"shirt": "M"})
            self.assertEqual(understanding.validate(reading, "camisa (mediana)").sizes, {"shirt": "M"})
            self.assertEqual(understanding.validate(reading, "camisa").sizes, {})


if __name__ == "__main__":
    unittest.main()
