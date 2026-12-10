"""Unit tests for Phase 2 RAG chunking, index integrity, four-tier retrieval, and metrics."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from bakul_bijak.rag.chunking import build_chunks
from bakul_bijak.rag.retrieval import (
    BM25Index,
    RagIndex,
    RagRetriever,
    tokenize_bilingual,
    validate_loopback_origin,
)
from pipelines.rag_benchmark import compute_auroc, compute_query_metrics

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "configs" / "rag" / "corpus.yaml"


class _FakeEmbedder:
    """Deterministic keyword-based embedder for fast offline unit tests."""

    model = "fake-embed-v1"
    _VOCAB = ("fresh", "three", "rm0", "unknown", "basket", "partial", "nearby", "km", "forecast")

    def embed(self, texts: list[str]) -> np.ndarray:
        rows = []
        for text in texts:
            tokens = set(tokenize_bilingual(text))
            vec = np.array(
                [1.0 if term in tokens else 0.0 for term in self._VOCAB],
                dtype=np.float32,
            )
            norm = float(np.linalg.norm(vec))
            if norm == 0.0:
                vec[0] = 1e-6
                norm = float(np.linalg.norm(vec))
            rows.append(vec / norm)
        return np.vstack(rows).astype(np.float32)


class _FakeReranker:
    """Deterministic reranker boosting chunks that mention 'three calendar days'."""

    model_name = "fake-reranker-v1"

    def score(self, query: str, documents: list[str]) -> list[float]:
        q_tokens = set(tokenize_bilingual(query))
        scores: list[float] = []
        for doc in documents:
            d_tokens = set(tokenize_bilingual(doc))
            overlap = len(q_tokens & d_tokens) / max(len(q_tokens), 1)
            bonus = 0.25 if "three calendar days" in doc.lower() else 0.0
            scores.append(min(1.0, overlap + bonus))
        return scores


def test_chunking_strategies_are_deterministic_and_cover_all_sections() -> None:
    manifest, heading_chunks = build_chunks(MANIFEST_PATH, REPO_ROOT, "heading_aware")
    _, fixed_chunks = build_chunks(MANIFEST_PATH, REPO_ROOT, "fixed_256_40")

    assert manifest.corpus_id == "bakul-bijak-public-v1"
    assert len(heading_chunks) >= 30
    assert len(fixed_chunks) >= len(manifest.documents)
    assert all(c.strategy == "heading_aware" and len(c.section_ids) == 1 for c in heading_chunks)
    assert all(c.strategy == "fixed_256_40" and len(c.section_ids) >= 1 for c in fixed_chunks)

    heading_sections = {c.section_id for c in heading_chunks}
    fixed_covered_sections = {sid for c in fixed_chunks for sid in c.section_ids}
    assert heading_sections == fixed_covered_sections


def test_index_save_load_and_tamper_detection(tmp_path: Path) -> None:
    manifest, chunks = build_chunks(MANIFEST_PATH, REPO_ROOT, "heading_aware")
    index = RagIndex.build(
        corpus_id=manifest.corpus_id,
        strategy="heading_aware",
        chunks=chunks,
        embedder=_FakeEmbedder(),
    )
    saved_dir = index.save(tmp_path / index.manifest.build_id)
    loaded = RagIndex.load(saved_dir)

    assert loaded.manifest.build_id == index.manifest.build_id
    assert len(loaded.chunks) == len(chunks)
    assert np.allclose(loaded.embeddings, index.embeddings)

    # Tampering with chunks.json must fail integrity verification.
    chunks_path = saved_dir / "chunks.json"
    chunks_path.write_text(chunks_path.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(ValueError, match="Chunk integrity mismatch"):
        RagIndex.load(saved_dir)


def test_four_tier_retrieval_methods_return_ranked_hits() -> None:
    manifest, chunks = build_chunks(MANIFEST_PATH, REPO_ROOT, "heading_aware")
    embedder = _FakeEmbedder()
    reranker = _FakeReranker()
    index = RagIndex.build(
        corpus_id=manifest.corpus_id,
        strategy="heading_aware",
        chunks=chunks,
        embedder=embedder,
    )
    retriever = RagRetriever(index, embedder=embedder, reranker=reranker, rrf_k=60)
    query = "How many calendar days does the three-day freshness rule allow?"

    for method in ("bm25", "dense", "hybrid_rrf", "hybrid_rerank"):
        hits = retriever.retrieve(query, method=method, top_k=5)
        assert len(hits) == 5
        assert [h.rank for h in hits] == [1, 2, 3, 4, 5]
        assert all(hits[i].score >= hits[i + 1].score for i in range(4))
        expected_sid = (
            "price-comparisons-en#three-day-freshness-rule-and-malaysian-comparison-date"
        )
        assert any(h.chunk.section_id == expected_sid for h in hits)


def test_loopback_origin_guard_rejects_remote_hosts() -> None:
    assert validate_loopback_origin("http://127.0.0.1:11434/") == "http://127.0.0.1:11434"
    assert validate_loopback_origin("http://localhost:11434") == "http://localhost:11434"
    with pytest.raises(ValueError, match="loopback"):
        validate_loopback_origin("https://ollama.example.com")


def test_bm25_empty_and_benchmark_metrics() -> None:
    bm25 = BM25Index([])
    assert bm25.score_all("freshness") == []

    manifest, chunks = build_chunks(MANIFEST_PATH, REPO_ROOT, "heading_aware")
    index = RagIndex.build(
        corpus_id=manifest.corpus_id,
        strategy="heading_aware",
        chunks=chunks,
        embedder=_FakeEmbedder(),
    )
    retriever = RagRetriever(index, embedder=_FakeEmbedder())
    hits = retriever.retrieve("three calendar days freshness", method="bm25", top_k=5)
    metrics = compute_query_metrics(
        hits, ["price-comparisons-en#three-day-freshness-rule-and-malaysian-comparison-date"]
    )
    assert metrics["recall_at_5"] == 1.0
    assert 0.0 < metrics["mrr_at_5"] <= 1.0
    assert 0.0 < metrics["ndcg_at_5"] <= 1.0

    assert compute_auroc([0.9, 0.8], [0.2, 0.1]) == 1.0
    assert compute_auroc([0.1, 0.2], [0.8, 0.9]) == 0.0
