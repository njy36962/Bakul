"""Offline deterministic indexing pipeline for the approved Bakul Bijak public RAG corpus."""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

from bakul_bijak.rag.chunking import ChunkStrategy, build_chunks
from bakul_bijak.rag.retrieval import (
    DEFAULT_EMBED_MODEL,
    DEFAULT_OLLAMA_ORIGIN,
    OllamaEmbedder,
    RagIndex,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = REPO_ROOT / "configs" / "rag" / "corpus.yaml"
DEFAULT_OUTPUT_ROOT = REPO_ROOT / "data" / "rag" / "index"


def build_and_save_index(
    *,
    manifest_path: Path,
    repo_root: Path,
    output_root: Path,
    strategy: ChunkStrategy,
    ollama_origin: str,
    embed_model: str,
    num_gpu: int = 0,
) -> tuple[RagIndex, Path, float]:
    """Build one versioned, checksummed local RAG index and save it to disk."""
    t0 = time.perf_counter()
    manifest, chunks = build_chunks(manifest_path, repo_root, strategy)
    embedder = OllamaEmbedder(
        origin=ollama_origin,
        model=embed_model,
        num_gpu=num_gpu,
    )
    index = RagIndex.build(
        corpus_id=manifest.corpus_id,
        strategy=strategy,
        chunks=chunks,
        embedder=embedder,
    )
    target_dir = output_root / index.manifest.build_id
    index.save(target_dir)
    (output_root / f"latest-{strategy}.txt").write_text(
        index.manifest.build_id + "\n",
        encoding="utf-8",
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    return index, target_dir, elapsed_ms


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build deterministic local RAG index artifacts from configs/rag/corpus.yaml."
    )
    parser.add_argument(
        "--strategy",
        choices=["fixed_256_40", "heading_aware", "all"],
        default="all",
        help="Chunking strategy to index (default: all).",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST,
        help="Path to corpus.yaml manifest.",
    )
    parser.add_argument(
        "--output-root",
        type=Path,
        default=DEFAULT_OUTPUT_ROOT,
        help="Directory under which versioned index folders are written.",
    )
    parser.add_argument(
        "--ollama-origin",
        default=os.environ.get("BAKUL_BIJAK_OLLAMA_ORIGIN", DEFAULT_OLLAMA_ORIGIN),
        help="Local loopback Ollama origin.",
    )
    parser.add_argument(
        "--embed-model",
        default=os.environ.get("BAKUL_BIJAK_EMBED_MODEL", DEFAULT_EMBED_MODEL),
        help="Ollama embedding model name.",
    )
    parser.add_argument(
        "--num-gpu",
        type=int,
        default=0,
        help="Ollama num_gpu option for embeddings (default: 0 for CPU co-residency).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    strategies: list[ChunkStrategy] = (
        ["fixed_256_40", "heading_aware"] if args.strategy == "all" else [args.strategy]
    )

    summary = []
    for strategy in strategies:
        index, target_dir, elapsed_ms = build_and_save_index(
            manifest_path=args.manifest,
            repo_root=REPO_ROOT,
            output_root=args.output_root,
            strategy=strategy,
            ollama_origin=args.ollama_origin,
            embed_model=args.embed_model,
            num_gpu=args.num_gpu,
        )
        summary.append(
            {
                "strategy": strategy,
                "build_id": index.manifest.build_id,
                "chunk_count": index.manifest.chunk_count,
                "embedding_dim": index.manifest.embedding_dim,
                "output_dir": str(target_dir),
                "elapsed_ms": round(elapsed_ms, 1),
            }
        )

    print(json.dumps({"indexes": summary}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
