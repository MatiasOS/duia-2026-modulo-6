"""The tuning experiments over the labeled set: indexed text, k, evidence threshold and facets.

    python -m src.rag.sweep --out docs/rag_tuning/sweep.json

Both corpora are measured, on ``tune`` only; no LLM is called and ``storage/`` is not touched.
``data/full`` (what ``run.py`` installs) chooses and ``data/`` (the benchmark's seed) controls.
Each experiment states the rule it picks with, so a rerun reaches the same choice:

* **E1, indexed text.** Sheets: the variant with the highest nDCG@8 among those whose gain over
  the previous one has a 95% bootstrap interval above zero; otherwise the previous one. Guides:
  the lowest evidence cost at its best threshold, then the highest MRR.
* **E2, sheets per garment.** The smallest k that keeps viable@k at 98% of what searching
  everything reaches.
* **E3, guides per query, facet threshold and facet questions.** Pooled over both corpora,
  because only ``data/`` has parts no guide covers: most parts with a citable guide, then the
  most precise citations, then the fewest extra guides; among equals, the first of the grid,
  which lists the previous questions first.
* **E4, evidence threshold.** The lowest cost (a false "with evidence" weighs double); among
  equals, the middle of the widest run of thresholds.

``candidate`` puts the choices together and measures them against the previous retriever.
``applied_facets`` repeats E3 over what was finally applied. The number of sheets per garment
stays the agent's: see ``docs/RAG.md``.
"""
from __future__ import annotations

import argparse
import itertools
import json
import random
import statistics
import sys
from pathlib import Path
from typing import Optional, Sequence

from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import Embedder, SentenceTransformerEmbedder
from src.rag import tuning_set
from src.rag.evaluation import evidence_errors, ndcg_at_k, reciprocal_rank, viable_at_k
from src.rag.evidence import EVIDENCE_THRESHOLD
from src.rag.experiments import (
    PHRASINGS,
    agent_sheets_per_garment,
    evaluate_cost,
    evaluate_events,
    evaluate_facets,
    evaluate_guides,
    evaluate_sheets,
)
from src.rag.retriever import Retriever
from src.rag.variants import (
    APPLIED_GUIDES,
    GUIDE_VARIANTS,
    PREVIOUS_GUIDES,
    PREVIOUS_RETRIEVER,
    PREVIOUS_SETTINGS,
    PREVIOUS_SHEETS,
    SHEET_VARIANTS,
    CachedEmbedder,
    VectorIndex,
)

CUTOFFS = (3, 5, 8, 12, 16, 20, 24, 32, 40)
COMPARED_AT = 8
"""The cutoff the indexed texts are compared at."""
VIABLE_SHARE = 0.98
RESAMPLES = 5000
THRESHOLDS = tuple(t / 100 for t in range(30, 76))
FACET_THRESHOLDS = tuple(t / 100 for t in range(30, 71, 5))
GUIDES_PER_QUERY = (1, 2, 3, 5)
SEASON_QUESTIONS = (PREVIOUS_SETTINGS["season_question"], "ropa para {season}", "qué ponerse en {season}")
OWN_GARMENT_QUESTIONS = (PREVIOUS_SETTINGS["own_garment_question"], "qué va con {garment}",
                         "con qué combinar {garment}")
FACET_SETTINGS = ("guides_per_query", "facet_threshold", "season_question", "own_garment_question")
FACET_METRICS = ("cited", "cited_precision", "extra_guides")


def bootstrap_interval(differences: Sequence[float], resamples: int = RESAMPLES, seed: int = tuning_set.SEED) -> dict:
    """The mean of paired differences and its 95% percentile bootstrap interval."""
    draw = random.Random(seed)
    means = sorted(
        statistics.fmean(draw.choices(differences, k=len(differences))) for _ in range(resamples)
    )
    return {"mean": round(statistics.fmean(differences), 4),
            "low": round(means[int(0.025 * resamples)], 4),
            "high": round(means[int(0.975 * resamples) - 1], 4)}


def ranked_sheets(retriever: Retriever, requests: Sequence) -> list[tuple]:
    """``(request, phrasing, ids)`` with every sheet of the garment, closest first."""
    everything = retriever.index.count()
    return [
        (r, p, [c.id for c in retriever.search(r.queries[p], everything, kind="sheet", product_type=r.garment)])
        for r in requests
        for p in PHRASINGS
    ]


