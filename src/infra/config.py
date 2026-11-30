"""Runtime settings for the storage layer, read from the environment.

Nothing here is a secret: the stack is local (SQLite + Chroma), so there are no
credentials to keep out of the repository. The root ``.env`` (``ENV_FILE``) is still honored when
``python-dotenv`` is installed, and it stays out of git (see ``.gitignore``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

ENV_FILE = ROOT / ".env"
"""The one ``.env`` every process reads: the repository root's, never one found by searching parent folders."""

DEFAULT_EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
"""The multilingual model used in Class 2 (RAG_Chroma_Colab): 384 dimensions."""


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    """The shared seed (catalog.json, guides.json, ...)."""
    storage_dir: Path
    """Generated files: the SQLite base and the Chroma store."""
    embedding_model: str
    """sentence-transformers model name."""

    @property
    def stock_db_path(self) -> Path:
        return self.storage_dir / "outfit.db"

    @property
    def chroma_dir(self) -> Path:
        return self.storage_dir / "chroma"


def load_env_file() -> None:
    """Copy ``ENV_FILE`` into ``os.environ`` when python-dotenv is installed.

    A variable already in the environment wins: an exported value beats the file. Without
    python-dotenv, or without the file, only the environment counts.
    """
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(ENV_FILE)


def _storage_for(data_dir: Path) -> Path:
    """The storage generated from ``data_dir``: ``data`` -> ``storage``, ``data/full`` -> ``storage/full``.

    A data folder outside ``data/`` gets the default ``storage``; the storage manifest
    still refuses it if it was built from other data. The path is resolved first, so
    ``..`` or a link to the repository never maps a storage into ``data/`` itself.
    """
    try:
        return ROOT / "storage" / data_dir.resolve().relative_to((ROOT / "data").resolve())
    except ValueError:
        return ROOT / "storage"


def load_settings() -> Settings:
    """Settings from ``DATA_DIR``, ``STORAGE_DIR`` and ``EMBEDDING_MODEL`` (all optional).

    ``DATA_DIR`` defaults to ``data`` (the benchmark's seed); ``run.py`` points it at
    ``data/full`` (the 200-product installation catalog) unless ``--seed`` is given.

    Without ``STORAGE_DIR`` the storage follows ``DATA_DIR`` (``data`` -> ``storage``,
    ``data/full`` -> ``storage/full``), so one variable picks a dataset and its generated
    files together. An explicit ``STORAGE_DIR`` always wins.

    Relative paths are resolved from the repository root, so the result does not
    depend on the directory the process was started from.
    """
    load_env_file()
    data_dir = Path(os.environ.get("DATA_DIR") or "data")
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir
    storage_dir = Path(os.environ["STORAGE_DIR"]) if os.environ.get("STORAGE_DIR") else _storage_for(data_dir)
    if not storage_dir.is_absolute():
        storage_dir = ROOT / storage_dir
    return Settings(
        data_dir=data_dir,
        storage_dir=storage_dir,
        embedding_model=os.environ.get("EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL,
    )
