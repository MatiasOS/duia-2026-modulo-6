"""The experiments on how to search: hybrid search (E5) and the construction of the query (E6).

    python -m src.rag.sweep_search --out docs/rag_tuning/sweep_search.json

Both corpora, on ``tune`` only, without an LLM. They start from the indexed texts and settings
that ``sweep.py`` proposed, and repeat the measure over the previous texts to tell what each
change would give on its own.

Two things can change in a search, and the contract tells them apart (invariant 8,
``Context.score`` is the similarity with ``retrieval_query``):

* **selection**: which sources enter the ``k``. Fusion and queries of their own can change it;
  the turn still orders what entered by similarity with its query;
* **the turn's query** itself, which changes the order too.

Rules, the same for a rerun: a lexical weight is adopted only if its recall@12 gains over the
vector search with a 95% bootstrap interval above zero; a query variant, only if it so gains
recall@12 (selection) or nDCG@8 (turn's query) over the query the agent sends. Among those
that pass, the highest recall@12; for the guides, the highest MRR.

The labels of the single-garment requests do not look at what the user already owns, so they
cannot tell what a query loses by leaving it out. ``compatibility`` (E6, second part) grades
that: with the user's black trousers or black jacket, the colors the style guides recommend
(GUIA-12, GUIA-21) get a grade more. A variant that drops the own garments is acceptable only
if its mean nDCG@8 there is not below the agent's query.
"""
from __future__ import annotations

import argparse
import json
import random
import statistics
import sys
from dataclasses import replace
from pathlib import Path
from typing import Callable, Optional, Sequence

from eval.contract import RequestContext
from src.infra import seed_data
from src.infra.config import DEFAULT_EMBEDDING_MODEL, ROOT
from src.infra.corpus_index import Embedder, SentenceTransformerEmbedder
from src.rag import tuning_set
from src.rag.evaluation import evidence_errors, ndcg_at_k, recall_at_k, reciprocal_rank, viable_at_k
from src.rag.experiments import PHRASINGS, agent_sheets_per_garment, evaluate_facets, evaluate_guides, mean
from src.rag.hybrid import HybridIndex, fuse
from src.rag.retriever import SEASON_WORD, Retriever, build_query
from src.rag.sweep import bootstrap_interval
from src.rag.variants import (
    GARMENT_NAME,
    OCCASION_NAMES,
    PREVIOUS_GUIDES,
    PREVIOUS_SETTINGS,
    PREVIOUS_SHEETS,
    CachedEmbedder,
    VectorIndex,
    attribute_line,
)

PROPOSED_SHEETS = "description_and_occasions"
PROPOSED_GUIDES = "text_and_heading"
PROPOSED_SETTINGS = {
    "evidence_threshold": 0.7,
    "guides_per_query": 1,
    "facet_threshold": 0.6,
    "season_question": PREVIOUS_SETTINGS["season_question"],
    "own_garment_question": "qué va con {garment}",
}
"""What ``sweep.py`` chose (``docs/rag_tuning/sweep.json``; a test compares them)."""

BASES = {"previous": (PREVIOUS_SHEETS, PREVIOUS_GUIDES, PREVIOUS_SETTINGS["evidence_threshold"]),
         "proposed": (PROPOSED_SHEETS, PROPOSED_GUIDES, PROPOSED_SETTINGS["evidence_threshold"])}
LEXICAL_WEIGHTS = (0.0, 0.1, 0.2, 0.3, 0.5, 0.7, 1.0)
NARROW, AGENT_K = 12, 40
"""The cutoff where the proposed texts still miss, and what the agent asks per garment."""
MEASURES = ("recall@12", "viable@12", "recall@40", "viable@40", "ndcg@8_fused", "ndcg@8", "mrr")
"""What ``measures`` returns."""

TURN_QUERIES = ("turn", "turn_without_own")
"""Variants of the turn's query: they change the order too."""
SELECTIONS = ("per_garment", "per_garment_without_own", "expansion")
"""Variants that only change which sheets enter."""
QUERY_VARIANTS = TURN_QUERIES + SELECTIONS
COMBINATIONS = {
    "jacket": ("trousers", "pantalón negro de vestir", ("azul", "gris", "verde")),
    "shirt": ("jacket", "saco negro", ("blanco", "celeste")),
}
"""Searched garment -> (own garment, its description, the colors the guides recommend with it):
GUIA-12 for black trousers, GUIA-21 for a black jacket."""
DROPPING_OWN = ("turn_without_own", "per_garment_without_own")
OWN_DESCRIPTIONS = {
    "jacket": "saco beige",
    "shirt": "camisa celeste",
    "trousers": "pantalón gris carbón",
    "shoes": "zapatos Derby marrones",
}