def per_cell(rows: Sequence[tuple]) -> dict[str, dict]:
    """Cell -> nDCG@8 and reciprocal rank averaged over its requests and their phrasings.

    Neither the phrasings of a request nor the requests of a cell (with a color and without)
    are independent, and the split is by cell: the cell is the unit resampled.
    """
    found: dict[str, dict] = {}
    for request, _, ids in rows:
        values = found.setdefault(request.cell, {"ndcg": [], "mrr": []})
        values["ndcg"].append(ndcg_at_k(ids, request.grades, COMPARED_AT))
        values["mrr"].append(reciprocal_rank(ids, request.relevant))
    return {key: {m: statistics.fmean(v) for m, v in values.items()} for key, values in found.items()}


def indexed_sheets(products, guides, requests, embedder) -> dict:
    """E1 for the sheets: every variant, compared with the previous one cell by cell."""
    report, scores = {}, {}
    for name in SHEET_VARIANTS:
        retriever = Retriever(VectorIndex(products, guides, embedder, sheets=name))
        scores[name] = per_cell(ranked_sheets(retriever, requests))
        report[name] = evaluate_sheets(retriever, requests, CUTOFFS)
    for name, result in report.items():
        result["gain"] = {
            metric: bootstrap_interval(
                [scores[name][k][metric] - scores[PREVIOUS_SHEETS][k][metric] for k in scores[name]]
            )
            for metric in ("ndcg", "mrr")
        }
    better = [n for n, r in report.items() if r["gain"]["ndcg"]["low"] > 0]
    chosen = max(better, key=lambda n: report[n]["all"]["at"][str(COMPARED_AT)]["ndcg"]["mean"], default=PREVIOUS_SHEETS)
    return {"variants": report, "chosen": chosen}


