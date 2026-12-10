"""Four-tier local RAG retrieval stack: BM25, Dense Cosine, Hybrid RRF, and CPU Rerank."""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol
from urllib.parse import urlparse

import httpx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from bakul_bijak.rag.chunking import ChunkRecord, ChunkStrategy

RetrievalMethod = Literal["bm25", "dense", "hybrid_rrf", "hybrid_rerank"]

DEFAULT_OLLAMA_ORIGIN = "http://127.0.0.1:11434"
DEFAULT_EMBED_MODEL = "qwen3-embedding:0.6b"
DEFAULT_RERANKER_REPO = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"
DEFAULT_RERANKER_ONNX_FILE = "onnx/model_quint8_avx2.onnx"

_LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
_BM25_TOKEN_RE = re.compile(r"[a-z0-9]+", re.ASCII)


def validate_loopback_origin(origin: str) -> str:
    """Ensure local Ollama calls stay strictly on loopback."""
    parsed = urlparse(origin)
    if parsed.scheme not in {"http", "https"} or parsed.hostname not in _LOOPBACK_HOSTS:
        raise ValueError(f"Ollama origin must be a loopback HTTP(S) URL, got: {origin!r}")
    return origin.rstrip("/")


def tokenize_bilingual(text: str) -> list[str]:
    """Deterministic lowercase alphanumeric tokenizer for English and Bahasa Melayu."""
    return _BM25_TOKEN_RE.findall(text.lower())