def outfit_queries(request, products: Sequence[dict], seed: int = tuning_set.SEED) -> dict[str, str]:
    """The queries of ``request`` asked as part of a whole outfit.

    The user also wants a second garment and already has a third one, which is how the agent's
    query looks in a real turn: it names them all, whatever garment is being searched. The
    other garment and the own one are drawn with a generator seeded by the request. The labels
    of the request do not change.
    """
    draw = random.Random(f"{seed}|outfit|{request.key}")
    other = draw.choice(sorted({p["type"] for p in products} - {request.garment}))
    own = draw.choice(sorted(set(OWN_DESCRIPTIONS) - {request.garment, other}))
    size = draw.choice(sorted({s for p in products if p["type"] == other for s in p["stock"]}))
    night = request.occasion == "night_wedding"
    event_text = "" if night else tuning_set.OCCASION_TEXT[request.occasion][1]

    def query(garments: dict, owned: bool) -> str:
        context = RequestContext(event="night_wedding" if night else "other", season=request.season,
                                 sizes=garments, color=request.color, own_garments=[own] if owned else [])
        return build_query(context, event_text, [OWN_DESCRIPTIONS[own]] if owned else [], with_own=True)

    both, one = {request.garment: request.size, other: size}, {request.garment: request.size}
    colored = f" {request.color}" if request.color else ""
    return {
        "turn": query(both, True),
        "turn_without_own": query(both, False),
        "per_garment": query(one, True),
        "per_garment_without_own": query(one, False),
        "attributes": f"{GARMENT_NAME[request.garment]}{colored} para {OCCASION_NAMES[request.occasion]}, "
                      f"{SEASON_WORD[request.season]}",
    }


def _search(index, query: str, garment: str) -> list[str]:
    return [h.id for h in index.search(query, index.count(), kind="sheet", product_type=garment)]


def measures(request, ranked: Sequence[str], ordered: Sequence[str]) -> dict:
    """``ranked`` is the selection order; ``ordered``, the order the turn would show it in."""
    return {
        "recall@12": recall_at_k(ranked, request.relevant, NARROW),
        "viable@12": viable_at_k(ranked, request.viable, NARROW),
        "recall@40": recall_at_k(ranked, request.relevant, AGENT_K),
        "viable@40": viable_at_k(ranked, request.viable, AGENT_K),
        "ndcg@8_fused": ndcg_at_k(ranked, request.grades, 8),
        "ndcg@8": ndcg_at_k(ordered, request.grades, 8),
        "mrr": reciprocal_rank(ordered, request.relevant),
    }


def by_score(selected: Sequence[str], similarity: Sequence[str]) -> list[str]:
    """The first ``AGENT_K`` of the selection, in the order of ``similarity``."""
    entered = set(selected[:AGENT_K])
    return [i for i in similarity if i in entered]


def compare(rows: dict[str, list[tuple]], baseline: str) -> dict:
    """Name -> averages of its measures and their gain over ``baseline``.

    ``rows`` are ``(cell, measures)``; the gain resamples cells. Without requests (a split can
    leave a corpus with none) every measure is undefined.
    """
    def per_unit(found):
        grouped: dict[str, list[dict]] = {}
        for key, values in found:
            grouped.setdefault(key, []).append(values)
        return {k: {m: statistics.fmean(v[m] for v in vs if v[m] is not None)
                    for m in vs[0] if any(v[m] is not None for v in vs)} for k, vs in grouped.items()}

    def gain(differences: list[float]) -> dict:
        return bootstrap_interval(differences) if differences else {"mean": None, "low": None, "high": None}

    reference = per_unit(rows[baseline])
    report = {}
    for name, found in rows.items():
        mine = per_unit(found)
        report[name] = {
            "queries": len(found),
            **{m: mean([v[m] for _, v in found]) for m in MEASURES},
            "gain": {m: gain([mine[k][m] - reference[k][m] for k in mine if m in mine[k]])
                     for m in ("recall@12", "viable@12", "ndcg@8")},
        }
    return report


