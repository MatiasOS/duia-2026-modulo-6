"""Tests of src/infra/build.py: readiness is what the index holds, not which files exist, and invalid data builds nothing."""
import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

try:
    import chromadb  # noqa: F401
except ImportError:  # pragma: no cover
    chromadb = None

from src.infra import build, manifest
from src.infra import config as infra_config
from src.infra.build import storage_ready
from src.infra.config import ROOT, load_settings
from src.infra.corpus_index import COLLECTION_NAME, CorpusIndex
from tests.infra.broken_data import BROKEN_DATA, break_data
from tests.storage import constant_embedding, failed_build_storage, offline_storage, seed_copy

SEED = ROOT / "data"
FULL = ROOT / "data" / "full"


def settings(storage: Path, data_dir: Path):
    """The settings a build with ``DATA_DIR=data_dir`` and ``STORAGE_DIR=storage`` runs with, ignoring any .env."""
    with mock.patch.object(infra_config, "load_env_file"):
        return replace(load_settings(), data_dir=Path(data_dir), storage_dir=Path(storage))


def snapshot(root: Path) -> dict[str, bytes]:
    """Every file under ``root``, by relative path, with its bytes."""
    return {str(path.relative_to(root)): path.read_bytes() for path in sorted(root.rglob("*")) if path.is_file()}


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class StorageReadyTests(unittest.TestCase):
    def test_a_built_storage_is_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertTrue(storage_ready(offline_storage(Path(folder))))

    def test_storage_after_a_failed_index_build_is_not_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertFalse(storage_ready(failed_build_storage(Path(folder))))

    def test_a_stock_base_with_a_column_the_schema_dropped_is_not_ready(self):
        """A base built before a column was dropped holds data from that older catalog: rebuild it."""
        with tempfile.TemporaryDirectory() as folder:
            settings = offline_storage(Path(folder))
            connection = sqlite3.connect(settings.stock_db_path)
            connection.execute("ALTER TABLE products ADD COLUMN dropped_flag INTEGER NOT NULL DEFAULT 0")
            connection.commit()
            connection.close()
            self.assertFalse(storage_ready(settings))

    def test_an_empty_index_is_not_ready(self):
        """Data with no products and no guides builds a matching manifest: only the empty index stops it."""
        with tempfile.TemporaryDirectory() as folder:
            data = seed_copy(Path(folder) / "data")
            (data / "catalog.json").write_text("{}", encoding="utf-8")
            (data / "guides.json").write_text('{"guides": []}', encoding="utf-8")
            settings = offline_storage(Path(folder) / "storage", data_dir=data)
            self.assertEqual(manifest.differences(settings), [])
            self.assertFalse(storage_ready(settings))

    def test_an_index_of_the_older_layout_is_not_ready(self):
        """Built before a source could have several vectors: run.py rebuilds it."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            settings = offline_storage(Path(folder))
            client = chromadb.PersistentClient(
                path=str(settings.chroma_dir), settings=chromadb.Settings(anonymized_telemetry=False)
            )
            collection = client.get_collection(COLLECTION_NAME, embedding_function=None)
            collection.modify(metadata={"embedding_model": settings.embedding_model, "note": "older layout"})
            client.close()
            self.assertFalse(storage_ready(settings))

    def test_an_empty_folder_is_not_ready_and_stays_empty(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = replace(load_settings(), data_dir=ROOT / "data", storage_dir=Path(folder))
            self.assertFalse(storage_ready(settings))
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_an_index_built_with_another_model_is_not_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = replace(offline_storage(Path(folder)), embedding_model="another/model")
            self.assertFalse(storage_ready(settings))

    def test_a_storage_built_from_another_dataset_is_not_ready(self):
        with tempfile.TemporaryDirectory() as folder:
            settings = offline_storage(Path(folder), data_dir=FULL)
            self.assertTrue(storage_ready(settings))
            self.assertFalse(storage_ready(replace(settings, data_dir=SEED)))

    def test_a_storage_whose_data_cannot_be_read_is_not_ready(self):
        """run.py then runs the build, whose validator says what is wrong with the file."""
        with tempfile.TemporaryDirectory() as folder:
            settings = offline_storage(Path(folder) / "storage", data_dir=seed_copy(Path(folder) / "data"))
            (settings.data_dir / "catalog.json").write_text('{"jackets": [', encoding="utf-8")
            self.assertFalse(storage_ready(settings))

    def test_a_storage_without_a_manifest_is_not_ready(self):
        """A storage built before the manifest existed: run.py rebuilds it once."""
        with tempfile.TemporaryDirectory() as folder:
            settings = offline_storage(Path(folder))
            (settings.storage_dir / "manifest.json").unlink()
            self.assertFalse(storage_ready(settings))


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class BuildRecordsTheManifestTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = Path(tmp.name) / "storage"

    def build(self, *argv: str, data_dir: Path) -> int:
        """``python -m src.infra.build *argv`` with ``DATA_DIR=data_dir`` into this test's storage, without the model."""
        env = {"DATA_DIR": str(data_dir), "STORAGE_DIR": str(self.storage)}
        with mock.patch.dict(os.environ, env), mock.patch.object(infra_config, "load_env_file"), \
                mock.patch("src.infra.corpus_index.SentenceTransformerEmbedder.__call__",
                           lambda _, texts: constant_embedding(texts)), \
                redirect_stdout(io.StringIO()):
            return build.main(list(argv))

    def parts_that_differ(self, data_dir: Path) -> list[str]:
        """The parts of this test's storage that do not match ``data_dir``, by the label each reason starts with."""
        return [reason.split(" was ")[0] for reason in manifest.differences(settings(self.storage, data_dir))]

    def test_a_build_leaves_a_manifest_that_matches_its_data(self):
        self.assertEqual(self.build(data_dir=SEED), 0)
        self.assertTrue((self.storage / "manifest.json").is_file())
        self.assertEqual(manifest.differences(settings(self.storage, SEED)), [])
        self.assertTrue(storage_ready(settings(self.storage, SEED)))

    def test_a_data_edit_during_a_build_is_not_recorded_as_built(self):
        """The index is embedded from the guides as they were; one edited meanwhile must not pass for built."""
        data = seed_copy(Path(self.storage.parent) / "data")
        current = settings(self.storage, data)

        def embed_while_guides_change(texts: list[str]) -> list[list[float]]:
            guides = data / "guides.json"
            guides.write_text(guides.read_text(encoding="utf-8").replace('"text": "', '"text": "Editada. ', 1),
                              encoding="utf-8")
            return constant_embedding(texts)

        build.build_stock(current)
        index = CorpusIndex(current.chroma_dir, current.embedding_model, embedder=embed_while_guides_change)
        try:
            build.build_index(current, index)
        finally:
            index.close()
        self.assertEqual(self.parts_that_differ(data), ["the RAG index"])

    def test_stock_only_and_index_only_update_only_their_part(self):
        self.assertEqual(self.build(data_dir=SEED), 0)
        self.assertEqual(self.build("--stock-only", data_dir=FULL), 0)
        self.assertEqual(self.parts_that_differ(FULL), ["the RAG index"])
        self.assertEqual(self.parts_that_differ(SEED), ["the stock base"])
        self.assertEqual(self.build("--index-only", data_dir=FULL), 0)
        self.assertEqual(self.parts_that_differ(FULL), [])


@unittest.skipIf(chromadb is None, "chromadb is not installed")
class BuildRefusesInvalidDataTests(unittest.TestCase):
    def test_build_exits_1_and_leaves_the_storage_untouched_for_the_issue_cases(self):
        with tempfile.TemporaryDirectory() as folder:
            storage = offline_storage(Path(folder) / "storage").storage_dir
            before = snapshot(storage)
            for case in BROKEN_DATA:
                with self.subTest(case):
                    data = seed_copy(Path(folder) / case.replace(" ", "_"))
                    break_data(data, case)
                    env = {"DATA_DIR": str(data), "STORAGE_DIR": str(storage)}
                    with mock.patch.dict(os.environ, env), mock.patch.object(infra_config, "load_env_file"), \
                            redirect_stdout(io.StringIO()):
                        self.assertEqual(build.main([]), 1)
                    self.assertEqual(snapshot(storage), before)


if __name__ == "__main__":
    unittest.main()
