"""The data validator that runs before every build."""
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from src.infra.config import ROOT
from src.infra.validate import validate
from tests.infra.broken_data import BROKEN_DATA, break_data
from tests.storage import seed_copy


class ValidateTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name)
        self.restore_seed()

    def restore_seed(self):
        """Copy the four seed files again, so each subTest starts from valid data."""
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

    def test_null_or_non_string_product_texts_are_errors_naming_id_and_field(self):
        """A null, a number, a list or a blank text is not a name, a description or a color name. The mutator runs inside the iteration that defines it, so the late binding ``B023`` warns about cannot happen (hence its ``noqa``)."""
        for field in ("name", "description", "color_name"):
            for value in (None, 42, ["Saco"], "", "   "):
                with self.subTest(field=field, value=value):
                    self.restore_seed()
                    pid = json.loads((self.data / "catalog.json").read_text(encoding="utf-8"))["jackets"][0]["id"]
                    self.edit("catalog.json", lambda c: c["jackets"][0].update({field: value}))  # noqa: B023
                    report = validate(self.data)
                    self.assertFalse(report.ok)
                    self.assertTrue(any(e.startswith(f"{pid}:") and field in e for e in report.errors), report.errors)

    def test_any_required_product_field_null_or_a_list_is_an_error_not_an_exception(self):
        """A required field that is null or a list is reported, not raised. The mutator runs inside the iteration that defines it, so the late binding ``B023`` warns about cannot happen (hence its ``noqa``)."""
        for field in ("id", "type", "name", "color", "color_name", "price", "stock", "season", "description"):
            for value in (None, []):
                with self.subTest(field=field, value=value):
                    self.restore_seed()
                    self.edit("catalog.json", lambda c: c["jackets"][0].update({field: value}))  # noqa: B023
                    report = validate(self.data)
                    self.assertFalse(report.ok)
                    self.assertTrue(any(field in e for e in report.errors), report.errors)

    def test_a_catalog_entry_that_is_not_an_object_is_an_error(self):
        self.edit("catalog.json", lambda c: c["jackets"].append("SAC-0999"))
        report = validate(self.data)
        self.assertFalse(report.ok)
        self.assertTrue(any(e.startswith("catalog.json:") and "jackets" in e for e in report.errors), report.errors)

    def test_a_short_description_is_still_only_a_warning(self):
        self.edit("catalog.json", lambda c: c["jackets"][0].update(description="Saco negro."))
        report = validate(self.data)
        self.assertTrue(report.ok, report.errors)
        self.assertTrue(any("short description" in w for w in report.warnings))

    def test_the_issue_cases_are_errors_and_never_raise(self):
        for case in BROKEN_DATA:
            with self.subTest(case), tempfile.TemporaryDirectory() as tmp:
                data = seed_copy(Path(tmp) / "data")
                break_data(data, case)
                self.assertFalse(validate(data).ok)

    def test_a_file_whose_root_is_not_an_object_is_an_error_naming_it(self):
        for name in ("catalog.json", "guides.json", "popularity.json", "profiles.json"):
            for content in ("[]", "null", "0", '""'):
                with self.subTest(name, content=content):
                    self.restore_seed()
                    (self.data / name).write_text(content, encoding="utf-8")
                    self.assertTrue(any(e.startswith(f"{name}:") for e in validate(self.data).errors))

    def test_a_file_that_cannot_be_read_as_json_is_an_error_naming_it(self):
        """A file saved as Latin-1 by a Windows editor, or a number too long for Python to parse."""
        unreadable = (
            ("guides.json", json.dumps({"guides": [{"id": "GUIA-07", "text": "Saco bordó"}]},
                                       ensure_ascii=False).encode("latin-1")),
            ("profiles.json", ('{"users": [], "purchases": ' + "9" * 5000 + "}").encode("utf-8")),
        )
        for name, content in unreadable:
            with self.subTest(name):
                self.restore_seed()
                (self.data / name).write_bytes(content)
                self.assertTrue(any(e.startswith(f"{name}:") for e in validate(self.data).errors))

    def test_guides_json_without_a_non_empty_guide_list_is_an_error(self):
        for content in ({"guides": []}, {"items": []}, {"guides": {}}):
            with self.subTest(content):
                (self.data / "guides.json").write_text(json.dumps(content), encoding="utf-8")
                self.assertTrue(any(e.startswith("guides.json:") for e in validate(self.data).errors))

    def test_a_null_or_non_string_guide_text_or_entry_is_an_error(self):
        """A guide text that is not a string, or an entry that is not an object, is an error. The mutator runs inside the iteration that defines it, so the late binding ``B023`` warns about cannot happen (hence its ``noqa``)."""
        for value in (None, 7, ["x"]):
            with self.subTest(value=value):
                self.restore_seed()
                self.edit("guides.json", lambda g: g["guides"][0].update(text=value))  # noqa: B023
                self.assertTrue(any(e.startswith("GUIA-07:") and "text" in e for e in validate(self.data).errors))
        self.restore_seed()
        self.edit("guides.json", lambda g: g["guides"].append("GUIA-20"))
        self.assertTrue(any(e.startswith("guides.json:") for e in validate(self.data).errors))

    def test_a_malformed_profile_is_an_error_not_an_exception(self):
        cases = (
            ("price_range", lambda p: p["users"][0].update(price_range=[100000])),
            ("price_range", lambda p: p["users"][0].update(price_range=[1, "2"])),
            ("price_range", lambda p: p["users"][0].update(price_range="100-200")),
            ("price_range", lambda p: p["users"][0].update(price_range=[300000, 100000])),
            ("users", lambda p: p.update(users={})),
            ("user 1", lambda p: p.update(users=["U-1"])),
            ("colors", lambda p: p["users"][0].update(colors=5)),
            ("colors", lambda p: p["users"][0].update(colors=[["azul"]])),
        )
        for fragment, change in cases:
            with self.subTest(fragment, change=change):
                self.restore_seed()
                self.edit("profiles.json", change)
                report = validate(self.data)
                self.assertFalse(report.ok)
                self.assertTrue(any(fragment in e for e in report.errors), report.errors)

    def test_a_profile_without_a_field_the_assistant_reads_is_an_error(self):
        """The assistant keys profiles by id; ranking reads price_range and colors; the chat page shows purchases."""
        cases = (
            ("users", lambda p: p.pop("users")),
            ("user 1", lambda p: p["users"][0].pop("id")),
            ("user 1", lambda p: p["users"][0].update(id=["U-2041"])),
            ("user 1", lambda p: p["users"][0].update(id="  ")),
            ("price_range", lambda p: p["users"][0].pop("price_range")),
            ("price_range", lambda p: p["users"][0].update(price_range=None)),
            ("colors", lambda p: p["users"][0].pop("colors")),
            ("colors", lambda p: p["users"][0].update(colors=None)),
            ("purchases", lambda p: p["users"][0].pop("purchases")),
            ("purchases", lambda p: p["users"][0].update(purchases="14")),
            ("purchases", lambda p: p["users"][0].update(purchases=-1)),
        )
        for fragment, change in cases:
            with self.subTest(fragment, change=change):
                self.restore_seed()
                self.edit("profiles.json", change)
                report = validate(self.data)
                self.assertFalse(report.ok)
                self.assertTrue(any(fragment in e for e in report.errors), report.errors)

    def test_popularity_needs_units_sold_as_whole_units_per_product(self):
        """Ranking divides by the largest units_sold, so every value is a count."""
        cases = (
            lambda p: p.update(units_sold=5),
            lambda p: p.update(units_sold=["SAC-0417"]),
            lambda p: p.pop("units_sold"),
            lambda p: p["units_sold"].update({"SAC-0417": "3"}),
            lambda p: p["units_sold"].update({"SAC-0417": None}),
            lambda p: p["units_sold"].update({"SAC-0417": True}),
            lambda p: p["units_sold"].update({"SAC-0417": -1}),
        )
        for change in cases:
            with self.subTest(change=change):
                self.restore_seed()
                self.edit("popularity.json", change)
                self.assertTrue(any(e.startswith("popularity.json:") for e in validate(self.data).errors))

    def test_the_full_catalog_is_valid(self):
        self.assertEqual(validate(ROOT / "data" / "full").errors, [])


if __name__ == "__main__":
    unittest.main()
