"""RAG index (ChromaDB ``PersistentClient``) over the product sheets and the guides.

Pattern from ``RAG_Chroma_Colab.ipynb`` (Class 2): a multilingual
sentence-transformers model, normalized embeddings, a cosine collection and
``upsert`` by id. A source can have several vectors (``representations.py``): the
collection holds one record per vector, and a search returns each source once,
scored by its closest one. Two lessons from that notebook are enforced here:

* the cosine metric and the model name are set when ``rebuild`` creates the
  collection, and Chroma keeps them on reopen (without the metric a collection
  falls back to L2 and ``1 - distance`` is no longer the cosine similarity);
* the same model must index and query, so the collection records the model name
  and refuses to open with another one.

Reading never creates: a missing or empty index, or one built with an older layout, raises
``IndexNotBuiltError``.

The index only retrieves. Deciding that the evidence is insufficient is the
agent's job, which is why the similarity score is returned with every hit.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from src.infra.representations import sheet_texts

COLLECTION_NAME = "corpus"
LAYOUT = "vectors-per-source"
"""Recorded in the collection: an index built before a source could have several vectors lacks it and is rebuilt."""

Embedder = Callable[[list[str]], list[list[float]]]
"""Texts -> one embedding per text."""


class EmbeddingModelMismatchError(RuntimeError):
    """The index was built with a different embedding model: rebuild it."""


class IndexNotBuiltError(RuntimeError):
    """The index is missing, empty (a build that was cut short) or of an older layout: build it."""


@dataclass(frozen=True)
class SourceDocument:
    id: str
    """Source id: SAC-0417, CAM-1102, GUIA-07."""
    kind: str
    """``"sheet"`` (product sheet) or ``"guide"`` (style guide)."""
    text: str
    metadata: dict
    """Only str / int / float / bool values (Chroma rejects None)."""
    vector_texts: tuple[str, ...] = ()
    """The texts that get a vector, when it is not just ``text``."""

    @property
    def embedded(self) -> tuple[str, ...]:
        return self.vector_texts or (self.text,)


@dataclass(frozen=True)
class SearchHit:
    id: str
    kind: str
    text: str
    score: float
    """Cosine similarity (1 - distance) of the source's closest vector; higher is closer."""


def documents_from_seed(products: list[dict], guides: list[dict]) -> list[SourceDocument]:
    """One document per product sheet (its description) and per guide (its text).

    A sheet is embedded as ``representations.sheet_texts``.
    """
    documents = [
        SourceDocument(
            id=product["id"],
            kind="sheet",
            text=product["description"],
            metadata={
                "kind": "sheet",
                "type": product["type"],
                "season": product["season"],
                "color_name": product["color_name"],
            },
            vector_texts=tuple(sheet_texts(product)),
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

        self.chroma_dir = chroma_dir
        self.model_name = model_name
        self._embed = embedder or SentenceTransformerEmbedder(model_name)
        self._client = chromadb.PersistentClient(
            path=str(chroma_dir), settings=chromadb.Settings(anonymized_telemetry=False)
        )

    def _collection_metadata(self) -> dict:
        return {"hnsw:space": "cosine", "embedding_model": self.model_name, "layout": LAYOUT}

    def _not_built(self, reason: str) -> IndexNotBuiltError:
        return IndexNotBuiltError(
            f"RAG index at {self.chroma_dir} is {reason}; build it with python -m src.infra.build "
            "(same DATA_DIR and STORAGE_DIR)"
        )

    def _open(self):
        from chromadb.errors import NotFoundError

        try:
            collection = self._client.get_collection(COLLECTION_NAME, embedding_function=None)
        except NotFoundError:
            raise self._not_built("missing: no collection") from None
        built_with = (collection.metadata or {}).get("embedding_model")
        if built_with != self.model_name:
            raise EmbeddingModelMismatchError(
                f"index built with {built_with!r}, configured model is {self.model_name!r}; rebuild the index"
            )
        if collection.count() == 0:
            raise self._not_built("empty")
        if collection.metadata.get("layout") != LAYOUT:
            raise self._not_built("outdated: built with an older layout")
        return collection

    def rebuild(self, documents: list[SourceDocument]) -> int:
        """Drop the collection and index ``documents`` again. Returns how many sources were stored.

        The embeddings are computed before anything is dropped, so a failure while
        embedding (the model download dies, say) leaves the previous index as it was.
        On the first build there is no collection to drop, which is not an error.
        """
        from chromadb.errors import NotFoundError

        records = [(d, n, text) for d in documents for n, text in enumerate(d.embedded)]
        embeddings = self._embed([text for _, _, text in records]) if records else []
        try:
            self._client.delete_collection(COLLECTION_NAME)
        except NotFoundError:
            pass
        collection = self._client.create_collection(
            COLLECTION_NAME, metadata=self._collection_metadata(), embedding_function=None
        )
        if records:
            collection.upsert(
                ids=[f"{d.id}#{n}" for d, n, _ in records],
                documents=[d.text for d, _, _ in records],
                embeddings=embeddings,
                metadatas=[{**d.metadata, "source": d.id} for d, _, _ in records],
            )
        return self.count() if records else 0

    def count(self) -> int:
        """How many sources are stored: counted from the records, a source once however many vectors it has."""
        stored = self._open().get(include=["metadatas"])["metadatas"]
        return len({metadata["source"] for metadata in stored})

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
        """The ``k`` closest sources to ``query``.

        ``kind`` keeps only sheets or only guides; ``product_type`` (``"jacket"``,
        ``"shirt"``) keeps only the sheets of that garment. Both filters apply
        inside the vector search, not after it.

        Every matching vector is asked for: products with the same attributes get identical
        lines and tie, and a cut among tied records would depend on how the index was built.
        Ties are ordered by id, so the same data always answers the same.
        """
        collection = self._open()
        filters = [{name: value} for name, value in (("kind", kind), ("type", product_type)) if value]
        result = collection.query(
            query_embeddings=self._embed([query]),
            n_results=collection.count(),
            where=(filters[0] if len(filters) == 1 else {"$and": filters}) if filters else None,
        )
        hits: dict[str, SearchHit] = {}
        closest_first = sorted(
            zip(result["distances"][0], (m["source"] for m in result["metadatas"][0]), result["metadatas"][0],
                result["documents"][0]),
            key=lambda record: record[:2],
        )
        for distance, source, metadata, text in closest_first:
            if source not in hits:
                hits[source] = SearchHit(id=source, kind=metadata["kind"], text=text, score=round(1.0 - distance, 4))
        return list(hits.values())[:k]
