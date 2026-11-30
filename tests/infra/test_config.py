"""Tests of src/infra/config.py."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from src.infra import config
from src.rag import config as rag_config

ENV_FILE_VARIABLES = ("DATA_DIR", "STORAGE_DIR", "EMBEDDING_MODEL", "GROQ_API_KEY")
"""Variables the ``EnvFile`` tests write in their ``.env``: the shell's values would win over the file."""


class EnvFile(unittest.TestCase):
    """Every module reads one ``.env``: the repository root's, never one found elsewhere."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.env_file = Path(folder.name) / ".env"
        shell = {name: value for name, value in os.environ.items() if name not in ENV_FILE_VARIABLES}
        for patcher in (mock.patch.object(config, "ENV_FILE", self.env_file),
                        mock.patch.dict(os.environ, shell, clear=True)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_storage_settings_come_from_the_file(self):
        self.env_file.write_text("DATA_DIR=data/full\n")
        self.assertEqual(config.load_settings().data_dir, config.ROOT / "data" / "full")

    def test_the_api_key_comes_from_the_same_file(self):
        """src/rag reads ``ENV_FILE`` on its own, not through an earlier ``load_settings()``.

        The message never shows the key: a loader reading another file would put a real one there.
        """
        self.env_file.write_text("GROQ_API_KEY=from-file\n")
        self.assertTrue(rag_config.read_api_key() == "from-file", "GROQ_API_KEY did not come from ENV_FILE")

    def test_an_exported_variable_wins_over_the_file(self):
        self.env_file.write_text("DATA_DIR=data/full\n")
        os.environ["DATA_DIR"] = "data"
        self.assertEqual(config.load_settings().data_dir, config.ROOT / "data")

    def test_a_missing_file_loads_nothing(self):
        """No ``.env`` at the root: nothing else is searched for, not even one in a parent folder.

        Only the names of the changed variables are compared: a failure must not print a secret
        that another ``.env`` holds.
        """
        before = dict(os.environ)
        config.load_settings()
        rag_config.read_api_key()
        changed = {name for name in before.keys() | os.environ.keys() if before.get(name) != os.environ.get(name)}
        self.assertEqual(changed, set())


class LoadSettings(unittest.TestCase):
    def _load(self, **env):
        """Load the settings, ignoring any .env on the machine so the tests do not depend on it."""
        with mock.patch.object(config, "load_env_file"), mock.patch.dict(os.environ, env):
            for name in ("DATA_DIR", "STORAGE_DIR", "EMBEDDING_MODEL"):
                if name not in env:
                    os.environ.pop(name, None)
            return config.load_settings()

    def test_the_env_file_is_the_repository_roots(self):
        """Not one in the current directory or found by searching up from ``src/infra``."""
        self.assertEqual(config.ENV_FILE, config.ROOT / ".env")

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
