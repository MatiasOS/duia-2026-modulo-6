"""Tests of src/infra/manifest.py: the storage records the data it was built from, and a mismatch is named."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from src.infra import manifest
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT, Settings
from tests.storage import seed_copy

SEED = ROOT / "data"
FULL = ROOT / "data" / "full"


def settings(storage: Path, data_dir: Path) -> Settings:
    return Settings(data_dir=Path(data_dir), storage_dir=Path(storage), embedding_model=DEFAULT_EMBEDDING_MODEL)


def edit_json(path: Path, change) -> None:
    """Apply ``change`` to the JSON document at ``path`` and write it back."""
    document = json.loads(path.read_text(encoding="utf-8"))
    change(document)
    path.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")


class ManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.storage = self.folder / "storage"

    def recorded(self, data_dir: Path, parts: tuple = ("stock", "index")) -> Settings:
        """Settings for ``data_dir`` on this test's storage, with ``parts`` recorded from it."""
        current = settings(self.storage, data_dir)
        for part in parts:
            with manifest.recording(current, part):
                pass
        return current

    def test_a_storage_without_a_manifest_differs(self):
        reasons = manifest.differences(settings(self.storage, SEED))
        self.assertEqual(len(reasons), 1)
        self.assertIn("manifest.json", reasons[0])

    def test_parts_recorded_from_data_dir_match_it(self):
        self.assertEqual(manifest.differences(self.recorded(SEED)), [])

    def test_a_storage_from_another_dataset_differs_and_names_both_folders(self):
        self.recorded(FULL)
        reasons = manifest.differences(settings(self.storage, SEED))
        self.assertEqual(len(reasons), 2)
        for reason in reasons:
            self.assertIn("'data/full'", reason)
            self.assertIn("'data'", reason)

    def test_an_edited_catalog_changes_both_parts(self):
        current = self.recorded(seed_copy(self.folder / "data"))
        edit_json(current.data_dir / "catalog.json", lambda catalog: catalog["jackets"][0].update(
            price=catalog["jackets"][0]["price"] + 1000))
        reasons = manifest.differences(current)
        self.assertEqual(len(reasons), 2)
        self.assertTrue(all("catalog.json" in reason for reason in reasons), reasons)

    def test_an_edited_guide_changes_only_the_index(self):
        current = self.recorded(seed_copy(self.folder / "data"))
        edit_json(current.data_dir / "guides.json", lambda guides: guides["guides"][0].update(
            text=guides["guides"][0]["text"] + " Otra frase."))
        reasons = manifest.differences(current)
        self.assertEqual(len(reasons), 1)
        self.assertIn("RAG index", reasons[0])
        self.assertIn("guides.json", reasons[0])

    def test_rewriting_a_json_file_with_other_formatting_is_no_change(self):
        """An admin save or a Windows checkout rewrites the file; the content is what was built."""
        current = self.recorded(seed_copy(self.folder / "data"))
        catalog = current.data_dir / "catalog.json"
        document = json.loads(catalog.read_text(encoding="utf-8"))
        catalog.write_bytes(json.dumps(document, indent=4, ensure_ascii=False).replace("\n", "\r\n").encode("utf-8"))
        self.assertEqual(manifest.differences(current), [])

    def test_another_embedding_model_changes_only_the_index(self):
        reasons = manifest.differences(replace(self.recorded(SEED), embedding_model="other/model"))
        self.assertEqual(len(reasons), 1)
        self.assertIn("RAG index", reasons[0])
        self.assertIn("embedding model", reasons[0])

    def test_a_part_never_recorded_differs(self):
        reasons = manifest.differences(self.recorded(SEED, parts=("stock",)))
        self.assertEqual(len(reasons), 1)
        self.assertIn("RAG index", reasons[0])

    def test_recording_one_part_keeps_the_other(self):
        """A --stock-only build from another dataset leaves the index recorded from the first one."""
        self.recorded(SEED)
        with manifest.recording(settings(self.storage, FULL), "stock"):
            pass
        on_full = manifest.differences(settings(self.storage, FULL))
        on_seed = manifest.differences(settings(self.storage, SEED))
        self.assertEqual(len(on_full), 1)
        self.assertIn("RAG index", on_full[0])
        self.assertEqual(len(on_seed), 1)
        self.assertIn("stock base", on_seed[0])

    def test_an_unreadable_manifest_differs_and_the_next_record_replaces_it(self):
        self.storage.mkdir()
        (self.storage / "manifest.json").write_text("{", encoding="utf-8")
        reasons = manifest.differences(settings(self.storage, SEED))
        self.assertEqual(len(reasons), 1)
        self.assertIn("manifest.json", reasons[0])
        self.assertEqual(manifest.differences(self.recorded(SEED)), [])

    def test_a_data_file_that_cannot_be_read_is_a_difference_naming_it(self):
        """A hand edit that breaks the JSON, or a missing file: named, with the validator to run, not a bare traceback."""
        current = self.recorded(seed_copy(self.folder / "data"))
        (current.data_dir / "catalog.json").write_text('{"jackets": [', encoding="utf-8")
        (current.data_dir / "guides.json").unlink()
        reasons = manifest.differences(current)
        self.assertEqual(len(reasons), 2)
        self.assertIn("catalog.json", reasons[0])
        self.assertIn("guides.json", reasons[1])
        self.assertTrue(all("python -m src.infra.validate" in reason for reason in reasons), reasons)
        with self.assertRaises(manifest.StorageMismatchError):
            manifest.check(current)

    def test_check_raises_naming_the_folders_and_the_build_command(self):
        self.recorded(FULL)
        with self.assertRaises(manifest.StorageMismatchError) as raised:
            manifest.check(settings(self.storage, SEED))
        for text in ("'data/full'", "'data'", "python -m src.infra.build"):
            self.assertIn(text, str(raised.exception))

    def test_a_build_that_raises_records_nothing(self):
        self.recorded(SEED)
        with self.assertRaises(RuntimeError), manifest.recording(settings(self.storage, FULL), "stock"):
            raise RuntimeError("the build failed")
        self.assertEqual(manifest.differences(settings(self.storage, SEED)), [])

    def test_check_accepts_a_matching_storage(self):
        manifest.check(self.recorded(SEED))


if __name__ == "__main__":
    unittest.main()
