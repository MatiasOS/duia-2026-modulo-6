"""Storage for tests that start the assistant without the embedding model or the network."""
from dataclasses import replace
from pathlib import Path

from src.infra import seed_data
from src.infra.config import ROOT, Settings, load_settings
from src.infra.corpus_index import CorpusIndex, documents_from_seed
from src.infra.stock_db import build_stock_db


def constant_embedding(texts: list[str]) -> list[list[float]]:
    """The same vector for every text: an index built with it needs no model."""
    return [[1.0, 0.0]] * len(texts)


def model_download_fails(texts: list[str]) -> list[list[float]]:
    """An embedder whose model cannot be downloaded: it fails the way Hugging Face does offline."""
    raise OSError("We couldn't connect to 'https://huggingface.co' to load this file")


def offline_storage(folder: Path) -> Settings:
    """Settings whose storage is ``folder``: the seed's stock base and a RAG index built with a constant embedder.

    Starting ``OutfitAssistant`` on it never loads the embedding model, as long as nothing searches the index.
    """
    settings = replace(load_settings(), data_dir=ROOT / "data", storage_dir=Path(folder))
    products, guides = seed_data.load_products(settings.data_dir), seed_data.load_guides(settings.data_dir)
    build_stock_db(settings.stock_db_path, products)
    index = CorpusIndex(settings.chroma_dir, settings.embedding_model, embedder=constant_embedding)
    try:
        index.rebuild(documents_from_seed(products, guides))
    finally:
        index.close()
    return settings


def failed_build_storage(folder: Path) -> Settings:
    """Settings whose storage is what a build leaves when the embedding model cannot be downloaded.

    The stock base is built and the Chroma files exist, but the index holds no documents.
    """
    settings = replace(load_settings(), data_dir=ROOT / "data", storage_dir=Path(folder))
    products, guides = seed_data.load_products(settings.data_dir), seed_data.load_guides(settings.data_dir)
    build_stock_db(settings.stock_db_path, products)
    index = CorpusIndex(settings.chroma_dir, settings.embedding_model, embedder=model_download_fails)
    try:
        index.rebuild(documents_from_seed(products, guides))
    except OSError:
        pass
    finally:
        index.close()
    return settings
