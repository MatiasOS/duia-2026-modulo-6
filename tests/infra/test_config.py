"""Tests of src/infra/config.py."""
import os
import unittest
from pathlib import Path
from unittest import mock

from src.infra import config


class LoadSettings(unittest.TestCase):
    def _load(self, **env):
        """Load the settings, ignoring any .env on the machine so the tests do not depend on it."""
        with mock.patch.object(config, "_load_dotenv"), mock.patch.dict(os.environ, env):
            for name in ("STORAGE_DIR", "EMBEDDING_MODEL"):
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


if __name__ == "__main__":
    unittest.main()
