"""Measures the retriever over the labeled set of ``tuning_set.py``.

    python -m src.rag.experiments --data data/full --out docs/rag_tuning/applied_full.json
    python -m src.rag.experiments --data data/full --config previous --out docs/rag_tuning/baseline_full.json

It builds its own temporary index, so ``storage/`` is never touched, and it calls no LLM.
``--config applied`` (the default) measures the application's index and retriever;
``previous``, the ones from before the tuning (``variants.PREVIOUS_RETRIEVER``). Either way
with the number of sheets per garment the agent would use for that catalog. ``--split tune``
(the default) is what parameters are chosen on; ``holdout`` is meant to be read once.
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
from dataclasses import replace
from pathlib import Path
from typing import Optional, Sequence

from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import CorpusIndex, Embedder, SentenceTransformerEmbedder, documents_from_seed
from src.rag import tuning_set
from src.rag.evaluation import evidence_errors, ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank, viable_at_k
from src.rag.retriever import SHEETS_PER_GARMENT, Retriever
from src.rag.variants import PREVIOUS_RETRIEVER

CONFIGURATIONS = ("applied", "previous")

CUTOFFS = (3, 5, 8, 12, 20, 40)
"""The numbers of sheets the metrics are cut at."""
PHRASINGS = ("agent", "ask", "casual")


def agent_sheets_per_garment(products: int) -> int:
    """What the agent asks per garment for a catalog of ``products``.

    The rule of ``OutfitAssistant.load`` (``src/agent/assistant.py``) when the admin page does
    not set the number: about a fifth of the catalog, never below ``SHEETS_PER_GARMENT``.
    """
    return max(SHEETS_PER_GARMENT, -(-products // 5))


def mean(values: Sequence[Optional[float]]) -> dict:
    """Mean of the defined values and how many there were."""
    defined = [v for v in values if v is not None]
    return {"mean": round(statistics.fmean(defined), 4) if defined else None, "n": len(defined)}


def evaluate_sheets(retriever: Retriever, requests: Sequence, cutoffs: Sequence[int] = CUTOFFS) -> dict:
    """Ranking metrics of the sheet search, per phrasing and over all of them."""
    everything = retriever.index.count()
    ranked = {
        phrasing: [
            (r, [c.id for c in retriever.search(r.queries[phrasing], everything, kind="sheet", product_type=r.garment)])
            for r in requests
        ]
        for phrasing in PHRASINGS
    }
    ranked["all"] = [row for phrasing in PHRASINGS for row in ranked[phrasing]]
    return {
        name: {
            "queries": len(rows),
            "mrr": mean([reciprocal_rank(ids, r.relevant) for r, ids in rows]),
            "at": {
                str(k): {
                    "precision": mean([precision_at_k(ids, r.relevant, min(k, len(ids))) for r, ids in rows]),
                    "recall": mean([recall_at_k(ids, r.relevant, k) for r, ids in rows]),
                    "ndcg": mean([ndcg_at_k(ids, r.grades, k) for r, ids in rows]),
                    "viable": mean([viable_at_k(ids, r.viable, k) for r, ids in rows]),
                    "chance_precision": mean([len(r.relevant) / len(ids) for r, ids in rows]),
                }
                for k in cutoffs
            },
        }
        for name, rows in ranked.items()
    }


def evaluate_guides(retriever: Retriever, queries: Sequence) -> dict:
    """Recall@1, Recall@3 and MRR of the guide search."""
    ranked = [([c.id for c in retriever.search(q.query, retriever.index.count(), kind="guide")], {q.guide_id})
              for q in queries]
    return {
        "queries": len(ranked),
        "recall@1": mean([recall_at_k(ids, gold, 1) for ids, gold in ranked]),
        "recall@3": mean([recall_at_k(ids, gold, 3) for ids, gold in ranked]),
        "mrr": mean([reciprocal_rank(ids, gold) for ids, gold in ranked]),
    }


def evaluate_facets(retriever: Retriever, requests: Sequence) -> dict:
    """Which parts of a whole request get a guide that justifies them.

    ``retrieved`` looks at every guide of the turn; ``cited`` only at the facet guides, which
    are the ones the answer can cite. ``cited_precision`` is the share of those that justify
    some part. ``extra`` counts the guides of the turn that justify no part.
    """
    retrieved, cited, precision, extra = [], [], [], []
    for request in requests:
        found = retriever.retrieve(request.context, request.event_text, list(request.own))
        guides = {g.id for g in found.guides}
        grounding = {g.id for g in found.grounding_guides}
        retrieved += [float(bool(guides & set(part))) for part in request.required]
        cited += [float(bool(grounding & set(part))) for part in request.required]
        justifying = {g for part in request.required for g in part}
        precision.append(len(grounding & justifying) / len(grounding) if grounding else None)
        extra.append(len(guides - justifying))
    return {"requests": len(requests), "retrieved": mean(retrieved), "cited": mean(cited),
            "cited_precision": mean(precision), "extra_guides": mean(extra)}


def evaluate_events(retriever: Retriever, events: Sequence) -> dict:
    """The errors of the evidence check at the current threshold, clear and borderline apart.

    ``right_guide`` is the share of covered events whose closest guide is one that covers them.
    """
    report = {}
    for name, borderline in (("clear", False), ("borderline", True)):
        rows = []
        for event in (e for e in events if e.borderline == borderline):
            top = retriever.search(event.text, 1, kind="guide")[0]
            rows.append({"event": event.text, "covered": event.covered, "score": top.score, "guide": top.id,
                         "right_guide": top.id in event.expected if event.covered else None})
        errors = evidence_errors([(r["score"], r["covered"]) for r in rows], retriever.evidence_threshold)
        errors["accuracy"] = round(errors["accuracy"], 4)
        errors["right_guide"] = mean([None if r["right_guide"] is None else float(r["right_guide"]) for r in rows])
        errors["rows"] = rows
        report[name] = errors
    return report


def evaluate_cost(retriever: Retriever, requests: Sequence) -> dict:
    """What a turn retrieves: sources, characters of their texts and milliseconds."""
    sources, characters, elapsed = [], [], []
    for request in requests:
        started = time.perf_counter()
        found = retriever.retrieve(request.context, request.event_text, list(request.own))
        elapsed.append((time.perf_counter() - started) * 1000)
        sources.append(len(found.contexts))
        characters.append(sum(len(c.text) for c in found.contexts))
    return {"sources": mean(sources), "characters": mean(characters),
            "milliseconds_p50": round(statistics.median(elapsed), 1) if elapsed else None}


def run(data_dir: Path, split: str = tuning_set.TUNE, model: str = DEFAULT_EMBEDDING_MODEL,
        embedder: Optional[Embedder] = None, configuration: str = "applied") -> dict:
    """The report of one corpus and one split, with the applied or the previous configuration."""
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    guide_ids = {g["id"] for g in guides}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        index = CorpusIndex(Path(tmp) / "chroma", model, embedder=embedder or SentenceTransformerEmbedder(model))
        try:
            documents = documents_from_seed(products, guides)
            settings = {}
            if configuration == "previous":
                documents = [replace(d, vector_texts=()) for d in documents]
                settings = PREVIOUS_RETRIEVER
            index.rebuild(documents)
            retriever = Retriever(index, sheets_per_garment=agent_sheets_per_garment(len(products)), **settings)
            requests = [r for r in tuning_set.sheet_requests(products) if r.split == split]
            facets = [r for r in tuning_set.facet_requests(guide_ids) if r.split == split]
            return {
                "config": {
                    "data": data_dir.resolve().relative_to(ROOT).as_posix(),
                    "configuration": configuration,
                    "split": split,
                    "seed": tuning_set.SEED,
                    "embedding_model": model,
                    "products": len(products),
                    "guides": len(guides),
                    "sheets_per_garment": retriever.sheets_per_garment,
                    "guides_per_query": retriever.guides_per_query,
                    "evidence_threshold": retriever.evidence_threshold,
                    "facet_threshold": retriever.facet_threshold,
                    "own_garments_in_query": retriever.own_garments_in_query,
                },
                "sheets": evaluate_sheets(retriever, requests),
                "guides": evaluate_guides(retriever, [q for q in tuning_set.guide_queries(guide_ids) if q.split == split]),
                "facets": evaluate_facets(retriever, facets),
                "events": evaluate_events(retriever, [e for e in tuning_set.event_phrases(guide_ids) if e.split == split]),
                "cost": evaluate_cost(retriever, facets),
            }
        finally:
            index.close()


def summary(report: dict) -> str:
    """The headline numbers of a report, for the console."""
    config, sheets = report["config"], report["sheets"]["all"]
    lines = [
        f"{config['data']} · split {config['split']} · {config['products']} products, {config['guides']} guides "
        f"· sheets_per_garment {config['sheets_per_garment']}",
        f"sheets ({sheets['queries']} queries): MRR {sheets['mrr']['mean']}",
        "  k  precision  chance  recall  nDCG   viable",
    ]
    for k, row in sheets["at"].items():
        lines.append(f"  {k:>2}  {row['precision']['mean']:>9}  {row['chance_precision']['mean']:>6}"
                     f"  {row['recall']['mean']:>6}  {row['ndcg']['mean']:>5}  {row['viable']['mean']}")
    guides, facets, events = report["guides"], report["facets"], report["events"]
    lines.append(f"guides ({guides['queries']}): recall@1 {guides['recall@1']['mean']} "
                 f"recall@3 {guides['recall@3']['mean']} MRR {guides['mrr']['mean']}")
    lines.append(f"facets ({facets['requests']}): retrieved {facets['retrieved']['mean']} "
                 f"cited {facets['cited']['mean']} cited precision {facets['cited_precision']['mean']} "
                 f"extra {facets['extra_guides']['mean']}")
    for name, errors in events.items():
        lines.append(f"events {name} ({errors['events']}): false evidence {errors['false_evidence']} "
                     f"missed {errors['missed_evidence']} right guide {errors['right_guide']['mean']}")
    cost = report["cost"]
    lines.append(f"cost per turn: {cost['sources']['mean']} sources, {cost['characters']['mean']} characters, "
                 f"{cost['milliseconds_p50']} ms")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None, model: str = DEFAULT_EMBEDDING_MODEL,
         embedder: Optional[Embedder] = None) -> None:
    parser = argparse.ArgumentParser(description="Measure the retriever over the tuning set.")
    parser.add_argument("--data", default="data/full", help="data folder, relative to the repository root")
    parser.add_argument("--split", choices=(tuning_set.TUNE, tuning_set.HOLDOUT), default=tuning_set.TUNE)
    parser.add_argument("--config", choices=CONFIGURATIONS, default="applied")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    report = run(ROOT / args.data, args.split, model=model, embedder=embedder, configuration=args.config)
    if args.out:
        out = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary(report))


if __name__ == "__main__":
    main()
