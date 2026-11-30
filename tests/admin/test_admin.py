"""The admin backend: settings with code defaults, and catalog edits that keep data/ valid."""
import base64
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from eval.contract import RequestContext
from src.admin import settings as admin_settings
from src.admin.catalog import SEED_REFUSAL, Catalog, CatalogError, parse_stock
from src.admin.settings import SettingsError, SettingsStore
from src.agent import ranking, replies, rules
from src.infra.config import ROOT
from src.rag import config as rag_config
from src.rag import prompt


class SettingsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.store = SettingsStore(Path(self._tmp.name) / "admin_settings.json")

    def tearDown(self):
        """Reapply the code defaults, so the modules are left as the code wrote them."""
        admin_settings.apply(admin_settings.defaults())
        self._tmp.cleanup()

    def other_temperature(self) -> float:
        """A temperature that differs from the code's default, whatever GROQ_TEMPERATURE is set to."""
        default = admin_settings.defaults()["llm"]["temperature"]
        return 1.1 if default != 1.1 else 1.2

    def test_saving_the_llm_form_keeps_only_the_values_that_differ_from_the_code(self):
        temperature = self.other_temperature()
        self.store.update("llm", {**self.store.effective()["llm"], "temperature": temperature})
        self.assertEqual(self.store.overrides(), {"llm": {"temperature": temperature}})

    def test_saving_the_default_temperature_again_drops_the_override(self):
        self.store.update("llm", {**self.store.effective()["llm"], "temperature": self.other_temperature()})
        default = admin_settings.defaults()["llm"]["temperature"]
        self.store.update("llm", {**self.store.effective()["llm"], "temperature": default})
        self.assertEqual(self.store.overrides(), {"llm": {}})

    def test_a_model_left_at_the_default_follows_a_later_agent_model(self):
        """A fresh interpreter with another AGENT_MODEL (an exported variable beats .env) runs that model."""
        self.store.update("llm", {**self.store.effective()["llm"], "temperature": 0.4})
        env = {k: v for k, v in os.environ.items() if k != "GROQ_API_KEY"}
        env["AGENT_MODEL"] = "model-set-later"
        code = ("from pathlib import Path; from src.admin.settings import SettingsStore; "
                f"print(SettingsStore(Path({str(self.store.path)!r})).effective()['llm']['model'])")
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, check=True)
        self.assertTrue(done.stdout.strip() == "model-set-later", "the saved file pinned the model")

    def test_a_section_saved_untouched_is_kept_empty_and_still_listed(self):
        self.store.update("replies", admin_settings.defaults()["replies"])
        self.assertEqual(self.store.overrides(), {"replies": {}})
        self.assertEqual(self.store.changed_sections(), ["replies"])
        self.assertEqual(admin_settings.altered_sections(self.store.effective()), [])

    def test_a_nested_value_is_stored_whole_when_any_part_differs(self):
        ranking_values = admin_settings.defaults()["ranking"]
        weights = {**ranking_values["weights_new_user"], "context": 0.9}
        self.store.update("ranking", {**ranking_values, "weights_new_user": weights})
        self.assertEqual(self.store.overrides(), {"ranking": {"weights_new_user": weights}})

    def test_the_default_llm_mode_does_not_read_agent_llm(self):
        """The defaults are captured at import, so a fresh interpreter sees the shell's ``AGENT_LLM``."""
        env = {k: v for k, v in os.environ.items() if k != "GROQ_API_KEY"}
        env["AGENT_LLM"] = "off"
        done = subprocess.run(
            [sys.executable, "-c", "from src.admin.settings import defaults; print(defaults()['llm']['mode'])"],
            cwd=ROOT, env=env, capture_output=True, text=True, check=True)
        self.assertEqual(done.stdout.strip(), "auto")

    def test_a_rules_vocabulary_of_the_wrong_shape_is_refused_and_the_file_kept(self):
        self.store.update("llm", {"temperature": 0.4})
        text = self.store.path.read_text(encoding="utf-8")
        for values, key in (
            ({"color_words": ["azul"]}, "rules.color_words"),
            ({"color_words": {"azul": 5}}, "rules.color_words"),
            ({"color_words": {" ": "azul"}}, "rules.color_words"),
            ({"size_words": {"enorme": "XXXL"}}, "rules.size_words"),
            ({"season_months": {"marzo": "autumn"}}, "rules.season_months"),
            ({"other_event_words": "gala"}, "rules.other_event_words"),
            ({"other_event_words": ["gala", 5]}, "rules.other_event_words"),
        ):
            with self.subTest(values=values):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update("rules", values)
                self.assertIn(key, str(caught.exception))
        self.assertEqual(self.store.path.read_text(encoding="utf-8"), text)

    def test_a_size_word_in_lowercase_is_still_accepted(self):
        self.store.update("rules", {"size_words": {"enorme": "xxl"}})
        admin_settings.apply(self.store.effective())
        self.assertEqual(rules.SIZE_WORDS, {"enorme": "XXL"})

    def test_a_color_word_with_an_unclosed_parenthesis_is_saved_and_read(self):
        self.store.update("rules", {"color_words": {"azul (marino": "azul"}})
        admin_settings.apply(self.store.effective())
        self.assertEqual(rules.read("un saco en azul (marino").color, "azul")
        self.assertIsNone(rules.read("hola").color)

    def test_a_change_question_left_out_keeps_the_code_question(self):
        self.store.update("replies", {"change_questions": {"budget": "¿Subís el tope?"}})
        admin_settings.apply(self.store.effective())
        color = admin_settings.defaults()["replies"]["change_questions"]["color"]
        self.assertTrue(replies.ask_change("color", RequestContext(), [], 3).endswith(f"{color} ¿Qué cambio aceptarías?"))
        self.assertIn("¿Subís el tope?", replies.ask_change("budget", RequestContext(), [], 3))

    def test_a_slot_question_left_out_keeps_the_code_question(self):
        self.store.update("replies", {"questions": {"event": "para qué evento es"}})
        admin_settings.apply(self.store.effective())
        garment = admin_settings.defaults()["replies"]["questions"]["garment"]
        self.assertEqual(replies.clarify(["garment"]), f"Para buscarte opciones necesito saber {garment}. ¿Me lo contás?")
        self.assertIn("para qué evento es", replies.clarify(["event"]))

    def test_a_question_that_is_not_text_or_is_blank_is_refused_naming_it(self):
        for values, key in (
            ({"questions": {"budget": 5}}, "replies.questions.budget"),
            ({"questions": {"budget": "  "}}, "replies.questions.budget"),
            ({"change_questions": {"color": None}}, "replies.change_questions.color"),
            ({"questions": ["event"]}, "replies.questions"),
        ):
            with self.subTest(values=values):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update("replies", values)
                self.assertIn(key, str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_a_question_for_a_slot_the_code_does_not_have_is_accepted(self):
        """A file saved before a slot was dropped (#47 drops ``sizes``) still saves; the code's slots keep their questions."""
        effective = self.store.update("replies", {"questions": {"retired_slot": "algo que ya no se pregunta"}})
        self.assertEqual(set(effective["replies"]["questions"]),
                         {*admin_settings.defaults()["replies"]["questions"], "retired_slot"})

    def test_a_number_setting_that_is_not_a_number_is_refused_naming_the_key(self):
        for section, values, key in (
            ("llm", {"temperature": "abc"}, "llm.temperature"),
            ("llm", {"temperature": None}, "llm.temperature"),
            ("llm", {"max_tokens": "many"}, "llm.max_tokens"),
            ("retrieval", {"evidence_threshold": "x"}, "retrieval.evidence_threshold"),
            ("retrieval", {"guides_per_query": None}, "retrieval.guides_per_query"),
            ("ranking", {"weights_new_user": {"context": "x", "profile": 1, "popularity": 1}}, "ranking.weights_new_user"),
            ("ranking", {"weights_new_user": ["context", "profile", "popularity"]}, "ranking.weights_new_user"),
            ("ranking", {"negotiability": ["budget", None]}, "ranking.negotiability"),
            ("recommendations", {"count": "abc"}, "recommendations.count"),
        ):
            with self.subTest(key=key, values=values):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update(section, values)
                self.assertIn(key, str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_a_whole_number_or_a_numeric_text_is_still_accepted(self):
        self.store.update("llm", {"temperature": 1, "max_tokens": "512"})
        self.store.update("retrieval", {"evidence_threshold": 0})
        llm = admin_settings.llm_settings(self.store.effective())
        self.assertEqual((llm.temperature, llm.max_tokens), (1.0, 512))

    def test_an_infinite_nan_or_boolean_number_is_refused_naming_the_key(self):
        for section, values, key in (
            ("llm", {"max_tokens": float("inf")}, "llm.max_tokens"),
            ("recommendations", {"count": float("inf")}, "recommendations.count"),
            ("llm", {"temperature": float("nan")}, "llm.temperature"),
            ("ranking", {"weights_new_user": {"context": float("nan"), "profile": 1, "popularity": 1}}, "ranking.weights_new_user"),
            ("llm", {"max_tokens": True}, "llm.max_tokens"),
        ):
            with self.subTest(key=key, values=values):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update(section, values)
                self.assertIn(key, str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_an_extraction_prompt_with_a_stray_brace_is_refused_with_the_doubled_braces_hint(self):
        for extraction in ("{colors} {context} {last_reply} {", "{colors.name}", "{colors[a]}", "{colors:d}"):
            with self.subTest(extraction=extraction):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update("prompts", {"extraction": extraction})
                self.assertIn("prompts.extraction", str(caught.exception))
                self.assertIn("doubled", str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_a_text_setting_that_is_not_text_is_refused_naming_the_key(self):
        for section, values, key in (
            ("llm", {"model": None}, "llm.model"),
            ("assistant", {"welcome": 5}, "assistant.welcome"),
            ("prompts", {"answer_system": None}, "prompts.answer_system"),
            ("prompts", {"extraction": 5}, "prompts.extraction"),
            ("replies", {"no_evidence": ["{event}"]}, "replies.no_evidence"),
            ("replies", {"wedding_time": None}, "replies.wedding_time"),
        ):
            with self.subTest(key=key):
                with self.assertRaises(SettingsError) as caught:
                    self.store.update(section, values)
                self.assertIn(key, str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_every_setting_set_to_none_is_refused_naming_it(self):
        for section, values in admin_settings.defaults().items():
            for key in values:
                with self.subTest(key=f"{section}.{key}"):
                    with self.assertRaises(SettingsError) as caught:
                        self.store.update(section, {key: None})
                    self.assertIn(f"{section}.{key}", str(caught.exception))
        self.assertEqual(self.store.overrides(), {})

    def test_without_changes_the_code_values_apply(self):
        effective = self.store.effective()
        self.assertEqual(effective["prompts"]["answer_system"], prompt.SYSTEM_PROMPT)
        self.assertEqual(effective["ranking"]["negotiability"], list(ranking.NEGOTIABILITY_DEFAULT))
        self.assertEqual(self.store.changed_sections(), [])

    def test_a_change_is_saved_applied_and_reset(self):
        self.store.update("llm", {"temperature": 0.4})
        self.store.update("replies", {"wedding_time": "¿De día o de noche?"})
        effective = self.store.effective()
        self.assertEqual(effective["llm"]["temperature"], 0.4)
        self.assertEqual(admin_settings.llm_settings(effective).temperature, 0.4)
        admin_settings.apply(effective)
        self.assertEqual(replies.clarify(["event"], wedding_pending=True), "¿De día o de noche?")
        self.assertEqual(sorted(self.store.changed_sections()), ["llm", "replies"])
        admin_settings.apply(self.store.reset("replies"))
        self.assertEqual(replies.clarify(["event"], wedding_pending=True), replies.WEDDING_TIME_QUESTION)
        self.assertEqual(self.store.changed_sections(), ["llm"])

    def test_the_llm_settings_keep_the_timeout_from_the_environment(self):
        """The page edits the model, the temperature and the cap; the timeout still comes from GROQ_TIMEOUT."""
        with mock.patch.dict(os.environ, {"GROQ_TIMEOUT": "12.5"}), mock.patch.object(rag_config, "load_env_file"):
            self.store.update("llm", {"temperature": 0.4})
            settings = admin_settings.llm_settings(self.store.effective())
        self.assertEqual((settings.temperature, settings.timeout), (0.4, 12.5))

    def test_invalid_values_are_refused_and_nothing_is_written(self):
        for section, values in (
            ("llm", {"mode": "maybe"}),
            ("llm", {"temperature": 3}),
            ("retrieval", {"evidence_threshold": 2}),
            ("ranking", {"negotiability": ["budget"]}),
            ("prompts", {"extraction": "use {unknown}"}),
            ("replies", {"no_evidence": "sin marcador"}),
        ):
            with self.subTest(section=section, values=values), self.assertRaises(SettingsError):
                self.store.update(section, values)
        self.assertEqual(self.store.overrides(), {})

    def test_restore_puts_back_the_overrides_that_were_there(self):
        self.store.update("llm", {"temperature": 0.4})
        before, text = self.store.overrides(), self.store.path.read_text(encoding="utf-8")
        self.store.update("llm", {"mode": "off"})
        self.store.restore(before)
        self.assertEqual(self.store.path.read_text(encoding="utf-8"), text)

    def test_restoring_no_overrides_leaves_no_file(self):
        before = self.store.overrides()
        self.store.update("llm", {"mode": "off"})
        self.store.restore(before)
        self.assertFalse(self.store.path.exists())
        self.assertEqual(self.store.changed_sections(), [])

    def test_only_values_that_differ_from_the_code_count_as_altered(self):
        """A section saved untouched is still listed as saved, but it does not alter a run."""
        self.store.update("replies", admin_settings.defaults()["replies"])
        self.store.update("llm", {"temperature": self.other_temperature()})
        self.assertEqual(admin_settings.altered_sections(self.store.effective()), ["llm"])
        self.assertEqual(self.store.changed_sections(), ["llm", "replies"])

    def test_rules_learn_catalog_colors_and_admin_words(self):
        vocabulary = self.store.effective()["rules"]
        vocabulary["color_words"]["bordeaux"] = "bordó"
        rules.configure(vocabulary, catalog_colors=["terracota"])
        self.assertEqual(rules.read("algo en terracota").color, "terracota")
        self.assertEqual(rules.read("un saco bordeaux").color, "bordó")


REAL_WRITE_BYTES = Path.write_bytes


def cut_mid_write(path: Path, data: bytes) -> int:
    """``Path.write_bytes`` as a full disk runs it: half the data lands, then ``OSError``."""
    REAL_WRITE_BYTES(path, data[: len(data) // 2])
    raise OSError(28, "No space left on device")


def write_failures() -> dict:
    """The two ways writing a file in data/ can fail: midway through the data, or while swapping it in."""
    return {"writing": mock.patch.object(Path, "write_bytes", cut_mid_write),
            "swapping": mock.patch("src.admin.catalog.os.replace", side_effect=OSError(28, "No space left on device"))}


UPLOAD_STOPPED_AT = """
import os
import sys
from pathlib import Path
from unittest import mock

from src.admin import catalog

data, storage, stop_at = Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3])
swaps = []
real_replace = os.replace


def replace_or_stop(src, dst):
    if len(swaps) == stop_at:
        os._exit(3)
    swaps.append(dst)
    return real_replace(src, dst)


with mock.patch.object(catalog.os, "replace", replace_or_stop):
    catalog.Catalog(data, storage).save_image("SAC-0388", "image/jpeg", "c2Vjb25k")
"""
"""A process that uploads a jpeg for SAC-0388 and dies (exit 3) before its file swap number ``stop_at``."""


@contextlib.contextmanager
def frozen_clock():
    """Every backup made inside reads the same time, as two saves within one clock tick do."""
    with mock.patch("src.admin.catalog.datetime") as clock:
        clock.now.return_value = datetime(2026, 11, 30, 12, 0, 0)
        yield


class CatalogTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.data = Path(self._tmp.name) / "data"
        shutil.copytree(ROOT / "data", self.data)
        self.storage = Path(self._tmp.name) / "storage"
        self.catalog = Catalog(self.data, self.storage)

    def tearDown(self):
        self._tmp.cleanup()

    def on_the_seed(self):
        """Make this test's copy of data/ the protected seed folder."""
        return mock.patch("src.admin.catalog.SEED_DIR", self.data)

    def test_a_save_that_fails_leaves_the_previous_file_and_no_partial(self):
        before = (self.data / "catalog.json").read_bytes()
        for step, failure in write_failures().items():
            with self.subTest(step=step):
                with failure, self.assertRaises(OSError):
                    self.catalog.upsert_product(self.new_jacket())
                self.assertEqual((self.data / "catalog.json").read_bytes(), before)
                self.assertEqual(list(self.data.glob("*.partial")), [])

    def test_a_restore_that_fails_leaves_the_saved_file_and_no_partial(self):
        self.catalog.upsert_product(self.new_jacket())
        saved = (self.data / "catalog.json").read_bytes()
        for step, failure in write_failures().items():
            with self.subTest(step=step):
                with failure, self.assertRaises(OSError):
                    self.catalog.restore_backup()
                self.assertEqual((self.data / "catalog.json").read_bytes(), saved)
                self.assertEqual(list(self.data.glob("*.partial")), [])

    def test_a_partial_left_by_a_crash_is_replaced_by_the_next_save(self):
        (self.data / "catalog.json.partial").write_text('{"jackets": [', encoding="utf-8")
        self.catalog.upsert_product(self.new_jacket())
        self.assertIn("SAC-0999", [p["id"] for p in self.catalog.products()])
        self.assertEqual(list(self.data.glob("*.partial")), [])

    def test_every_save_on_the_seed_is_refused_naming_it_and_nothing_is_written(self):
        before = {p.name: p.read_bytes() for p in self.data.glob("*.json")}
        saves = {
            "products": lambda: self.catalog.save_products(self.catalog.products()),
            "guides": lambda: self.catalog.save_guides(self.catalog.guides()),
            "upsert": lambda: self.catalog.upsert_product(self.new_jacket()),
            "delete": lambda: self.catalog.delete_product("SAC-0388"),
            "csv": lambda: self.catalog.import_csv(self.catalog.export_csv(), mode="replace"),
            "image": lambda: self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"png").decode()),
        }
        with self.on_the_seed():
            for name, save in saves.items():
                with self.subTest(save=name):
                    with self.assertRaises(CatalogError) as raised:
                        save()
                    message = "; ".join(raised.exception.errors)
                    for term in ("seed", "--seed", "DATA_DIR"):
                        self.assertIn(term, message)
        self.assertEqual({p.name: p.read_bytes() for p in self.data.glob("*.json")}, before)
        self.assertFalse((self.storage / "images").exists())
        self.assertFalse((self.storage / "backups").exists())

    def test_reads_and_the_export_keep_working_on_the_seed(self):
        with self.on_the_seed():
            self.assertEqual(len(self.catalog.products()), 17)
            self.assertEqual(len(self.catalog.guides()), 8)
            self.assertEqual(len(self.catalog.export_csv().splitlines()), 18)

    def test_only_the_seed_folder_itself_is_the_seed(self):
        with self.on_the_seed():
            self.assertTrue(Catalog(self.data, self.storage).is_seed)
            self.assertTrue(Catalog(self.data / "full" / "..", self.storage).is_seed)
            self.assertFalse(Catalog(self.data / "full", self.storage).is_seed)
            self.assertFalse(Catalog(self.data.parent / "other", self.storage).is_seed)

    def test_a_differently_cased_spelling_of_the_seed_counts_as_the_seed(self):
        if not Path(str(self.data).upper()).exists():
            self.skipTest("the temporary filesystem is case-sensitive")
        with self.on_the_seed():
            self.assertTrue(Catalog(Path(str(self.data).upper()), self.storage).is_seed)

    def test_a_malformed_csv_on_the_seed_gets_the_seed_refusal(self):
        with self.on_the_seed(), self.assertRaises(CatalogError) as raised:
            self.catalog.import_csv("not,a,catalog\n1,2", mode="replace")
        self.assertEqual(raised.exception.errors, [SEED_REFUSAL])

    def test_a_catalog_inside_the_seed_folder_saves_as_before(self):
        full = Catalog(self.data / "full", self.storage)
        guide = {"id": "GUIA-99", "text": "Gala: smoking negro."}
        with self.on_the_seed():
            full.save_guides(full.guides() + [guide])
        self.assertIn(guide, full.guides())

    def test_the_repository_data_folder_is_the_seed(self):
        """Read only: nothing here saves, so the real data/ is never at risk."""
        self.assertTrue(Catalog(ROOT / "data", self.storage).is_seed)
        self.assertFalse(Catalog(ROOT / "data" / "full", self.storage).is_seed)

    def new_jacket(self, **changes):
        jacket = {"id": "SAC-0999", "type": "jacket", "name": "Saco lino negro", "color": "#111111",
                  "color_name": "negro", "price": 199000, "stock": {"50": 2}, "occasions": ["night_wedding"],
                  "season": "summer", "description": "Saco de lino negro, liviano y formal, para casamiento de noche."}
        jacket.update(changes)
        return jacket

    def test_a_valid_product_is_saved_with_a_backup(self):
        self.catalog.upsert_product(self.new_jacket(image="https://example.com/saco.jpg"))
        saved = next(p for p in self.catalog.products() if p["id"] == "SAC-0999")
        self.assertEqual(saved["image"], "https://example.com/saco.jpg")
        self.assertTrue(any((Path(self._tmp.name) / "storage" / "backups").iterdir()))

    def test_restore_backup_puts_back_the_files_the_last_save_replaced(self):
        before = (self.data / "catalog.json").read_bytes()
        self.catalog.upsert_product(self.new_jacket())
        self.catalog.restore_backup()
        self.assertEqual((self.data / "catalog.json").read_bytes(), before)

    def test_restore_backup_leaves_files_the_last_save_did_not_replace(self):
        """Two saves on one clock reading; undoing the second puts back only the file it replaced."""
        guides = (self.data / "guides.json").read_bytes()
        with frozen_clock():
            self.catalog.upsert_product(self.new_jacket())
            saved = (self.data / "catalog.json").read_bytes()
            self.catalog.save_guides(self.catalog.guides() + [{"id": "GUIA-20", "text": "Gala: smoking negro."}])
        self.catalog.restore_backup()
        self.assertEqual((self.data / "catalog.json").read_bytes(), saved)
        self.assertEqual((self.data / "guides.json").read_bytes(), guides)

    def test_two_saves_leave_two_backup_folders_the_first_with_the_original(self):
        original = (self.data / "guides.json").read_bytes()
        guides = self.catalog.guides()
        self.catalog.save_guides(guides[:-1])
        self.catalog.save_guides(guides[:-2])
        backups = sorted((self.storage / "backups").iterdir())
        self.assertEqual(len(backups), 2)
        self.assertEqual((backups[0] / "guides.json").read_bytes(), original)

    def test_two_saves_on_one_clock_reading_still_get_two_backup_folders(self):
        original = (self.data / "guides.json").read_bytes()
        guides = self.catalog.guides()
        with frozen_clock():
            self.catalog.save_guides(guides[:-1])
            between = (self.data / "guides.json").read_bytes()
            self.catalog.save_guides(guides[:-2])
        backups = sorted((self.storage / "backups").iterdir())
        self.assertEqual([(b / "guides.json").read_bytes() for b in backups], [original, between])

    def test_an_invalid_change_writes_nothing(self):
        before = (self.data / "catalog.json").read_text(encoding="utf-8")
        with self.assertRaises(CatalogError) as raised:
            self.catalog.upsert_product(self.new_jacket(price=-5, season="verano", image="ftp://x"))
        self.assertTrue(any("price" in e for e in raised.exception.errors))
        self.assertEqual((self.data / "catalog.json").read_text(encoding="utf-8"), before)

    def test_csv_round_trip_and_upsert(self):
        exported = self.catalog.export_csv()
        count, _ = self.catalog.import_csv(exported, mode="replace")
        self.assertEqual(count, 17)
        self.assertEqual(len(self.catalog.products()), 17)
        line = ("SAC-0999,jacket,Saco lino negro,#111111,negro,199000,48:1;50:2,summer,"
                "\"Saco de lino negro, liviano y formal.\",,night_wedding;formal\n")
        self.catalog.import_csv(exported.splitlines()[0] + "\n" + line, mode="upsert")
        new = next(p for p in self.catalog.products() if p["id"] == "SAC-0999")
        self.assertEqual((new["stock"], new["occasions"]), ({"48": 1, "50": 2}, ["night_wedding", "formal"]))
        self.assertEqual(len(self.catalog.products()), 18)

    def test_a_csv_column_the_catalog_does_not_have_is_reported_as_ignored(self):
        header = "id,type,name,color,color_name,price,stock,legacy_flag,season,description\n"
        line = "SAC-0999,jacket,Saco lino negro,#111111,negro,199000,50:2,true,summer,\"Saco de lino negro.\"\n"
        count, warnings = self.catalog.import_csv(header + line, mode="upsert")
        self.assertEqual(count, 1)
        self.assertTrue(any("legacy_flag" in w for w in warnings), warnings)

    def test_an_uploaded_image_is_stored_and_linked(self):
        png = (ROOT / "docs" / "img" / "logo-unicen.png").read_bytes()
        path = self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(png).decode())
        self.assertEqual(path, "/images/SAC-0388.png")
        self.assertTrue((Path(self._tmp.name) / "storage" / "images" / "SAC-0388.png").is_file())
        with self.assertRaises(CatalogError):
            self.catalog.save_image("SAC-0388", "application/pdf", "AAAA")

    def image_of(self, sku: str) -> str | None:
        return next(p.get("image") for p in self.catalog.products() if p["id"] == sku)

    def break_catalog_on_disk(self):
        """A hand-edited catalog.json the validator refuses, so the next save fails after the checks."""
        raw = json.loads((self.data / "catalog.json").read_text(encoding="utf-8"))
        raw["shirts"][0]["price"] = 0
        (self.data / "catalog.json").write_text(json.dumps(raw), encoding="utf-8")

    def test_a_refused_upload_keeps_the_previous_image_and_the_catalog_pointing_at_it(self):
        images = self.storage / "images"
        self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
        self.break_catalog_on_disk()
        for content_type in ("image/jpeg", "image/png"):
            with self.subTest(content_type=content_type):
                with self.assertRaises(CatalogError):
                    self.catalog.save_image("SAC-0388", content_type, base64.b64encode(b"second").decode())
                self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.png"])
                self.assertEqual((images / "SAC-0388.png").read_bytes(), b"first")
                self.assertEqual(self.image_of("SAC-0388"), "/images/SAC-0388.png")

    def test_an_accepted_upload_replaces_the_previous_image(self):
        images = self.storage / "images"
        for second, kept in (("image/jpeg", "SAC-0388.jpg"), ("image/png", "SAC-0388.png")):
            with self.subTest(second=second):
                self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
                self.catalog.save_image("SAC-0388", second, base64.b64encode(b"second").decode())
                self.assertEqual(sorted(p.name for p in images.iterdir()), [kept])
                self.assertEqual((images / kept).read_bytes(), b"second")
                self.assertEqual(self.image_of("SAC-0388"), f"/images/{kept}")

    def test_restore_backup_after_an_upload_puts_the_previous_image_back(self):
        """What the API does when the rebuild after an upload fails."""
        images = self.storage / "images"
        for second in ("image/jpeg", "image/png"):
            with self.subTest(second=second):
                self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
                self.catalog.save_image("SAC-0388", second, base64.b64encode(b"second").decode())
                self.catalog.restore_backup()
                self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.png"])
                self.assertEqual((images / "SAC-0388.png").read_bytes(), b"first")
                self.assertEqual(self.image_of("SAC-0388"), "/images/SAC-0388.png")
        with self.subTest(second="first upload"):
            self.catalog.save_image("SAC-0417", "image/png", base64.b64encode(b"only").decode())
            self.catalog.restore_backup()
            self.assertEqual(list(images.glob("SAC-0417.*")), [])
            self.assertIsNone(self.image_of("SAC-0417"))

    def test_a_failed_image_swap_rolls_back_the_catalog_and_the_previous_image(self):
        """Retiring the old image into the backup fails after the catalog save, under a new name and under the same one."""
        images = self.storage / "images"
        self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
        for content_type, failure in (
            ("image/jpeg", mock.patch("src.admin.catalog.shutil.move", side_effect=OSError("disk full"))),
            ("image/png", mock.patch("src.admin.catalog.shutil.copy2", side_effect=OSError("disk full"))),
        ):
            with self.subTest(content_type=content_type):
                with failure, self.assertRaises(OSError):
                    self.catalog.save_image("SAC-0388", content_type, base64.b64encode(b"second").decode())
                self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.png"])
                self.assertEqual((images / "SAC-0388.png").read_bytes(), b"first")
                self.assertEqual(self.image_of("SAC-0388"), "/images/SAC-0388.png")

    def test_a_same_name_upload_never_leaves_the_image_missing(self):
        images = self.storage / "images"
        self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
        real_replace = os.replace
        seen = []

        def recording(src, dst):
            if str(src).endswith(".partial") and Path(src).parent == images:
                seen.append((images / "SAC-0388.png").exists())
            return real_replace(src, dst)

        with mock.patch("src.admin.catalog.os.replace", recording):
            self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"second").decode())
        self.assertEqual(seen, [True])
        self.assertEqual((images / "SAC-0388.png").read_bytes(), b"second")

    def test_an_upload_stopped_at_any_step_leaves_the_catalog_image_on_disk(self):
        """The process can die between any two file swaps; the image the catalog names exists after each."""
        finished = False
        for stop_at in range(10):
            with self.subTest(stop_at=stop_at):
                folder = Path(self._tmp.name) / f"stopped-{stop_at}"
                shutil.copytree(self.data, folder / "data")
                catalog = Catalog(folder / "data", folder / "storage")
                catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
                done = subprocess.run(
                    [sys.executable, "-c", UPLOAD_STOPPED_AT, str(folder / "data"), str(folder / "storage"),
                     str(stop_at)], cwd=ROOT, capture_output=True, text=True)
                self.assertIn(done.returncode, (0, 3), done.stderr)
                image = next(p.get("image") for p in catalog.products() if p["id"] == "SAC-0388")
                self.assertTrue((folder / "storage" / image.removeprefix("/")).is_file(), image)
                finished = done.returncode == 0
            if finished:
                break
        self.assertTrue(finished)

    def test_the_next_upload_removes_a_partial_an_interrupted_one_left(self):
        images = self.storage / "images"
        self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
        (images / "SAC-0388.jpg.partial").write_bytes(b"half")
        self.catalog.save_image("SAC-0388", "image/webp", base64.b64encode(b"second").decode())
        self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.webp"])

    def test_an_image_write_that_fails_leaves_the_previous_image_and_no_partial(self):
        images = self.storage / "images"
        self.catalog.save_image("SAC-0388", "image/png", base64.b64encode(b"first").decode())
        for content_type in ("image/jpeg", "image/png"):
            for step, failure in write_failures().items():
                with self.subTest(content_type=content_type, step=step):
                    with failure, self.assertRaises(OSError):
                        self.catalog.save_image("SAC-0388", content_type, base64.b64encode(b"second").decode())
                    self.assertEqual(sorted(p.name for p in images.iterdir()), ["SAC-0388.png"])
                    self.assertEqual((images / "SAC-0388.png").read_bytes(), b"first")
                    self.assertEqual(self.image_of("SAC-0388"), "/images/SAC-0388.png")

    def test_an_image_that_is_not_valid_base64_is_refused_and_nothing_written(self):
        images = Path(self._tmp.name) / "storage" / "images"
        before = self.catalog.products()
        for data in ("abc", "%%%", "", "añb="):
            with self.subTest(data=data), self.assertRaises(CatalogError):
                self.catalog.save_image("SAC-0388", "image/png", data)
        self.assertEqual(list(images.glob("SAC-0388.*")), [])
        self.assertEqual(self.catalog.products(), before)

    def test_guides_are_validated(self):
        guides = self.catalog.guides() + [{"id": "GUIA-20", "text": "Gala: smoking negro."}]
        self.catalog.save_guides(guides)
        self.assertEqual(len(self.catalog.guides()), 9)
        with self.assertRaises(CatalogError):
            self.catalog.save_guides(guides + [{"id": "mal", "text": ""}])

    def test_a_product_with_a_null_or_non_string_text_is_refused_and_nothing_written(self):
        before = (self.data / "catalog.json").read_bytes()
        for field in ("name", "description"):
            for value in (None, 123):
                with self.subTest(field=field, value=value):
                    products = self.catalog.products()
                    products[0][field] = value
                    with self.assertRaises(CatalogError) as raised:
                        self.catalog.save_products(products)
                    self.assertTrue(any(field in e for e in raised.exception.errors))
                    self.assertEqual((self.data / "catalog.json").read_bytes(), before)

    def test_a_guide_with_a_null_text_is_refused_not_saved_as_none(self):
        before = (self.data / "guides.json").read_bytes()
        guides = self.catalog.guides()
        guides[0]["text"] = None
        with self.assertRaises(CatalogError):
            self.catalog.save_guides(guides)
        self.assertEqual((self.data / "guides.json").read_bytes(), before)
        self.assertNotIn("None", [g["text"] for g in self.catalog.guides()])

    def test_removing_every_guide_is_refused(self):
        before = (self.data / "guides.json").read_bytes()
        with self.assertRaises(CatalogError):
            self.catalog.save_guides([])
        self.assertEqual((self.data / "guides.json").read_bytes(), before)

    def test_a_malformed_profiles_file_refuses_a_save_with_catalog_error(self):
        profiles = json.loads((self.data / "profiles.json").read_text(encoding="utf-8"))
        profiles["users"][0]["price_range"] = [100000]
        (self.data / "profiles.json").write_text(json.dumps(profiles), encoding="utf-8")
        before = (self.data / "guides.json").read_bytes()
        with self.assertRaises(CatalogError) as raised:
            self.catalog.save_guides(self.catalog.guides())
        self.assertTrue(any("price_range" in e for e in raised.exception.errors))
        self.assertEqual((self.data / "guides.json").read_bytes(), before)

    def test_a_profiles_file_that_is_not_utf8_refuses_a_save_with_catalog_error(self):
        text = (self.data / "profiles.json").read_text(encoding="utf-8").replace('"azul"', '"bordó"', 1)
        (self.data / "profiles.json").write_bytes(text.encode("latin-1"))
        before = (self.data / "guides.json").read_bytes()
        with self.assertRaises(CatalogError) as raised:
            self.catalog.save_guides(self.catalog.guides())
        self.assertTrue(any(e.startswith("profiles.json:") for e in raised.exception.errors))
        self.assertEqual((self.data / "guides.json").read_bytes(), before)

    def test_guide_ids_and_texts_are_saved_stripped(self):
        self.catalog.save_guides(self.catalog.guides() + [{"id": " GUIA-20 ", "text": "  Gala: smoking negro.  "}])
        self.assertIn({"id": "GUIA-20", "text": "Gala: smoking negro."}, self.catalog.guides())

    def test_stock_text(self):
        self.assertEqual(parse_stock("48:1; 50:3"), {"48": 1, "50": 3})
        self.assertEqual(json.dumps(parse_stock("m:2")), '{"M": 2}')


if __name__ == "__main__":
    unittest.main()
