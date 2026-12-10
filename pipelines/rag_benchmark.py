"""Phase 2 RAG chunking, retrieval, and reranking benchmark harness."""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bakul_bijak.rag.chunking import ChunkStrategy
from bakul_bijak.rag.corpus import EvalCase, load_corpus_manifest, load_eval_set
from bakul_bijak.rag.retrieval import (
    DEFAULT_EMBED_MODEL,
    DEFAULT_OLLAMA_ORIGIN,
    DEFAULT_RERANKER_ONNX_FILE,
    DEFAULT_RERANKER_REPO,
    OllamaEmbedder,
    OnnxCrossEncoderReranker,
    RagIndex,
    RagRetriever,
    RetrievalMethod,
    RetrievedChunk,
)
from pipelines.rag_index import DEFAULT_MANIFEST, DEFAULT_OUTPUT_ROOT, REPO_ROOT

DEFAULT_EVAL_SET = REPO_ROOT / "configs" / "rag" / "eval_set.json"
DEFAULT_TRANSLATIONS = REPO_ROOT / "configs" / "item_translations.json"
DEFAULT_BENCHMARK_ROOT = REPO_ROOT / "data" / "rag" / "benchmarks"

STRATEGIES: tuple[ChunkStrategy, ...] = ("fixed_256_40", "heading_aware")
METHODS: tuple[RetrievalMethod, ...] = ("bm25", "dense", "hybrid_rrf", "hybrid_rerank")


def _opt_round(value: float | None, digits: int = 6) -> float | None:
    return round(value, digits) if value is not None else None


def is_hit(retrieved: RetrievedChunk, expected_sections: set[str]) -> bool:
    """Return True if the chunk covers at least one expected section ID."""
    return bool(expected_sections.intersection(retrieved.chunk.section_ids))


def compute_query_metrics(
    hits: list[RetrievedChunk],
    expected_sections: list[str],
) -> dict[str, float]:
    """Compute Recall@3, Recall@5, MRR@5, and binary nDCG@5 for a single query."""
    expected = set(expected_sections)
    top3 = hits[:3]
    top5 = hits[:5]

    recall3 = 1.0 if any(is_hit(h, expected) for h in top3) else 0.0
    recall5 = 1.0 if any(is_hit(h, expected) for h in top5) else 0.0

    mrr5 = 0.0
    for rank, hit in enumerate(top5, start=1):
        if is_hit(hit, expected):
            mrr5 = 1.0 / rank
            break

    # Binary nDCG@5 deduplicated by matched expected section so multi-chunk hits cannot exceed 1.0.
    dcg = 0.0
    matched: set[str] = set()
    for rank, hit in enumerate(top5, start=1):
        new_matches = expected.intersection(hit.chunk.section_ids) - matched
        if new_matches:
            matched.update(new_matches)
            dcg += 1.0 / math.log2(rank + 1)

    ideal_count = min(len(expected), 5)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
    ndcg5 = (dcg / idcg) if idcg > 0.0 else 0.0

    return {
        "recall_at_3": recall3,
        "recall_at_5": recall5,
        "mrr_at_5": mrr5,
        "ndcg_at_5": ndcg5,
    }


def compute_auroc(positive_scores: list[float], negative_scores: list[float]) -> float:
    """Exact Mann-Whitney U AUROC measuring separation between answerable and OOS queries."""
    if not positive_scores or not negative_scores:
        return 0.0
    wins = 0.0
    for pos in positive_scores:
        for neg in negative_scores:
            if pos > neg:
                wins += 1.0
            elif pos == neg:
                wins += 0.5
    return wins / (len(positive_scores) * len(negative_scores))


def percentile(values: list[float], pct: float) -> float:
    """Nearest-rank linear-interpolated percentile."""
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    pos = (len(ordered) - 1) * (pct / 100.0)
    low = math.floor(pos)
    high = math.ceil(pos)
    if low == high:
        return ordered[low]
    return ordered[low] + (ordered[high] - ordered[low]) * (pos - low)


def resolve_index_dir(index_root: Path, strategy: ChunkStrategy) -> Path:
    latest_file = index_root / f"latest-{strategy}.txt"
    if not latest_file.is_file():
        raise FileNotFoundError(
            f"No built index found for {strategy!r} at {latest_file}. "
            "Run `python -m pipelines.rag_index` first."
        )
    build_id = latest_file.read_text(encoding="utf-8").strip()
    return index_root / build_id


