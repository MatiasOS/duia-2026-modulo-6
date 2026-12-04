"""Tests of src/infra/representations.py: the texts a source is found by."""
import unittest

from src.infra import seed_data
from src.infra.config import ROOT
from src.infra.representations import GARMENT_NAME, OCCASION_NAMES, SEASON_NAMES, occasion_line, sheet_texts
from src.infra.validate import ID_PREFIX, OCCASIONS


class VocabularyTest(unittest.TestCase):
    def test_every_value_the_validator_accepts_has_a_name(self):
        self.assertEqual(set(OCCASION_NAMES), set(OCCASIONS))
        self.assertEqual(set(GARMENT_NAME), set(ID_PREFIX))
        for data_dir in (ROOT / "data", ROOT / "data" / "full"):
            for product in seed_data.load_products(data_dir):
                self.assertIn(product["season"], SEASON_NAMES)


class SheetTextsTest(unittest.TestCase):
    product = {"type": "shoes", "color_name": "negro", "season": "all", "occasions": ["night_wedding", "office"],
               "description": "Zapatos Oxford negros."}

    def test_a_line_names_the_garment_the_color_the_occasion_and_the_season(self):
        self.assertEqual(occasion_line(self.product, "night_wedding"),
                         "Zapatos negro para casamiento de noche, verano e invierno")

    def test_the_description_comes_first_then_a_line_per_occasion(self):
        texts = sheet_texts(self.product)
        self.assertEqual(texts[0], "Zapatos Oxford negros.")
        self.assertEqual(len(texts), 3)

    def test_a_product_without_occasions_has_only_its_description(self):
        self.assertEqual(sheet_texts({**self.product, "occasions": []}), ["Zapatos Oxford negros."])


if __name__ == "__main__":
    unittest.main()
