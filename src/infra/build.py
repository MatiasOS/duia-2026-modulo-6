"""Builds the storage from the seed: ``python3 -m src.infra.build``.

Loads ``data/`` into the SQLite stock base and indexes the product sheets and
the guides in Chroma. Both steps rebuild from scratch, so running it twice
gives the same result.
"""
from __future__ import annotations

import argparse

from src.infra import seed_data
from src.infra.config import Settings, load_settings
from src.infra.corpus_index import (
    CorpusIndex,
    EmbeddingModelMismatchError,
    IndexNotBuiltError,
    documents_from_seed,
)
from src.infra.stock_db import StockDB, build_stock_db, schema_is_current
from src.infra.validate import validate


def storage_ready(settings: Settings) -> bool:
    """Whether the storage can serve the agent: a current stock base and an index with documents.

    It counts the index instead of checking that its files exist, because a build that failed while
    embedding leaves the files behind with nothing indexed. The files are checked before Chroma is
    opened, since opening creates them: asking about an empty folder leaves it empty.
    """
    if not (settings.stock_db_path.is_file() and schema_is_current(settings.stock_db_path)):
        return False
    if not (settings.chroma_dir / "chroma.sqlite3").is_file():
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
    products = seed_data.load_products(settings.data_dir)
    guides = seed_data.load_guides(settings.data_dir)

    if not args.index_only:
        build_stock_db(settings.stock_db_path, products)
        with StockDB(settings.stock_db_path) as stock_db:
            print(f"stock base: {settings.stock_db_path} {stock_db.describe()}")

    if not args.stock_only:
        index = CorpusIndex(settings.chroma_dir, settings.embedding_model)
        indexed = index.rebuild(documents_from_seed(products, guides))
        print(f"rag index: {settings.chroma_dir} {indexed} documents, model {settings.embedding_model}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