def evaluate_configuration(
    *,
    index: RagIndex,
    method: RetrievalMethod,
    methodology_cases: list[EvalCase],
    oos_cases: list[EvalCase],
    embedder: OllamaEmbedder,
    reranker: OnnxCrossEncoderReranker,
    top_k: int = 5,
    rerank_candidates: int = 15,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Run one (chunker, retrieval_method) configuration over methodology and OOS queries."""
    retriever = RagRetriever(
        index=index,
        embedder=embedder,
        reranker=reranker if method == "hybrid_rerank" else None,
        rrf_k=60,
        rerank_candidates=rerank_candidates,
    )

    # Warm-up query so cold model load does not distort warm p50/p95 latencies.
    retriever.retrieve(methodology_cases[0].query, method=method, top_k=top_k)

    per_query: list[dict[str, Any]] = []
    latencies_all: list[float] = []
    latencies_by_lang: dict[str, list[float]] = {"en": [], "ms": [], "mixed": []}
    metrics_by_lang: dict[str, list[dict[str, float]]] = {"en": [], "ms": [], "mixed": []}

    meth_top1_primary: list[float] = []
    meth_top1_dense: list[float] = []
    oos_top1_primary: list[float] = []
    oos_top1_dense: list[float] = []

    for case in methodology_cases:
        t0 = time.perf_counter()
        hits = retriever.retrieve(case.query, method=method, top_k=top_k)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        qm = compute_query_metrics(hits, case.expected_sections)
        latencies_all.append(elapsed_ms)
        latencies_by_lang[case.language].append(elapsed_ms)
        metrics_by_lang[case.language].append(qm)

        top1_score = hits[0].score if hits else 0.0
        top1_dense = (
            hits[0].dense_score if (hits and hits[0].dense_score is not None) else top1_score
        )
        meth_top1_primary.append(top1_score)
        meth_top1_dense.append(top1_dense)

        per_query.append(
            {
                "id": case.id,
                "category": case.category,
                "language": case.language,
                "query": case.query,
                "expected_sections": case.expected_sections,
                "latency_ms": round(elapsed_ms, 2),
                "metrics": qm,
                "top_hits": [
                    {
                        "rank": h.rank,
                        "chunk_id": h.chunk.chunk_id,
                        "section_id": h.chunk.section_id,
                        "section_ids": h.chunk.section_ids,
                        "score": round(h.score, 6),
                        "bm25_score": _opt_round(h.bm25_score),
                        "dense_score": _opt_round(h.dense_score),
                        "rrf_score": _opt_round(h.rrf_score),
                        "rerank_score": _opt_round(h.rerank_score),
                    }
                    for h in hits
                ],
            }
        )

    for case in oos_cases:
        t0 = time.perf_counter()
        hits = retriever.retrieve(case.query, method=method, top_k=top_k)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        top1_score = hits[0].score if hits else 0.0
        top1_dense = (
            hits[0].dense_score if (hits and hits[0].dense_score is not None) else top1_score
        )
        oos_top1_primary.append(top1_score)
        oos_top1_dense.append(top1_dense)

        per_query.append(
            {
                "id": case.id,
                "category": case.category,
                "language": case.language,
                "query": case.query,
                "latency_ms": round(elapsed_ms, 2),
                "top1_score": round(top1_score, 6),
                "top1_dense_score": round(top1_dense, 6),
                "top1_section_id": hits[0].chunk.section_id if hits else None,
            }
        )

    all_qm = [m for lang_list in metrics_by_lang.values() for m in lang_list]

    def avg(items: list[dict[str, float]], key: str) -> float:
        return round(sum(item[key] for item in items) / len(items), 4) if items else 0.0

    by_language: dict[str, dict[str, float]] = {}
    for lang in ("en", "ms", "mixed"):
        by_language[lang] = {
            "count": len(metrics_by_lang[lang]),
            "recall_at_3": avg(metrics_by_lang[lang], "recall_at_3"),
            "recall_at_5": avg(metrics_by_lang[lang], "recall_at_5"),
            "mrr_at_5": avg(metrics_by_lang[lang], "mrr_at_5"),
            "ndcg_at_5": avg(metrics_by_lang[lang], "ndcg_at_5"),
            "latency_p50_ms": round(percentile(latencies_by_lang[lang], 50), 2),
            "latency_p95_ms": round(percentile(latencies_by_lang[lang], 95), 2),
        }

    summary = {
        "config_id": f"{index.manifest.strategy}__{method}",
        "strategy": index.manifest.strategy,
        "build_id": index.manifest.build_id,
        "chunk_count": index.manifest.chunk_count,
        "method": method,
        "recall_at_3": avg(all_qm, "recall_at_3"),
        "recall_at_5": avg(all_qm, "recall_at_5"),
        "mrr_at_5": avg(all_qm, "mrr_at_5"),
        "ndcg_at_5": avg(all_qm, "ndcg_at_5"),
        "abstention_auroc_primary": round(compute_auroc(meth_top1_primary, oos_top1_primary), 4),
        "abstention_auroc_dense": round(compute_auroc(meth_top1_dense, oos_top1_dense), 4),
        "meth_top1_mean": round(statistics.mean(meth_top1_primary), 4),
        "meth_top1_p10": round(percentile(meth_top1_primary, 10), 4),
        "oos_top1_mean": round(statistics.mean(oos_top1_primary), 4),
        "oos_top1_p90": round(percentile(oos_top1_primary, 90), 4),
        "top1_mean_gap": round(
            statistics.mean(meth_top1_primary) - statistics.mean(oos_top1_primary), 4
        ),
        "latency_p50_ms": round(percentile(latencies_all, 50), 2),
        "latency_p95_ms": round(percentile(latencies_all, 95), 2),
        "by_language": by_language,
    }
    return summary, per_query


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the 2x4 Ask Bakul RAG retrieval benchmark against eval_set.json."
    )
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--eval-set", type=Path, default=DEFAULT_EVAL_SET)
    parser.add_argument("--translations", type=Path, default=DEFAULT_TRANSLATIONS)
    parser.add_argument("--index-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--output-root", type=Path, default=DEFAULT_BENCHMARK_ROOT)
    parser.add_argument(
        "--ollama-origin",
        default=os.environ.get("BAKUL_BIJAK_OLLAMA_ORIGIN", DEFAULT_OLLAMA_ORIGIN),
    )
    parser.add_argument(
        "--embed-model",
        default=os.environ.get("BAKUL_BIJAK_EMBED_MODEL", DEFAULT_EMBED_MODEL),
    )
    parser.add_argument("--reranker-repo", default=DEFAULT_RERANKER_REPO)
    parser.add_argument("--reranker-onnx", default=DEFAULT_RERANKER_ONNX_FILE)
    parser.add_argument("--rerank-candidates", type=int, default=15)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    corpus_manifest, sections = load_corpus_manifest(args.manifest, REPO_ROOT)
    eval_set = load_eval_set(args.eval_set, sections, args.translations)

    methodology_cases = [c for c in eval_set.cases if c.category == "methodology"]
    oos_cases = [c for c in eval_set.cases if c.category == "out_of_scope"]

    embedder = OllamaEmbedder(
        origin=args.ollama_origin,
        model=args.embed_model,
        num_gpu=0,
    )
    reranker = OnnxCrossEncoderReranker(
        repo_id=args.reranker_repo,
        onnx_filename=args.reranker_onnx,
        cache_dir=REPO_ROOT / ".cache" / "hf",
    )

    run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = args.output_root / run_id
    run_dir.mkdir(parents=True, exist_ok=True)

    summaries: list[dict[str, Any]] = []
    all_per_query: dict[str, list[dict[str, Any]]] = {}

    for strategy in STRATEGIES:
        index_dir = resolve_index_dir(args.index_root, strategy)
        index = RagIndex.load(index_dir)
        for method in METHODS:
            summary, per_query = evaluate_configuration(
                index=index,
                method=method,
                methodology_cases=methodology_cases,
                oos_cases=oos_cases,
                embedder=embedder,
                reranker=reranker,
                top_k=5,
                rerank_candidates=args.rerank_candidates,
            )
            summaries.append(summary)
            all_per_query[summary["config_id"]] = per_query

    payload = {
        "run_id": run_id,
        "corpus_id": corpus_manifest.corpus_id,
        "eval_set_id": eval_set.eval_set_id,
        "methodology_count": len(methodology_cases),
        "oos_count": len(oos_cases),
        "embed_model": args.embed_model,
        "reranker_model": f"{args.reranker_repo}:{args.reranker_onnx}",
        "results": summaries,
    }

    (run_dir / "summary.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    (run_dir / "per_query.json").write_text(
        json.dumps(all_per_query, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    csv_fields = [
        "config_id",
        "strategy",
        "method",
        "chunk_count",
        "recall_at_3",
        "recall_at_5",
        "mrr_at_5",
        "ndcg_at_5",
        "abstention_auroc_primary",
        "abstention_auroc_dense",
        "latency_p50_ms",
        "latency_p95_ms",
    ]
    with (run_dir / "summary.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for row in summaries:
            writer.writerow({field: row[field] for field in csv_fields})

    print(f"Benchmark run saved to: {run_dir}")
    print(
        "| Config | Chunks | R@3 | R@5 | MRR@5 | nDCG@5 | "
        "AUROC (Score) | AUROC (Dense) | p50 ms | p95 ms |"
    )
    print("| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |")
    for row in summaries:
        print(
            f"| {row['config_id']} | {row['chunk_count']} | "
            f"{row['recall_at_3']:.3f} | {row['recall_at_5']:.3f} | "
            f"{row['mrr_at_5']:.3f} | {row['ndcg_at_5']:.3f} | "
            f"{row['abstention_auroc_primary']:.3f} | {row['abstention_auroc_dense']:.3f} | "
            f"{row['latency_p50_ms']:.1f} | {row['latency_p95_ms']:.1f} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