def best_threshold(scored: Sequence[tuple[float, bool]], thresholds: Sequence[float] = THRESHOLDS) -> dict:
    """E4: the cost along ``thresholds`` and the middle of the widest run with the lowest one."""
    curve = [{"threshold": t, **evidence_errors(scored, t)} for t in thresholds]
    lowest = min(point["cost"] for point in curve)
    runs = [
        [point["threshold"] for point in group]
        for is_lowest, group in itertools.groupby(curve, key=lambda point: point["cost"] == lowest)
        if is_lowest
    ]
    widest = max(runs, key=len)
    return {"threshold": widest[(len(widest) - 1) // 2], "cost": lowest, "from": widest[0], "to": widest[-1],
            "curve": curve}


def scored_events(retriever: Retriever, events: Sequence) -> list[tuple[float, bool]]:
    return [(retriever.search(e.text, 1, kind="guide")[0].score, e.covered) for e in events]


def indexed_guides(products, guides, queries, events, facets, embedder, sheets_per_garment) -> dict:
    """E1 for the guides, each variant with its own best threshold (E4)."""
    report = {}
    for name in GUIDE_VARIANTS:
        retriever = Retriever(VectorIndex(products, guides, embedder, guide_variant=name),
                              sheets_per_garment=sheets_per_garment, **PREVIOUS_RETRIEVER)
        previous = evidence_errors(scored_events(retriever, events), retriever.evidence_threshold)
        evidence = best_threshold(scored_events(retriever, events))
        found = evaluate_guides(retriever, queries)
        at_previous = evaluate_events(retriever, events)
        retriever.evidence_threshold = evidence["threshold"]
        at_best = evaluate_events(retriever, events)
        report[name] = {"guides": found, "evidence": evidence, "cost_at_previous": previous["cost"],
                        "events_at_previous": at_previous, "events_at_best": at_best,
                        "facets_at_best": evaluate_facets(retriever, facets)}
    chosen = min(report, key=lambda n: (report[n]["evidence"]["cost"], -report[n]["guides"]["mrr"]["mean"]))
    return {"variants": report, "chosen": chosen}


def sheets_per_garment(retriever: Retriever, requests: Sequence, share: float = VIABLE_SHARE) -> dict:
    """E2: viable@k for every k and the smallest k that reaches ``share`` of the best."""
    rows = ranked_sheets(retriever, requests)
    largest = max(len(ids) for _, _, ids in rows)
    curve = {
        k: statistics.fmean(v for v in (viable_at_k(ids, r.viable, k) for r, _, ids in rows) if v is not None)
        for k in range(1, largest + 1)
    }
    chosen = next(k for k, value in curve.items() if value >= share * curve[largest])
    return {"chosen": chosen, "viable": {str(k): round(v, 4) for k, v in curve.items()}}


def facet_grid(products, guides, facets, embedder, guide_variant, evidence_threshold, sheets,
               *, own_garments_in_query: bool) -> list[dict]:
    """E3 on one corpus: every combination of guides per query, facet threshold and questions."""
    index = VectorIndex(products, guides, embedder, guide_variant=guide_variant)
    results = []
    for values in itertools.product(GUIDES_PER_QUERY, FACET_THRESHOLDS, SEASON_QUESTIONS, OWN_GARMENT_QUESTIONS):
        settings = dict(zip(FACET_SETTINGS, values))
        retriever = Retriever(index, sheets_per_garment=sheets, evidence_threshold=evidence_threshold,
                              own_garments_in_query=own_garments_in_query, **settings)
        found = evaluate_facets(retriever, facets)
        results.append({**settings, **{k: found[k]["mean"] for k in FACET_METRICS}})
    return results


def pooled_facets(grids: Sequence[Sequence[dict]]) -> dict:
    """E3: the grids of both corpora averaged combination by combination, and the best one.

    A metric a corpus leaves undefined (the precision of a combination that cites nothing) is
    averaged over the other one, and stays undefined when both do.
    """
    def average(values: Sequence[Optional[float]]) -> Optional[float]:
        defined = [v for v in values if v is not None]
        return round(statistics.fmean(defined), 4) if defined else None

    pooled = []
    for rows in zip(*grids, strict=True):
        settings = {k: rows[0][k] for k in FACET_SETTINGS}
        pooled.append({**settings, **{k: average([r[k] for r in rows]) for k in FACET_METRICS}})
    order = lambda r: (-(r["cited"] or 0), -(r["cited_precision"] or 0), r["extra_guides"] or 0)  # noqa: E731
    ranked = sorted(pooled, key=order)
    ties = [r for r in ranked if order(r) == order(ranked[0])]
    previous = next(r for r in pooled if all(r[k] == v for k, v in previous_facet_settings().items()))
    return {"combinations": len(pooled), "best": ranked[0], "tied_with_best": ties, "previous": previous,
            "top": ranked[:15]}


def previous_facet_settings() -> dict:
    return {name: PREVIOUS_SETTINGS[name] for name in FACET_SETTINGS}


def applied_facets(full_dir: Path, seed_dir: Path, embedder: Embedder) -> dict:
    """E3 over the retriever as it was applied, on ``tune``.

    The grid of ``run_all`` stands on the proposed guide texts and threshold, which the holdout
    rejected. This one stands on what the app runs: the previous guide texts and evidence
    threshold, and a turn's query without the own garments. The facet settings stayed the
    previous ones, so in ``pooled`` they are ``previous``. Nothing is applied from here: the
    holdout of this round was read already.
    """
    grids = {}
    for name, folder in (("full", full_dir), ("seed", seed_dir)):
        products, guides = seed_data.load_products(folder), seed_data.load_guides(folder)
        facets = [f for f in tuning_set.facet_requests({g["id"] for g in guides}) if f.split == tuning_set.TUNE]
        grids[name] = facet_grid(products, guides, facets, embedder, APPLIED_GUIDES, EVIDENCE_THRESHOLD,
                                 agent_sheets_per_garment(len(products)), own_garments_in_query=False)
    pooled = pooled_facets(list(grids.values()))

    def row(grid: Sequence[dict], settings: dict) -> dict:
        return next(r for r in grid if all(r[k] == settings[k] for k in FACET_SETTINGS))

    return {"pooled": pooled,
            "by_corpus": {name: {"applied": row(grid, previous_facet_settings()), "best": row(grid, pooled["best"])}
                          for name, grid in grids.items()}}


def measure(data_dir: Path, embedder: Embedder, sheets: str, guide_variant: str, settings: dict,
            split: str = tuning_set.TUNE) -> dict:
    """Every block of ``experiments`` for one configuration of one corpus and split."""
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    ids = {g["id"] for g in guides}
    retriever = Retriever(VectorIndex(products, guides, embedder, sheets=sheets, guide_variant=guide_variant),
                          sheets_per_garment=agent_sheets_per_garment(len(products)), **settings)
    facets = [f for f in tuning_set.facet_requests(ids) if f.split == split]
    requests = [r for r in tuning_set.sheet_requests(products) if r.split == split]
    return {
        "sheets": evaluate_sheets(retriever, requests, CUTOFFS)["all"],
        "guides": evaluate_guides(retriever, [q for q in tuning_set.guide_queries(ids) if q.split == split]),
        "facets": evaluate_facets(retriever, facets),
        "events": evaluate_events(retriever, [e for e in tuning_set.event_phrases(ids) if e.split == split]),
        "cost": evaluate_cost(retriever, facets),
    }


def run(data_dir: Path, embedder: Optional[Embedder] = None, model: str = DEFAULT_EMBEDDING_MODEL) -> dict:
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    ids = {g["id"] for g in guides}
    embedder = CachedEmbedder(embedder or SentenceTransformerEmbedder(model))
    tune = tuning_set.TUNE
    requests = [r for r in tuning_set.sheet_requests(products) if r.split == tune]
    queries = [q for q in tuning_set.guide_queries(ids) if q.split == tune]
    events = [e for e in tuning_set.event_phrases(ids) if e.split == tune]
    facets = [f for f in tuning_set.facet_requests(ids) if f.split == tune]
    current_k = agent_sheets_per_garment(len(products))

    sheets = indexed_sheets(products, guides, requests, embedder)
    amounts = {}
    for name in dict.fromkeys((PREVIOUS_SHEETS, sheets["chosen"])):
        retriever = Retriever(VectorIndex(products, guides, embedder, sheets=name), **PREVIOUS_RETRIEVER)
        found = sheets_per_garment(retriever, requests)
        found["cost"] = {}
        for k in (found["chosen"], current_k):
            retriever.sheets_per_garment = k
            found["cost"][str(k)] = evaluate_cost(retriever, facets)
        amounts[name] = found
    guide_report = indexed_guides(products, guides, queries, events, facets, embedder, current_k)
    return {
        "config": {"data": data_dir.resolve().relative_to(ROOT).as_posix(), "split": tune, "seed": tuning_set.SEED,
                   "embedding_model": model, "current_sheets_per_garment": current_k,
                   "requests": len(requests), "guide_queries": len(queries), "events": len(events),
                   "facet_requests": len(facets)},
        "indexed_sheets": sheets,
        "sheets_per_garment": amounts,
        "indexed_guides": guide_report,
    }


def run_all(full_dir: Path = ROOT / "data" / "full", seed_dir: Path = ROOT / "data",
            embedder: Optional[Embedder] = None, model: str = DEFAULT_EMBEDDING_MODEL) -> dict:
    """E1 to E4 on both corpora and the candidate configuration against the previous one."""
    embedder = CachedEmbedder(embedder or SentenceTransformerEmbedder(model))
    corpora = {name: run(folder, embedder=embedder, model=model)
               for name, folder in (("full", full_dir), ("seed", seed_dir))}
    chosen_sheets = corpora["full"]["indexed_sheets"]["chosen"]
    guide_report = corpora["full"]["indexed_guides"]
    chosen_guides = guide_report["chosen"]
    threshold = guide_report["variants"][chosen_guides]["evidence"]["threshold"]
    grids = []
    for folder in (full_dir, seed_dir):
        products, guides = seed_data.load_products(folder), seed_data.load_guides(folder)
        facets = [f for f in tuning_set.facet_requests({g["id"] for g in guides}) if f.split == tuning_set.TUNE]
        grids.append(facet_grid(products, guides, facets, embedder, chosen_guides, threshold,
                                agent_sheets_per_garment(len(products)), own_garments_in_query=True))
    facets = pooled_facets(grids)
    candidate = {"sheets": chosen_sheets, "guides": chosen_guides,
                 "settings": {"evidence_threshold": threshold, **{k: facets["best"][k] for k in FACET_SETTINGS}}}
    candidate["measured"] = {
        name: {"previous": measure(folder, embedder, PREVIOUS_SHEETS, PREVIOUS_GUIDES, PREVIOUS_RETRIEVER),
               "candidate": measure(folder, embedder, chosen_sheets, chosen_guides,
                                    {**candidate["settings"], "own_garments_in_query": True})}
        for name, folder in (("full", full_dir), ("seed", seed_dir))
    }
    return {"corpora": corpora, "pooled_facets": facets, "candidate": candidate,
            "applied_facets": applied_facets(full_dir, seed_dir, embedder)}


def corpus_summary(report: dict) -> list[str]:
    sheets, guides = report["indexed_sheets"], report["indexed_guides"]
    lines = [f"{report['config']['data']} · split {report['config']['split']}", "E1 sheets (all phrasings)"]
    for name, r in sheets["variants"].items():
        at, gain = r["all"]["at"], r["gain"]["ndcg"]
        lines.append(
            f"  {name:28} MRR {r['all']['mrr']['mean']:.3f} nDCG@8 {at['8']['ndcg']['mean']:.3f} "
            f"(gain {gain['mean']:+.3f} [{gain['low']:+.3f}, {gain['high']:+.3f}]) "
            f"viable@8 {at['8']['viable']['mean']:.3f} | nDCG@8 by phrasing "
            + " ".join(f"{p} {r[p]['at']['8']['ndcg']['mean']:.3f}" for p in PHRASINGS)
        )
    lines.append(f"  chosen: {sheets['chosen']}")
    lines.append("E2 sheets per garment")
    for name, r in report["sheets_per_garment"].items():
        shown = " ".join(f"{k}:{r['viable'][str(k)]:.2f}" for k in CUTOFFS if str(k) in r["viable"])
        cost = " | ".join(f"k={k} {c['characters']['mean']:.0f} chars" for k, c in r["cost"].items())
        lines.append(f"  {name:28} chosen k={r['chosen']} · viable {shown} · {cost}")
    lines.append("E1 guides + E4 threshold")
    for name, r in guides["variants"].items():
        e, g, best = r["evidence"], r["guides"], r["events_at_best"]
        errors = " ".join(f"{k} fp {v['false_evidence']} fn {v['missed_evidence']} right {v['right_guide']['mean']}"
                          for k, v in best.items())
        lines.append(f"  {name:18} R@1 {g['recall@1']['mean']:.3f} MRR {g['mrr']['mean']:.3f} · cost before "
                     f"{r['cost_at_previous']:.0f}, best {e['cost']:.0f} at {e['threshold']} "
                     f"[{e['from']}-{e['to']}] · {errors} · facets cited {r['facets_at_best']['cited']['mean']}")
    lines.append(f"  chosen: {guides['chosen']}")
    return lines


def summary(report: dict) -> str:
    lines = [line for corpus in report["corpora"].values() for line in corpus_summary(corpus) + [""]]
    facets, candidate = report["pooled_facets"], report["candidate"]
    lines.append(f"E3 facets pooled ({facets['combinations']} combinations, {len(facets['tied_with_best'])} tied)")
    lines.append(f"  before  {facets['previous']}")
    lines.append(f"  best    {facets['best']}")
    applied = report["applied_facets"]
    lines.append(f"E3 over the applied retriever, not checked on holdout ({len(applied['pooled']['tied_with_best'])} tied)")
    lines.append(f"  applied {applied['pooled']['previous']}")
    lines.append(f"  best    {applied['pooled']['best']}")
    for name, rows in applied["by_corpus"].items():
        lines.append(f"  {name:4} " + " | ".join(
            f"{label} " + " ".join(f"{m} {row[m]}" for m in FACET_METRICS) for label, row in rows.items()))
    lines.append(f"candidate: sheets {candidate['sheets']}, guides {candidate['guides']}, {candidate['settings']}")
    for name, measured in candidate["measured"].items():
        for label, m in measured.items():
            at = m["sheets"]["at"]
            events = " ".join(f"{k} fp {v['false_evidence']} fn {v['missed_evidence']}" for k, v in m["events"].items())
            lines.append(
                f"  {name:4} {label:9} sheets MRR {m['sheets']['mrr']['mean']:.3f} nDCG@8 {at['8']['ndcg']['mean']:.3f} "
                f"viable@8 {at['8']['viable']['mean']:.3f} @40 {at['40']['viable']['mean']:.3f} · guides MRR "
                f"{m['guides']['mrr']['mean']:.3f} · facets cited {m['facets']['cited']['mean']} precision "
                f"{m['facets']['cited_precision']['mean']} extra {m['facets']['extra_guides']['mean']} · events {events} "
                f"· {m['cost']['sources']['mean']} sources")
    return "\n".join(lines)


def drop_event_rows(report: dict) -> None:
    """Keep the file readable: the per-event rows stay only in the candidate comparison."""
    for corpus in report["corpora"].values():
        for variant in corpus["indexed_guides"]["variants"].values():
            for key in ("events_at_previous", "events_at_best"):
                for errors in variant[key].values():
                    errors.pop("rows")


def main(argv: Optional[Sequence[str]] = None, embedder: Optional[Embedder] = None,
         model: str = DEFAULT_EMBEDDING_MODEL) -> None:
    parser = argparse.ArgumentParser(description="Run the tuning experiments on both corpora.")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    report = run_all(embedder=embedder, model=model)
    if args.out:
        out = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        drop_event_rows(report)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary(report))


if __name__ == "__main__":
    main()
