"""Reads the holdout, once, to accept or reject each change the tuning proposed.

    python -m src.rag.holdout --out docs/rag_tuning/holdout.json

The rule, written before the holdout was read: a change is applied only if, on the holdout and
in both corpora, the measures it was chosen by are not worse than before.

* ``indexed_sheets`` (E1): nDCG@8 over the single-garment requests.
* ``guides_and_threshold`` (E1, E4): guide MRR not lower and evidence cost not higher.
* ``facets`` (E3), over the proposed guides and threshold: parts with a citable guide and
  citation precision, neither lower.
* ``query_without_own`` (E6): nDCG@8 of the whole-outfit requests and of the compatibility
  requests, neither lower.

A measure a corpus has no holdout request for does not count there. The holdout is small
(a few requests in ``data/``): this check rejects a change that does harm, it does not prove
the gain.

The first round's reading is ``docs/rag_tuning/holdout.json``, taken with an earlier partition
(``docs/RAG.md``, "Cómo repetirlo"). A new round has to add items to hold out before it runs
this: the current ones have been read.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Optional, Sequence

from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import Embedder, SentenceTransformerEmbedder
from src.rag import sweep, sweep_search, tuning_set
from src.rag.experiments import evaluate_facets
from src.rag.retriever import Retriever
from src.rag.variants import (
    PREVIOUS_GUIDES,
    PREVIOUS_RETRIEVER,
    PREVIOUS_SETTINGS,
    PREVIOUS_SHEETS,
    CachedEmbedder,
    VectorIndex,
)

CHECKS = {
    "indexed_sheets": (("sheets_ndcg@8", True),),
    "guides_and_threshold": (("guides_mrr", True), ("evidence_cost", False)),
    "facets": (("facets_cited", True), ("facets_cited_precision", True)),
    "query_without_own": (("outfit_ndcg@8", True), ("compatibility_ndcg@8", True)),
}
"""Change -> ``(measure, higher is better)``."""
TOLERANCE = 1e-9


def _full(settings: dict, own: bool) -> dict:
    return {**settings, "own_garments_in_query": own}


def components(data_dir: Path, embedder: Embedder) -> dict:
    """Change -> measure -> ``(before, after)`` on the holdout of one corpus."""
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    ids = {g["id"] for g in guides}
    held = tuning_set.HOLDOUT
    proposed = sweep_search.PROPOSED_SETTINGS
    requests = [r for r in tuning_set.sheet_requests(products) if r.split == held]
    proposal = (sweep_search.PROPOSED_SHEETS, sweep_search.PROPOSED_GUIDES, _full(proposed, True))
    before = sweep.measure(data_dir, embedder, PREVIOUS_SHEETS, PREVIOUS_GUIDES, PREVIOUS_RETRIEVER, held)
    after = sweep.measure(data_dir, embedder, *proposal, split=held)

    facets = [f for f in tuning_set.facet_requests(ids) if f.split == held]
    index = VectorIndex(products, guides, embedder, sheets=sweep_search.PROPOSED_SHEETS,
                        guide_variant=sweep_search.PROPOSED_GUIDES)
    old_facets = {k: PREVIOUS_SETTINGS[k] for k in sweep.FACET_SETTINGS}
    new_facets = {k: proposed[k] for k in sweep.FACET_SETTINGS}
    cited = [
        evaluate_facets(Retriever(index, evidence_threshold=proposed["evidence_threshold"],
                                  own_garments_in_query=True, **settings), facets)
        for settings in (old_facets, new_facets)
    ]
    outfit = sweep_search.query_variants(products, guides, requests, embedder, "proposed")["variants"]
    matched = [r for r in requests if r.garment in sweep_search.COMBINATIONS and r.color is None
               and sweep_search.combination(r, products)[0].relevant]
    compatible = sweep_search.compatibility(products, guides, matched, embedder, "proposed") if matched else None

    def cost(measured: dict) -> float:
        return sum(errors["cost"] for errors in measured["events"].values())

    def pair(found: Optional[dict], key: str) -> tuple:
        if found is None:
            return (None, None)
        return (found["turn"][key]["mean"], found["turn_without_own"][key]["mean"])

    return {
        "counts": {"sheet_requests": len(requests), "guide_queries": before["guides"]["queries"],
                   "facet_requests": len(facets), "events": sum(e["events"] for e in before["events"].values()),
                   "compatibility_requests": len(matched)},
        "changes": {
            "indexed_sheets": {"sheets_ndcg@8": (before["sheets"]["at"]["8"]["ndcg"]["mean"],
                                                 after["sheets"]["at"]["8"]["ndcg"]["mean"])},
            "guides_and_threshold": {
                "guides_mrr": (before["guides"]["mrr"]["mean"], after["guides"]["mrr"]["mean"]),
                "evidence_cost": (cost(before), cost(after)),
            },
            "facets": {
                "facets_cited": (cited[0]["cited"]["mean"], cited[1]["cited"]["mean"]),
                "facets_cited_precision": (cited[0]["cited_precision"]["mean"], cited[1]["cited_precision"]["mean"]),
            },
            "query_without_own": {"outfit_ndcg@8": pair(outfit, "ndcg@8"),
                                  "compatibility_ndcg@8": pair(compatible, "ndcg@8")},
        },
        "previous": before,
        "proposal": after,
    }


def verdict(corpora: dict) -> dict:
    """Change -> whether it passes, and the measures that failed."""
    result = {}
    for change, checks in CHECKS.items():
        failed = []
        for corpus, found in corpora.items():
            for measure, higher in checks:
                before, after = found["changes"][change][measure]
                if before is None or after is None:
                    continue
                worse = after < before - TOLERANCE if higher else after > before + TOLERANCE
                if worse:
                    failed.append(f"{corpus} {measure}: {before} -> {after}")
        result[change] = {"passes": not failed, "failed": failed}
    return result


def run(full_dir: Path = ROOT / "data" / "full", seed_dir: Path = ROOT / "data",
        embedder: Optional[Embedder] = None, model: str = DEFAULT_EMBEDDING_MODEL) -> dict:
    embedder = CachedEmbedder(embedder or SentenceTransformerEmbedder(model))
    corpora = {name: components(folder, embedder) for name, folder in (("full", full_dir), ("seed", seed_dir))}
    return {"config": {"split": tuning_set.HOLDOUT, "seed": tuning_set.SEED, "embedding_model": model},
            "corpora": corpora, "verdict": verdict(corpora)}


def summary(report: dict) -> str:
    lines = []
    for corpus, found in report["corpora"].items():
        lines.append(f"{corpus}: {found['counts']}")
        for change, measures in found["changes"].items():
            shown = " · ".join(f"{m} {b} -> {a}" for m, (b, a) in measures.items())
            lines.append(f"  {change:22} {shown}")
        for label in ("previous", "proposal"):
            m = found[label]
            at = m["sheets"]["at"]
            events = " ".join(f"{k} fp {v['false_evidence']} fn {v['missed_evidence']}" for k, v in m["events"].items())
            lines.append(
                f"  {label:8} sheets MRR {m['sheets']['mrr']['mean']} nDCG@8 {at['8']['ndcg']['mean']} "
                f"viable@8 {at['8']['viable']['mean']} @40 {at['40']['viable']['mean']} · guides R@1 "
                f"{m['guides']['recall@1']['mean']} MRR {m['guides']['mrr']['mean']} · facets cited "
                f"{m['facets']['cited']['mean']} precision {m['facets']['cited_precision']['mean']} · events {events}")
    for change, found in report["verdict"].items():
        lines.append(f"{change:22} {'passes' if found['passes'] else 'FAILS ' + '; '.join(found['failed'])}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None, embedder: Optional[Embedder] = None,
         model: str = DEFAULT_EMBEDDING_MODEL) -> None:
    parser = argparse.ArgumentParser(description="Check the proposal of the tuning on the holdout.")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    report = run(embedder=embedder, model=model)
    if args.out:
        out = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        sweep_rows_removed(report)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary(report))


def sweep_rows_removed(report: dict) -> None:
    """The per-event rows are not kept: the holdout is not for diagnosing individual phrases."""
    for found in report["corpora"].values():
        for label in ("previous", "proposal"):
            for errors in found[label]["events"].values():
                errors.pop("rows", None)


if __name__ == "__main__":
    main()
