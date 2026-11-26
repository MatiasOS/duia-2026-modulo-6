"""RAG index (ChromaDB ``PersistentClient``) over the product sheets and the guides.

Pattern from ``RAG_Chroma_Colab.ipynb`` (Class 2): a multilingual
sentence-transformers model, normalized embeddings, a cosine collection and
``upsert`` by id. Two lessons from that notebook are enforced here:

* the cosine metric is declared every time the collection is opened (without it
  a reopened collection falls back to L2 and ``1 - distance`` is no longer the
  cosine similarity);
* the same model must index and query, so the collection records the model name
  and refuses to open with another one.

The index only retrieves. Deciding that the evidence is insufficient is the
agent's job, which is why the similarity score is returned with every hit.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

COLLECTION_NAME = "corpus"

Embedder = Callable[[list[str]], list[list[float]]]
"""Texts -> one embedding per text."""


class EmbeddingModelMismatchError(RuntimeError):
    """The index was built with a different embedding model: rebuild it."""


@dataclass(frozen=True)
class SourceDocument:
    id: str
    """Source id: SAC-0417, CAM-1102, GUIA-07."""
    kind: str
    """``"sheet"`` (product sheet) or ``"guide"`` (style guide)."""
    text: str
    metadata: dict
    """Only str / int / float / bool values (Chroma rejects None)."""


@dataclass(frozen=True)
class SearchHit:
    id: str
    kind: str
    text: str
    score: float
    """Cosine similarity (1 - distance); higher is closer."""


def documents_from_seed(products: list[dict], guides: list[dict]) -> list[SourceDocument]:
    """One document per product sheet (its description) and per guide (its text)."""
    documents = [
        SourceDocument(
            id=product["id"],
            kind="sheet",
            text=product["description"],
            metadata={
                "kind": "sheet",
                "type": product["type"],
                "season": product["season"],
                "fits_night_wedding": bool(product["fits_night_wedding"]),
                "color_name": product["color_name"],
            },
        )
        for product in products
    ]
    documents += [
        SourceDocument(id=guide["id"], kind="guide", text=guide["text"], metadata={"kind": "guide"})
        for guide in guides
    ]
    return documents


class SentenceTransformerEmbedder:
    """Loads the model on first use, so importing this module stays cheap."""

    def __init__(self, model_name: str) -> None:
        self.model_name = model_name
        self._model = None

    def __call__(self, texts: list[str]) -> list[list[float]]:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name, device="cpu")
        vectors = self._model.encode(texts, convert_to_numpy=True, normalize_embeddings=True)
        return vectors.tolist()


class CorpusIndex:
    def __init__(self, chroma_dir: Path, model_name: str, embedder: Optional[Embedder] = None) -> None:
        import chromadb

        self.model_name = model_name
        self._embed = embedder or SentenceTransformerEmbedder(model_name)
        self._client = chromadb.PersistentClient(
            path=str(chroma_dir), settings=chromadb.Settings(anonymized_telemetry=False)
        )

    def _collection_metadata(self) -> dict:
        return {"hnsw:space": "cosine", "embedding_model": self.model_name}

    def _open(self):
        collection = self._client.get_or_create_collection(
            COLLECTION_NAME, metadata=self._collection_metadata(), embedding_function=None
        )
        built_with = (collection.metadata or {}).get("embedding_model")
        if built_with != self.model_name:
            raise EmbeddingModelMismatchError(
                f"index built with {built_with!r}, configured model is {self.model_name!r}; rebuild the index"
            )
        return collection

    def rebuild(self, documents: list[SourceDocument]) -> int:
        """Drop the collection and index ``documents`` again. Returns how many were indexed.

        On the first build there is no collection to drop, which is not an error.
        """
        try:
            self._client.delete_collection(COLLECTION_NAME)
        except Exception:
            pass
        collection = self._open()
        if documents:
            collection.upsert(
                ids=[d.id for d in documents],
                documents=[d.text for d in documents],
                embeddings=self._embed([d.text for d in documents]),
                metadatas=[d.metadata for d in documents],
            )
        return collection.count()

    def count(self) -> int:
        return self._open().count()

    def close(self) -> None:
        """Release the store files (Windows will not delete them while they are open)."""
        self._client.close()

    def search(
        self,
        query: str,
        k: int = 5,
        kind: Optional[str] = None,
        product_type: Optional[str] = None,
    ) -> list[SearchHit]:
        """The ``k`` closest documents to ``query``.

        ``kind`` keeps only sheets or only guides; ``product_type`` (``"jacket"``,
        ``"shirt"``) keeps only the sheets of that garment. Both filters apply
        inside the vector search, not after it.
        """
        collection = self._open()
        filters = [{name: value} for name, value in (("kind", kind), ("type", product_type)) if value]
        result = collection.query(
            query_embeddings=self._embed([query]),
            n_results=min(k, max(collection.count(), 1)),
            where=(filters[0] if len(filters) == 1 else {"$and": filters}) if filters else None,
        )
        return [
            SearchHit(
                id=doc_id,
                kind=metadata["kind"],
                text=text,
                score=round(1.0 - distance, 4),
            )
            for doc_id, metadata, text, distance in zip(
                result["ids"][0], result["metadatas"][0], result["documents"][0], result["distances"][0]
            )
        ]