class IndexManifest(BaseModel):
    """Metadata and integrity digests for a built local RAG index."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1
    build_id: str = Field(min_length=1, max_length=120)
    corpus_id: str = Field(min_length=1, max_length=100)
    strategy: ChunkStrategy
    embedding_model: str = Field(min_length=1, max_length=120)
    embedding_dim: int = Field(gt=0)
    chunk_count: int = Field(gt=0)
    chunks_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    embeddings_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    created_at: str


@dataclass(frozen=True)
class RetrievedChunk:
    """Single ranked retrieval hit with component scores for transparency and debugging."""

    chunk: ChunkRecord
    rank: int
    score: float
    method: RetrievalMethod
    bm25_score: float | None = None
    dense_score: float | None = None
    rrf_score: float | None = None
    rerank_score: float | None = None


class TextEmbedder(Protocol):
    """Protocol for dense text embedding backends."""

    model: str

    def embed(self, texts: list[str]) -> np.ndarray:
        """Return an L2-normalized float32 matrix of shape (len(texts), dim)."""


class CrossEncoderReranker(Protocol):
    """Protocol for query-document cross-encoder rerankers."""

    model_name: str

    def score(self, query: str, documents: list[str]) -> list[float]:
        """Return calibrated relevance scores in [0, 1] for each document."""


class BM25Index:
    """Pure-Python Okapi BM25 lexical index over tokenized chunks."""

    def __init__(
        self,
        tokenized_docs: list[list[str]],
        *,
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self.k1 = k1
        self.b = b
        self.doc_count = len(tokenized_docs)
        self.doc_freqs: list[Counter[str]] = [Counter(tokens) for tokens in tokenized_docs]
        self.doc_lens: list[int] = [len(tokens) for tokens in tokenized_docs]
        self.avg_doc_len = (sum(self.doc_lens) / self.doc_count) if self.doc_count else 0.0

        df: Counter[str] = Counter()
        for freq in self.doc_freqs:
            for term in freq:
                df[term] += 1

        self.idf: dict[str, float] = {
            term: math.log(1.0 + (self.doc_count - count + 0.5) / (count + 0.5))
            for term, count in df.items()
        }

    @classmethod
    def from_chunks(cls, chunks: list[ChunkRecord]) -> BM25Index:
        return cls([tokenize_bilingual(chunk.text) for chunk in chunks])

    def score_all(self, query: str) -> list[float]:
        """Return Okapi BM25 scores for every chunk in index order."""
        query_terms = tokenize_bilingual(query)
        if not query_terms or self.doc_count == 0 or self.avg_doc_len == 0.0:
            return [0.0] * self.doc_count

        scores = [0.0] * self.doc_count
        for term in query_terms:
            idf = self.idf.get(term)
            if idf is None:
                continue
            for idx, freq_map in enumerate(self.doc_freqs):
                tf = freq_map.get(term, 0)
                if tf == 0:
                    continue
                length_norm = 1.0 - self.b + self.b * (self.doc_lens[idx] / self.avg_doc_len)
                denom = tf + self.k1 * length_norm
                scores[idx] += idf * ((tf * (self.k1 + 1.0)) / denom)
        return scores


class OllamaEmbedder:
    """Local Ollama /api/embed client pinned to CPU (num_gpu=0) to preserve GPU VRAM."""

    def __init__(
        self,
        *,
        origin: str = DEFAULT_OLLAMA_ORIGIN,
        model: str = DEFAULT_EMBED_MODEL,
        num_gpu: int = 0,
        timeout_seconds: float = 60.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.origin = validate_loopback_origin(origin)
        self.model = model
        self.num_gpu = num_gpu
        self.timeout_seconds = timeout_seconds
        self._client = client

    def embed(self, texts: list[str]) -> np.ndarray:
        if not texts:
            raise ValueError("texts must be non-empty")

        payload: dict[str, Any] = {
            "model": self.model,
            "input": texts,
            "options": {"num_gpu": self.num_gpu},
        }
        url = f"{self.origin}/api/embed"

        if self._client is not None:
            response = self._client.post(url, json=payload, timeout=self.timeout_seconds)
        else:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(url, json=payload)

        response.raise_for_status()
        data = response.json()
        raw_embeddings = data.get("embeddings")
        if not isinstance(raw_embeddings, list) or len(raw_embeddings) != len(texts):
            raise RuntimeError(f"Unexpected Ollama /api/embed response for {self.model}")

        matrix = np.asarray(raw_embeddings, dtype=np.float32)
        if matrix.ndim != 2 or matrix.shape[0] != len(texts) or matrix.shape[1] == 0:
            raise RuntimeError(f"Invalid embedding matrix shape: {matrix.shape}")

        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        norms = np.where(norms == 0.0, 1.0, norms)
        return (matrix / norms).astype(np.float32, copy=False)


class OnnxCrossEncoderReranker:
    """Multilingual CPU cross-encoder reranker backed by ONNX Runtime and HuggingFace tokenizers."""

    def __init__(
        self,
        *,
        repo_id: str = DEFAULT_RERANKER_REPO,
        onnx_filename: str = DEFAULT_RERANKER_ONNX_FILE,
        max_length: int = 512,
        cache_dir: Path | None = None,
    ) -> None:
        self.repo_id = repo_id
        self.onnx_filename = onnx_filename
        self.model_name = f"{repo_id}:{onnx_filename}"
        self.max_length = max_length
        self.cache_dir = cache_dir
        self._session: Any = None
        self._tokenizer: Any = None
        self._input_names: set[str] = set()

    def _ensure_loaded(self) -> None:
        if self._session is not None and self._tokenizer is not None:
            return

        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer

        cache_str = str(self.cache_dir) if self.cache_dir is not None else None
        model_path = hf_hub_download(
            repo_id=self.repo_id,
            filename=self.onnx_filename,
            cache_dir=cache_str,
        )
        tokenizer_path = hf_hub_download(
            repo_id=self.repo_id,
            filename="tokenizer.json",
            cache_dir=cache_str,
        )

        tokenizer = Tokenizer.from_file(tokenizer_path)
        tokenizer.enable_truncation(max_length=self.max_length)
        pad_id = tokenizer.token_to_id("<pad>")
        if pad_id is None:
            pad_id = tokenizer.token_to_id("[PAD]") or 0
        tokenizer.enable_padding(pad_id=pad_id)

        sess_options = ort.SessionOptions()
        sess_options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        session = ort.InferenceSession(
            model_path,
            sess_options=sess_options,
            providers=["CPUExecutionProvider"],
        )

        self._tokenizer = tokenizer
        self._session = session
        self._input_names = {inp.name for inp in session.get_inputs()}

    def score(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        self._ensure_loaded()

        encodings = self._tokenizer.encode_batch([(query, doc) for doc in documents])
        input_ids = np.asarray([enc.ids for enc in encodings], dtype=np.int64)
        attention_mask = np.asarray([enc.attention_mask for enc in encodings], dtype=np.int64)

        feed: dict[str, np.ndarray] = {
            "input_ids": input_ids,
            "attention_mask": attention_mask,
        }
        if "token_type_ids" in self._input_names:
            feed["token_type_ids"] = np.asarray([enc.type_ids for enc in encodings], dtype=np.int64)

        outputs = self._session.run(None, feed)
        logits = np.asarray(outputs[0], dtype=np.float32)
        if logits.ndim == 2 and logits.shape[1] == 1:
            logits = logits[:, 0]
        elif logits.ndim == 2 and logits.shape[1] >= 2:
            logits = logits[:, -1]

        # Numerically stable sigmoid to map logits into [0, 1].
        probs = 1.0 / (1.0 + np.exp(-np.clip(logits, -40.0, 40.0)))
        return [float(val) for val in probs]


class RagIndex:
    """In-memory representation of a versioned, checksummed local RAG index."""

    def __init__(
        self,
        manifest: IndexManifest,
        chunks: list[ChunkRecord],
        embeddings: np.ndarray,
    ) -> None:
        if len(chunks) != manifest.chunk_count:
            raise ValueError("Chunk count mismatch with index manifest")
        if embeddings.shape != (len(chunks), manifest.embedding_dim):
            raise ValueError(
                f"Embeddings shape {embeddings.shape} does not match "
                f"({len(chunks)}, {manifest.embedding_dim})"
            )
        self.manifest = manifest
        self.chunks = chunks
        self.embeddings = embeddings.astype(np.float32, copy=False)
        self.bm25 = BM25Index.from_chunks(chunks)

    @classmethod
    def build(
        cls,
        *,
        corpus_id: str,
        strategy: ChunkStrategy,
        chunks: list[ChunkRecord],
        embedder: TextEmbedder,
    ) -> RagIndex:
        embeddings = embedder.embed([chunk.text for chunk in chunks])
        chunks_bytes = _serialize_chunks(chunks)
        chunks_sha = hashlib.sha256(chunks_bytes).hexdigest()
        emb_sha = hashlib.sha256(embeddings.tobytes()).hexdigest()
        short_hash = hashlib.sha256(
            f"{corpus_id}:{strategy}:{embedder.model}:{chunks_sha}".encode()
        ).hexdigest()[:12]
        manifest = IndexManifest(
            build_id=f"{corpus_id}-{strategy}-{short_hash}",
            corpus_id=corpus_id,
            strategy=strategy,
            embedding_model=embedder.model,
            embedding_dim=int(embeddings.shape[1]),
            chunk_count=len(chunks),
            chunks_sha256=chunks_sha,
            embeddings_sha256=emb_sha,
            created_at=datetime.now(UTC).isoformat(),
        )
        return cls(manifest=manifest, chunks=chunks, embeddings=embeddings)

    def save(self, index_dir: Path) -> Path:
        index_dir.mkdir(parents=True, exist_ok=True)
        chunks_bytes = _serialize_chunks(self.chunks)
        (index_dir / "chunks.json").write_bytes(chunks_bytes)
        np.save(index_dir / "embeddings.npy", self.embeddings)
        (index_dir / "manifest.json").write_text(
            self.manifest.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        return index_dir

    @classmethod
    def load(cls, index_dir: Path) -> RagIndex:
        manifest = IndexManifest.model_validate_json(
            (index_dir / "manifest.json").read_text(encoding="utf-8")
        )
        chunks_bytes = (index_dir / "chunks.json").read_bytes()
        chunks_sha = hashlib.sha256(chunks_bytes).hexdigest()
        if chunks_sha != manifest.chunks_sha256:
            raise ValueError(f"Chunk integrity mismatch in {index_dir}")

        raw_chunks = json.loads(chunks_bytes.decode("utf-8"))
        chunks = [ChunkRecord.model_validate(item) for item in raw_chunks]

        embeddings = np.load(index_dir / "embeddings.npy").astype(np.float32, copy=False)
        emb_sha = hashlib.sha256(embeddings.tobytes()).hexdigest()
        if emb_sha != manifest.embeddings_sha256:
            raise ValueError(f"Embedding integrity mismatch in {index_dir}")

        return cls(manifest=manifest, chunks=chunks, embeddings=embeddings)


def _serialize_chunks(chunks: list[ChunkRecord]) -> bytes:
    payload = [chunk.model_dump(mode="json") for chunk in chunks]
    return (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


class RagRetriever:
    """Executes BM25, Dense Cosine, Hybrid RRF, and Hybrid RRF + Rerank over a RagIndex."""

    def __init__(
        self,
        index: RagIndex,
        *,
        embedder: TextEmbedder | None = None,
        reranker: CrossEncoderReranker | None = None,
        rrf_k: int = 60,
        rerank_candidates: int = 15,
    ) -> None:
        self.index = index
        self.embedder = embedder
        self.reranker = reranker
        self.rrf_k = rrf_k
        self.rerank_candidates = rerank_candidates

    def retrieve(
        self,
        query: str,
        *,
        method: RetrievalMethod = "hybrid_rrf",
        top_k: int = 5,
        query_embedding: np.ndarray | None = None,
    ) -> list[RetrievedChunk]:
        if top_k <= 0:
            raise ValueError("top_k must be positive")
        n = len(self.index.chunks)
        if n == 0:
            return []

        bm25_scores: list[float] | None = None
        dense_scores: list[float] | None = None

        if method in {"bm25", "hybrid_rrf", "hybrid_rerank"}:
            bm25_scores = self.index.bm25.score_all(query)

        if method in {"dense", "hybrid_rrf", "hybrid_rerank"}:
            vec = query_embedding
            if vec is None:
                if self.embedder is None:
                    raise RuntimeError(f"Retrieval method {method!r} requires an embedder")
                vec = self.embedder.embed([query])[0]
            sims = self.index.embeddings @ vec.astype(np.float32, copy=False)
            dense_scores = [float(val) for val in sims]

        if method == "bm25":
            assert bm25_scores is not None
            order = sorted(range(n), key=lambda idx: (-bm25_scores[idx], idx))[:top_k]
            return [
                RetrievedChunk(
                    chunk=self.index.chunks[idx],
                    rank=rank,
                    score=bm25_scores[idx],
                    method="bm25",
                    bm25_score=bm25_scores[idx],
                )
                for rank, idx in enumerate(order, start=1)
            ]

        if method == "dense":
            assert dense_scores is not None
            order = sorted(range(n), key=lambda idx: (-dense_scores[idx], idx))[:top_k]
            return [
                RetrievedChunk(
                    chunk=self.index.chunks[idx],
                    rank=rank,
                    score=dense_scores[idx],
                    method="dense",
                    dense_score=dense_scores[idx],
                )
                for rank, idx in enumerate(order, start=1)
            ]

        assert bm25_scores is not None and dense_scores is not None
        rrf_scores = self._compute_rrf(bm25_scores, dense_scores)
        rrf_order = sorted(
            range(n),
            key=lambda idx: (-rrf_scores[idx], -dense_scores[idx], -bm25_scores[idx], idx),
        )

        if method == "hybrid_rrf":
            return [
                RetrievedChunk(
                    chunk=self.index.chunks[idx],
                    rank=rank,
                    score=rrf_scores[idx],
                    method="hybrid_rrf",
                    bm25_score=bm25_scores[idx],
                    dense_score=dense_scores[idx],
                    rrf_score=rrf_scores[idx],
                )
                for rank, idx in enumerate(rrf_order[:top_k], start=1)
            ]

        if self.reranker is None:
            raise RuntimeError("Retrieval method 'hybrid_rerank' requires a reranker")

        candidate_indices = rrf_order[: min(self.rerank_candidates, n)]
        candidate_texts = [self.index.chunks[idx].text for idx in candidate_indices]
        rerank_vals = self.reranker.score(query, candidate_texts)
        if len(rerank_vals) != len(candidate_indices):
            raise RuntimeError("Reranker returned mismatched score count")

        paired = sorted(
            zip(candidate_indices, rerank_vals, strict=True),
            key=lambda pair: (-pair[1], -rrf_scores[pair[0]], pair[0]),
        )[:top_k]

        return [
            RetrievedChunk(
                chunk=self.index.chunks[idx],
                rank=rank,
                score=r_score,
                method="hybrid_rerank",
                bm25_score=bm25_scores[idx],
                dense_score=dense_scores[idx],
                rrf_score=rrf_scores[idx],
                rerank_score=r_score,
            )
            for rank, (idx, r_score) in enumerate(paired, start=1)
        ]

    def _compute_rrf(self, bm25_scores: list[float], dense_scores: list[float]) -> list[float]:
        n = len(bm25_scores)
        bm25_order = sorted(range(n), key=lambda idx: (-bm25_scores[idx], idx))
        dense_order = sorted(range(n), key=lambda idx: (-dense_scores[idx], idx))

        scores = [0.0] * n
        for rank, idx in enumerate(bm25_order, start=1):
            # Only award lexical RRF rank when BM25 found at least one matching term.
            if bm25_scores[idx] > 0.0:
                scores[idx] += 1.0 / (self.rrf_k + rank)
        for rank, idx in enumerate(dense_order, start=1):
            scores[idx] += 1.0 / (self.rrf_k + rank)
        return scores