def pick(report: dict, candidates: Sequence[str], gain: Callable[[str], str], default: str) -> str:
    passed = [n for n in candidates if (report[n]["gain"][gain(n)]["low"] or 0) > 0]
    return max(passed, key=lambda n: report[n]["recall@12"]["mean"], default=default)


def choose_query(report: dict, checked: Optional[dict] = None) -> str:
    """E6: the variant of the query that passes the rules, the agent's when none does.

    ``checked`` is the report of ``compatibility``: a variant that drops the own garments is out
    when the turn's query without them has a lower mean nDCG@8 there. Without those requests
    there is nothing that speaks against it.
    """
    keeps = True
    if checked is not None:
        named, dropped = (checked[name]["ndcg@8"]["mean"] for name in TURN_QUERIES)
        keeps = named is None or dropped is None or dropped >= named
    candidates = [n for n in report if n != "turn" and (keeps or n not in DROPPING_OWN)]
    return pick(report, candidates, lambda n: "recall@12" if n in SELECTIONS else "ndcg@8", "turn")


def hybrid_sheets(products, guides, requests, embedder, base: str) -> dict:
    """E5 for the sheets: lexical weights over the phrasings of the single-garment requests."""
    sheets, guide_variant, _ = BASES[base]
    vectors = VectorIndex(products, guides, embedder, sheets=sheets, guide_variant=guide_variant)
    texts = {p["id"]: p["description"] if base == "previous" else f"{p['description']} {attribute_line(p)}"
             for p in products}
    texts.update({g["id"]: g["text"] for g in guides})
    rows = {}
    for weight in LEXICAL_WEIGHTS:
        index = HybridIndex(vectors, texts, weight)
        found = []
        for r in requests:
            for phrasing in PHRASINGS:
                ranked = _search(index, r.queries[phrasing], r.garment)
                similarity = _search(vectors, r.queries[phrasing], r.garment)
                found.append((r.key, measures(r, ranked, by_score(ranked, similarity))))
        rows[str(weight)] = found
    report = compare(rows, "0.0")
    chosen = pick(report, [w for w in report if w != "0.0"], lambda _: "recall@12", "0.0")
    return {"weights": report, "chosen": chosen}


def hybrid_guides(products, guides, queries, events, embedder, base: str) -> dict:
    """E5 for the guides: retrieval of the correct guide and the evidence check on the fused first."""
    sheets, guide_variant, threshold = BASES[base]
    vectors = VectorIndex(products, guides, embedder, sheets=sheets, guide_variant=guide_variant)
    texts = {p["id"]: p["description"] for p in products}
    texts.update({g["id"]: g["text"] for g in guides})
    report, reciprocal = {}, {}
    for weight in LEXICAL_WEIGHTS:
        retriever = Retriever(HybridIndex(vectors, texts, weight))
        scored = [(retriever.search(e.text, 1, kind="guide")[0], e) for e in events]
        errors = evidence_errors([(hit.score, e.covered) for hit, e in scored], threshold)
        right = [float(hit.id in e.expected) for hit, e in scored if e.covered]
        reciprocal[str(weight)] = [
            reciprocal_rank([c.id for c in retriever.search(q.query, vectors.count(), kind="guide")], {q.guide_id})
            for q in queries
        ]
        report[str(weight)] = {**evaluate_guides(retriever, queries), "evidence_cost": errors["cost"],
                               "false_evidence": errors["false_evidence"], "right_guide": mean(right)["mean"]}
    for name, row in report.items():
        row["gain_mrr"] = bootstrap_interval([a - b for a, b in zip(reciprocal[name], reciprocal["0.0"])])
    passed = [n for n, r in report.items() if r["gain_mrr"]["low"] > 0]
    chosen = max(passed, key=lambda n: report[n]["mrr"]["mean"], default="0.0")
    return {"weights": report, "chosen": chosen}


