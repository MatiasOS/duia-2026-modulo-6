"""Storage layer: the structured stock base (SQLite) and the RAG index (Chroma).

The layer reads only ``data/`` (the shared seed). It never reads the evaluation's
ground truth (AGENTS.md, hard rule 2).
"""
