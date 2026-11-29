"""Tests of src/infra/config.py."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.infra import config


class LoadSettings(unittest.TestCase):
    def _load(self, **env):
        """Load the settings, ignoring any .env on the machine so the tests do not depend on it."""
        with mock.patch.object(config, "_load_dotenv"), mock.patch.dict(os.environ, env):
            for name in ("DATA_DIR", "STORAGE_DIR", "EMBEDDING_MODEL"):
                if name not in env:
                    os.environ.pop(name, None)
            return config.load_settings()

    def test_defaults(self):
        settings = self._load()
        self.assertEqual(settings.storage_dir, config.ROOT / "storage")
        self.assertEqual(settings.data_dir, config.ROOT / "data")
        self.assertEqual(settings.embedding_model, config.DEFAULT_EMBEDDING_MODEL)
        self.assertEqual(settings.stock_db_path, config.ROOT / "storage" / "outfit.db")
        self.assertEqual(settings.chroma_dir, config.ROOT / "storage" / "chroma")

    def test_relative_storage_dir_is_resolved_from_the_repository_root(self):
        self.assertEqual(self._load(STORAGE_DIR="somewhere").storage_dir, config.ROOT / "somewhere")

    def test_absolute_storage_dir_is_kept(self):
        absolute = Path(config.ROOT.anchor) / "elsewhere"
        self.assertEqual(self._load(STORAGE_DIR=str(absolute)).storage_dir, absolute)

    def test_embedding_model_can_be_overridden(self):
        self.assertEqual(self._load(EMBEDDING_MODEL="some/model").embedding_model, "some/model")

    def test_empty_variables_fall_back_to_the_defaults(self):
        settings = self._load(STORAGE_DIR="", EMBEDDING_MODEL="")
        self.assertEqual(settings.storage_dir, config.ROOT / "storage")
        self.assertEqual(settings.embedding_model, config.DEFAULT_EMBEDDING_MODEL)

    def test_storage_follows_data_dir_when_storage_dir_is_unset(self):
        for data_dir, storage in (("data", "storage"), ("data/full", "storage/full"), ("data/full/", "storage/full"),
                                  ("./data/full", "storage/full"), (str(config.ROOT / "data" / "full"), "storage/full")):
            with self.subTest(data_dir=data_dir):
                self.assertEqual(self._load(DATA_DIR=data_dir).storage_dir, config.ROOT / storage)

    def test_a_data_dir_spelled_with_dots_or_a_link_maps_to_its_storage(self):
        """Never a storage inside data/ itself, where the generated files would sit next to the versioned seed."""
        for data_dir, storage in (("data/../data/full", "storage/full"), ("data/full/..", "storage"),
                                  ("data/..", "storage")):
            with self.subTest(data_dir=data_dir):
                self.assertEqual(self._load(DATA_DIR=data_dir).storage_dir, config.ROOT / storage)
        with tempfile.TemporaryDirectory() as folder:
            link = Path(folder) / "repository"
            try:
                link.symlink_to(config.ROOT, target_is_directory=True)
            except OSError:
                self.skipTest("symlinks are not available")
            self.assertEqual(self._load(DATA_DIR=str(link / "data" / "full")).storage_dir,
                             config.ROOT / "storage" / "full")

    def test_an_explicit_storage_dir_wins_over_data_dir(self):
        self.assertEqual(self._load(DATA_DIR="data/full", STORAGE_DIR="somewhere").storage_dir,
                         config.ROOT / "somewhere")

    def test_a_data_dir_outside_data_keeps_the_default_storage(self):
        outside = Path(config.ROOT.anchor) / "elsewhere" / "catalog"
        self.assertEqual(self._load(DATA_DIR=str(outside)).storage_dir, config.ROOT / "storage")


if __name__ == "__main__":
    unittest.main()
