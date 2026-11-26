"""Evidence check: does the corpus cover the occasion the user asked about?

The index only retrieves (ADR-0007): every hit carries its cosine similarity and
deciding that the evidence is insufficient is left to the agent. The test is the
similarity between the *event alone* ("casamiento de noche") and its closest
guide. Searching with the whole request would not work: a request that mentions
"pantalón negro" scores high against the guide about black trousers even when
the event itself is not covered by any guide.

A guide that covers the event scores well above one that does not, but the gap is
measured on few queries (``docs/RAG.md``): the threshold is a calibrated constant,
not a law.
"""
from __future__ import annotations

from typing import Optional

EVIDENCE_THRESHOLD = 0.55
"""Cosine similarity of the event against its closest guide.

Calibrated with the queries in ``src/rag/sample_queries.py``; see docs/RAG.md for the
measurements.
"""


def has_evidence(event_score: Optional[float], threshold: float = EVIDENCE_THRESHOLD) -> bool:
    """True when the closest guide for the event is at least ``threshold`` similar.

    ``None`` means there was no event to check (the user has not said what it is),
    which is not evidence either.
    """
    return event_score is not None and event_score >= threshold
