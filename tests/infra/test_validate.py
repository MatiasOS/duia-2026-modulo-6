"""The data validator that runs before every build."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src.infra.config import ROOT
from src.infra.validate import validate


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        for name in ("catalog.json", "guides.json", "popularity.json", "profiles.json"):
            shutil.copy(ROOT / "data" / name, self.data / name)

    def tearDown(self):
        self._tmp.cleanup()

    def edit(self, name, change):
        path = self.data / name
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def test_the_seed_is_valid(self):
        report = validate(self.data)
        self.assertEqual(report.errors, [])

    def test_a_new_valid_product_and_guide_pass(self):
        self.edit("catalog.json", lambda c: c["jackets"].append({
            "id": "SAC-0999", "type": "jacket", "name": "Saco lino negro", "color": "#111111", "color_name": "negro",
            "price": 199000, "stock": {"50": 2}, "occasions": ["night_wedding"], "season": "summer",
            "description": "Saco de lino negro, liviano y formal, para casamiento de noche en verano.",
        }))
        self.edit("guides.json", lambda g: g["guides"].append({"id": "GUIA-20", "text": "Gala: smoking negro."}))
        self.assertTrue(validate(self.data).ok)

    def test_typical_mistakes_are_errors(self):
        """Typical mistakes are errors.

        The catalog gets a price as a string with separators, a negative stock, a season in Spanish
        instead of the vocabulary and a repeated id; the guides get a malformed id and an empty text.
        """
        def broken(catalog):
            jacket = catalog["jackets"][0]
            jacket["price"] = "219.900"
            jacket["stock"] = {"50": -1}
            jacket["season"] = "verano"
            catalog["jackets"].append(dict(catalog["jackets"][1]))

        self.edit("catalog.json", broken)
        self.edit("guides.json", lambda g: g["guides"].append({"id": "G-1", "text": ""}))
        errors = " | ".join(validate(self.data).errors)
        for fragment in ("price must be", "must be an integer >= 0", "season 'verano'", "repeated id",
                         "guide id must look like", "empty text"):
            self.assertIn(fragment, errors)

    def test_invalid_json_is_reported_with_its_line(self):
        (self.data / "guides.json").write_text('{"guides": [\n{"id": "GUIA-01",}\n]}', encoding="utf-8")
        self.assertTrue(any("invalid JSON at line" in e for e in validate(self.data).errors))


if __name__ == "__main__":
    unittest.main()
