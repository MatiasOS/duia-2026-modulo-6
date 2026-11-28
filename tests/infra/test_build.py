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

from src.infra import build, seed_data
from src.infra import config as infra_config
from src.infra.build import storage_ready
from src.infra.config import ROOT, load_settings
from src.infra.corpus_index import CorpusIndex
from src.infra.stock_db import build_stock_db
from tests.infra.broken_data import BROKEN_DATA, break_data
from tests.storage import constant_embedding, failed_build_storage, offline_storage, seed_copy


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
        with tempfile.TemporaryDirectory() as folder:
            settings = replace(load_settings(), data_dir=ROOT / "data", storage_dir=Path(folder))
            build_stock_db(settings.stock_db_path, seed_data.load_products(settings.data_dir))
            index = CorpusIndex(settings.chroma_dir, settings.embedding_model, embedder=constant_embedding)
            try:
                index.rebuild([])
            finally:
                index.close()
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
                    with mock.patch.dict(os.environ, env), mock.patch.object(infra_config, "_load_dotenv"), \
                            redirect_stdout(io.StringIO()):
                        self.assertEqual(build.main([]), 1)
                    self.assertEqual(snapshot(storage), before)


if __name__ == "__main__":
    unittest.main()