def query_variants(products, guides, requests, embedder, base: str, checked: Optional[dict] = None) -> dict:
    """E6: the variants of the query of a whole outfit, over the vector search."""
    sheets, guide_variant, _ = BASES[base]
    index = VectorIndex(products, guides, embedder, sheets=sheets, guide_variant=guide_variant)
    rows: dict[str, list[tuple]] = {name: [] for name in QUERY_VARIANTS}
    for r in requests:
        queries = outfit_queries(r, products)
        turn = _search(index, queries["turn"], r.garment)
        for name in TURN_QUERIES:
            ranked = _search(index, queries[name], r.garment)
            rows[name].append((r.cell, measures(r, ranked, ranked)))
        selections = {
            "per_garment": _search(index, queries["per_garment"], r.garment),
            "per_garment_without_own": _search(index, queries["per_garment_without_own"], r.garment),
            "expansion": fuse([(turn, 0.5), (_search(index, queries["attributes"], r.garment), 0.5)]),
        }
        for name, ranked in selections.items():
            rows[name].append((r.cell, measures(r, ranked, by_score(ranked, turn))))
    report = compare(rows, "turn")
    return {"variants": report, "chosen": choose_query(report, checked)}


def combination(request, products: Sequence[dict]) -> tuple[object, dict[str, str]]:
    """``request`` for a user who owns the garment of ``COMBINATIONS``, with its labels and queries.

    A sheet of the occasion earns a grade for the season and one more for a recommended color;
    relevant are the ones with both.
    """
    own, description, colors = COMBINATIONS[request.garment]
    items = {p["id"]: p for p in products if p["type"] == request.garment}
    grades = {
        key: 0 if request.occasion not in p.get("occasions", []) else
        1 + (p["season"] in (request.season, "all")) + (p["color_name"] in colors)
        for key, p in items.items()
    }
    relevant = frozenset(key for key, grade in grades.items() if grade == 3)
    viable = frozenset(k for k in relevant if items[k]["stock"].get(request.size, 0) > 0)
    graded = replace(request, grades=grades, relevant=relevant, viable=viable)
    night = request.occasion == "night_wedding"
    event_text = "" if night else tuning_set.OCCASION_TEXT[request.occasion][1]

    def query(owned: bool) -> str:
        context = RequestContext(event="night_wedding" if night else "other", season=request.season,
                                 sizes={request.garment: request.size}, own_garments=[own] if owned else [])
        return build_query(context, event_text, [description] if owned else [], with_own=True)

    return graded, {"turn": query(True), "turn_without_own": query(False)}


def compatibility(products, guides, requests, embedder, base: str) -> dict:
    """E6, second part: what the agent's query keeps or loses by naming the own garment."""
    sheets, guide_variant, _ = BASES[base]
    index = VectorIndex(products, guides, embedder, sheets=sheets, guide_variant=guide_variant)
    rows: dict[str, list[tuple]] = {"turn": [], "turn_without_own": []}
    for request in (r for r in requests if r.garment in COMBINATIONS and r.color is None):
        graded, queries = combination(request, products)
        if not graded.relevant:
            continue
        for name, query in queries.items():
            ranked = _search(index, query, request.garment)
            rows[name].append((request.cell, measures(graded, ranked, ranked)))
    return compare(rows, "turn")


def run(data_dir: Path, embedder: Embedder) -> dict:
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    ids = {g["id"] for g in guides}
    requests = [r for r in tuning_set.sheet_requests(products) if r.split == tuning_set.TUNE]
    queries = [q for q in tuning_set.guide_queries(ids) if q.split == tuning_set.TUNE]
    events = [e for e in tuning_set.event_phrases(ids) if e.split == tuning_set.TUNE]
    checked = {base: compatibility(products, guides, requests, embedder, base) for base in BASES}
    return {
        "config": {"data": data_dir.resolve().relative_to(ROOT).as_posix(), "split": tuning_set.TUNE,
                   "seed": tuning_set.SEED, "requests": len(requests)},
        "hybrid_sheets": {base: hybrid_sheets(products, guides, requests, embedder, base) for base in BASES},
        "hybrid_guides": {base: hybrid_guides(products, guides, queries, events, embedder, base) for base in BASES},
        "queries": {base: query_variants(products, guides, requests, embedder, base, checked[base]) for base in BASES},
        "compatibility": checked,
    }


