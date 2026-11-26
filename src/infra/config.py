"""Runtime settings for the storage layer, read from the environment.

Nothing here is a secret: the stack is local (SQLite + Chroma), so there are no
credentials to keep out of the repository. ``.env`` is still honored when
``python-dotenv`` is installed, and it stays out of git (see ``.gitignore``).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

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


def _load_dotenv() -> None:
    """Load ``.env`` when python-dotenv is installed; plain environment variables still work."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv()


def load_settings() -> Settings:
    """Settings from ``DATA_DIR``, ``STORAGE_DIR`` and ``EMBEDDING_MODEL`` (all optional).

    ``DATA_DIR`` defaults to ``data`` (the benchmark's seed); ``run.py`` points it at
    ``data/full`` (the 150-product installation catalog) unless ``--seed`` is given.

    A relative ``STORAGE_DIR`` is resolved from the repository root, so the
    result does not depend on the directory the process was started from.
    """
    _load_dotenv()
    storage_dir = Path(os.environ.get("STORAGE_DIR") or "storage")
    if not storage_dir.is_absolute():
        storage_dir = ROOT / storage_dir
    data_dir = Path(os.environ.get("DATA_DIR") or "data")
    if not data_dir.is_absolute():
        data_dir = ROOT / data_dir
    return Settings(
        data_dir=data_dir,
        storage_dir=storage_dir,
        embedding_model=os.environ.get("EMBEDDING_MODEL") or DEFAULT_EMBEDDING_MODEL,
    )
