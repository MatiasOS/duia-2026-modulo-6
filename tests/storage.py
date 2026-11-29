"""Storage for tests that start the assistant without the embedding model or the network."""
import shutil
from dataclasses import replace
from pathlib import Path

from src.infra.build import build_index, build_stock
from src.infra.config import ROOT, Settings, load_settings
from src.infra.corpus_index import CorpusIndex


def constant_embedding(texts: list[str]) -> list[list[float]]:
    """The same vector for every text: an index built with it needs no model."""
    return [[1.0, 0.0]] * len(texts)


def model_download_fails(texts: list[str]) -> list[list[float]]:
    """An embedder whose model cannot be downloaded: it fails the way Hugging Face does offline."""
    raise OSError("We couldn't connect to 'https://huggingface.co' to load this file")


def seed_copy(target: Path) -> Path:
    """A copy of the seed in ``data/`` (without ``data/full/``) at ``target``, for tests that write the data."""
    shutil.copytree(ROOT / "data", target, ignore=shutil.ignore_patterns("full"))
    return Path(target)


def offline_storage(folder: Path, data_dir: Path = ROOT / "data") -> Settings:
    """Settings whose storage is ``folder``: the stock base of ``data_dir`` and a RAG index built with a constant embedder.

    Both parts are recorded in the storage manifest, as a build records them. Starting ``OutfitAssistant``
    on it never loads the embedding model, as long as nothing searches the index.
    """
    settings = replace(load_settings(), data_dir=Path(data_dir), storage_dir=Path(folder))
    build_stock(settings)
    index = CorpusIndex(settings.chroma_dir, settings.embedding_model, embedder=constant_embedding)
    try:
        build_index(settings, index)
    finally:
        index.close()
    return settings


def failed_build_storage(folder: Path) -> Settings:
    """Settings whose storage is what a build leaves when the embedding model cannot be downloaded.

    The stock base is built and recorded in the manifest, and the Chroma files exist, but the index
    holds no documents and is not recorded.
    """
    settings = replace(load_settings(), data_dir=ROOT / "data", storage_dir=Path(folder))
    build_stock(settings)
    index = CorpusIndex(settings.chroma_dir, settings.embedding_model, embedder=model_download_fails)
    try:
        build_index(settings, index)
    except OSError:
        pass
    finally:
        index.close()
    return settings
