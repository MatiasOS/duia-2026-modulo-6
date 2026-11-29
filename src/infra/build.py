"""Builds the storage from the seed: ``python3 -m src.infra.build``.

Loads ``data/`` into the SQLite stock base and indexes the product sheets and
the guides in Chroma. Both steps rebuild from scratch, so running it twice
gives the same result. Each step records its part in the storage manifest
(``src/infra/manifest.py``) once it is built.

``build_stock`` and ``build_index`` are the only way to build a part: the command,
the admin's catalog save (``OutfitAssistant.reload``) and the tests all use them,
so every storage says which data it came from.
"""
from __future__ import annotations

import argparse

from src.infra import manifest, seed_data, stock_db
from src.infra.config import Settings, load_settings
from src.infra.corpus_index import (
    CorpusIndex,
    EmbeddingModelMismatchError,
    IndexNotBuiltError,
    documents_from_seed,
)
from src.infra.validate import validate


def build_stock(settings: Settings) -> None:
    """Build the stock base from ``settings.data_dir`` and record it in the manifest.

    A build that raises records nothing: the previous base and its record stay as they were.
    """
    with manifest.recording(settings, "stock"):
        stock_db.build_stock_db(settings.stock_db_path, seed_data.load_products(settings.data_dir))


def build_index(settings: Settings, index: CorpusIndex) -> int:
    """Rebuild ``index`` from the sheets and guides of ``settings.data_dir``, record it, and return how many were indexed.

    The caller owns ``index`` (and its embedder) and closes it. A rebuild that raises records nothing.
    """
    with manifest.recording(settings, "index"):
        products = seed_data.load_products(settings.data_dir)
        guides = seed_data.load_guides(settings.data_dir)
        return index.rebuild(documents_from_seed(products, guides))


def storage_ready(settings: Settings) -> bool:
    """Whether the storage can serve the agent: a current stock base and an index with documents, built from ``DATA_DIR``.

    It counts the index instead of checking that its files exist, because a build that failed while
    embedding leaves the files behind with nothing indexed. The files and the manifest are checked
    before Chroma is opened, since opening creates them: asking about an empty folder leaves it empty.
    """
    if not (settings.stock_db_path.is_file() and stock_db.schema_is_current(settings.stock_db_path)):
        return False
    if not (settings.chroma_dir / "chroma.sqlite3").is_file():
        return False
    if manifest.differences(settings):
        return False
    index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
    try:
        index.count()
    except (IndexNotBuiltError, EmbeddingModelMismatchError):
        return False
    finally:
        index.close()
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the stock base and the RAG index from data/.")
    parser.add_argument("--stock-only", action="store_true", help="build only the SQLite stock base")
    parser.add_argument("--index-only", action="store_true", help="build only the Chroma index")
    args = parser.parse_args(argv)
    if args.stock_only and args.index_only:
        parser.error("--stock-only and --index-only exclude each other")

    settings = load_settings()
    report = validate(settings.data_dir)
    for warning in report.warnings:
        print(f"warning: {warning}")
    if not report.ok:
        for error in report.errors:
            print(f"error: {error}")
        print("data/ has errors: nothing was built (python -m src.infra.validate)")
        return 1

    if not args.index_only:
        build_stock(settings)
        with stock_db.StockDB(settings.stock_db_path) as base:
            print(f"stock base: {settings.stock_db_path} {base.describe()}")

    if not args.stock_only:
        index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
        try:
            indexed = build_index(settings, index)
        finally:
            index.close()
        print(f"rag index: {settings.chroma_dir} {indexed} documents, model {settings.embedding_model}")
    print(f"manifest: {settings.storage_dir / manifest.MANIFEST_NAME}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
