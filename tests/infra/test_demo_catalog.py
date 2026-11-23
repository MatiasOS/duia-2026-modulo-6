"""The 150-product installation catalog (data/full) is generated valid, varied and with photos."""
import json
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from src.agent import rules
from src.infra.demo_catalog import build
from src.infra.validate import validate


class DemoCatalogTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        cls.out = Path(cls._tmp.name)
        catalog = build(cls.out)
        cls.products = [p for group in catalog.values() for p in group]

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def test_200_valid_products_with_photos_50_of_each_garment(self):
        self.assertEqual(len(self.products), 200)
        self.assertEqual(Counter(p["type"] for p in self.products),
                         {"jacket": 50, "shirt": 50, "trousers": 50, "shoes": 50})
        self.assertEqual(validate(self.out).errors, [])
        self.assertTrue(all(p["image"].startswith("https://images.pexels.com/") for p in self.products))

    def test_variety_of_colors_occasions_and_black_jackets(self):
        jackets = [p for p in self.products if p["type"] == "jacket"]
        self.assertGreaterEqual(len(Counter(p["color_name"] for p in jackets)), 10)
        self.assertGreaterEqual(sum(p["color_name"] == "negro" for p in jackets), 6)
        self.assertTrue(any(p["name"].startswith("Smoking") for p in jackets))
        occasions = Counter(o for p in self.products for o in p["occasions"])
        for occasion in ("night_wedding", "day_wedding", "cocktail", "office"):
            self.assertGreater(occasions[occasion], 5, occasion)

    def test_the_build_is_reproducible(self):
        with tempfile.TemporaryDirectory() as other:
            build(Path(other))
            self.assertEqual((Path(other) / "catalog.json").read_text(encoding="utf-8"),
                             (self.out / "catalog.json").read_text(encoding="utf-8"))

    def test_occasions_are_read_from_the_users_words(self):
        self.assertEqual(rules.occasion_of("casamiento de día en el campo"), "day_wedding")
        self.assertEqual(rules.occasion_of("un cóctel after office"), "cocktail")
        self.assertEqual(rules.occasion_of("entrevista de trabajo"), "office")
        self.assertIsNone(rules.occasion_of("algo"))


if __name__ == "__main__":
    unittest.main()