def turn_without_own(data_dir: Path, embedder: Embedder) -> dict:
    """What leaving the own garments out of the turn's query does to the guides of a turn."""
    products, guides = seed_data.load_products(data_dir), seed_data.load_guides(data_dir)
    facets = [f for f in tuning_set.facet_requests({g["id"] for g in guides}) if f.split == tuning_set.TUNE]
    index = VectorIndex(products, guides, embedder, sheets=PROPOSED_SHEETS, guide_variant=PROPOSED_GUIDES)
    return {
        name: evaluate_facets(Retriever(index, sheets_per_garment=agent_sheets_per_garment(len(products)),
                                        own_garments_in_query=named, **PROPOSED_SETTINGS), facets)
        for name, named in (("turn", True), ("turn_without_own", False))
    }


def run_all(full_dir: Path = ROOT / "data" / "full", seed_dir: Path = ROOT / "data",
            embedder: Optional[Embedder] = None, model: str = DEFAULT_EMBEDDING_MODEL) -> dict:
    embedder = CachedEmbedder(embedder or SentenceTransformerEmbedder(model))
    return {name: {**run(folder, embedder), "facets": turn_without_own(folder, embedder)}
            for name, folder in (("full", full_dir), ("seed", seed_dir))}


def _row(name: str, r: dict) -> str:
    recall = r["gain"]["recall@12"]
    ndcg = r["gain"]["ndcg@8"]
    return (f"  {name:24} recall@12 {r['recall@12']['mean']:.3f} ({recall['mean']:+.3f} "
            f"[{recall['low']:+.3f}, {recall['high']:+.3f}]) viable@12 {r['viable@12']['mean']:.3f} "
            f"@40 {r['viable@40']['mean']:.3f} · nDCG@8 {r['ndcg@8']['mean']:.3f} ({ndcg['mean']:+.3f} "
            f"[{ndcg['low']:+.3f}, {ndcg['high']:+.3f}]) · fused order nDCG@8 {r['ndcg@8_fused']['mean']:.3f}")


def summary(report: dict) -> str:
    lines = []
    for corpus in report.values():
        lines.append(f"{corpus['config']['data']} · split {corpus['config']['split']}")
        for base, found in corpus["hybrid_sheets"].items():
            lines.append(f"E5 hybrid sheets over the {base} texts · chosen weight {found['chosen']}")
            lines += [_row(f"lexical {w}", r) for w, r in found["weights"].items()]
        for base, found in corpus["hybrid_guides"].items():
            lines.append(f"E5 hybrid guides over the {base} texts · chosen weight {found['chosen']}")
            lines += [
                f"  lexical {w:4} R@1 {r['recall@1']['mean']:.3f} MRR {r['mrr']['mean']:.3f} "
                f"(gain {r['gain_mrr']['mean']:+.3f} [{r['gain_mrr']['low']:+.3f}, {r['gain_mrr']['high']:+.3f}]) "
                f"evidence cost {r['evidence_cost']:.0f} false {r['false_evidence']} right guide {r['right_guide']}"
                for w, r in found["weights"].items()
            ]
        for base, found in corpus["queries"].items():
            lines.append(f"E6 whole-outfit queries over the {base} texts · chosen {found['chosen']}")
            lines += [_row(n, r) for n, r in found["variants"].items()]
        for base, found in corpus["compatibility"].items():
            lines.append(f"E6 compatibility with the own garment over the {base} texts "
                         f"({found['turn']['queries']} requests)")
            lines += [_row(n, r) for n, r in found.items()]
        lines.append("Guides of a turn with the proposal, by the turn's query")
        for name, found in corpus.get("facets", {}).items():
            lines.append(f"  {name:18} " + " ".join(
                f"{m} {found[m]['mean']}" for m in ("retrieved", "cited", "cited_precision", "extra_guides")))
        lines.append("")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None, embedder: Optional[Embedder] = None,
         model: str = DEFAULT_EMBEDDING_MODEL) -> None:
    parser = argparse.ArgumentParser(description="Run the search experiments on both corpora.")
    parser.add_argument("--out", help="where to write the JSON report")
    args = parser.parse_args(argv)
    report = run_all(embedder=embedder, model=model)
    if args.out:
        out = Path(args.out) if Path(args.out).is_absolute() else ROOT / args.out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(summary(report))


if __name__ == "__main__":
    main()
