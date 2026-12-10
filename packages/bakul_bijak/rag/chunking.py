"""Deterministic chunking strategies for the approved Bakul Bijak public RAG corpus."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from bakul_bijak.rag.corpus import (
    CorpusDocument,
    CorpusError,
    CorpusManifest,
    CorpusSection,
    extract_sections,
    load_corpus_manifest,
)

ChunkStrategy = Literal["fixed_256_40", "heading_aware"]

_TOKEN_RE = re.compile(r"\S+")


class ChunkRecord(BaseModel):
    """Single deterministic indexed chunk with stable public citation metadata."""

    model_config = ConfigDict(extra="forbid")

    chunk_id: str = Field(min_length=1, max_length=200)
    strategy: ChunkStrategy
    doc_id: str = Field(min_length=1, max_length=100)
    section_id: str = Field(min_length=1, max_length=180)
    section_ids: list[str] = Field(min_length=1)
    language: Literal["en", "ms"]
    title: str = Field(min_length=1, max_length=200)
    heading: str = Field(min_length=1, max_length=200)
    public_url: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1)
    token_count: int = Field(gt=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


def count_tokens(text: str) -> int:
    """Count deterministic whitespace-delimited tokens."""
    return len(_TOKEN_RE.findall(text))


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def chunk_heading_aware(
    sections: list[CorpusSection],
    *,
    max_tokens: int = 400,
) -> list[ChunkRecord]:
    """Build heading-aware chunks preserving exact section anchors and breadcrumbs."""
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")

    chunks: list[ChunkRecord] = []
    for section in sections:
        header = f"{section.title} — {section.heading}"
        body = section.text
        if body.startswith(f"{header}\n\n"):
            body = body[len(header) + 2 :]

        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", body) if p.strip()]
        if not paragraphs:
            raise CorpusError(f"Section {section.section_id} has no paragraph text")

        grouped: list[str] = []
        current: list[str] = []
        header_tokens = count_tokens(header)
        current_tokens = header_tokens

        for para in paragraphs:
            para_tokens = count_tokens(para)
            if current and current_tokens + para_tokens > max_tokens:
                grouped.append(f"{header}\n\n" + "\n\n".join(current))
                current = [para]
                current_tokens = header_tokens + para_tokens
            else:
                current.append(para)
                current_tokens += para_tokens
        if current:
            grouped.append(f"{header}\n\n" + "\n\n".join(current))

        for idx, text in enumerate(grouped):
            chunks.append(
                ChunkRecord(
                    chunk_id=f"heading_aware:{section.section_id}:{idx}",
                    strategy="heading_aware",
                    doc_id=section.doc_id,
                    section_id=section.section_id,
                    section_ids=[section.section_id],
                    language=section.language,
                    title=section.title,
                    heading=section.heading,
                    public_url=section.public_url,
                    text=text,
                    token_count=count_tokens(text),
                    sha256=_sha256_text(text),
                )
            )
    return chunks


def chunk_fixed_window(
    manifest: CorpusManifest,
    repo_root: Path,
    *,
    window_tokens: int = 256,
    overlap_tokens: int = 40,
) -> list[ChunkRecord]:
    """Build deterministic sliding-window chunks across each approved document."""
    if window_tokens <= 0:
        raise ValueError("window_tokens must be positive")
    if overlap_tokens < 0 or overlap_tokens >= window_tokens:
        raise ValueError("overlap_tokens must be >= 0 and < window_tokens")

    resolved_root = repo_root.resolve()
    step = window_tokens - overlap_tokens
    chunks: list[ChunkRecord] = []

    for doc in manifest.documents:
        target = (resolved_root / doc.file_path).resolve()
        content = target.read_text(encoding="utf-8")
        sections = extract_sections(doc, content)
        chunks.extend(
            _chunk_document_fixed_window(
                doc=doc,
                sections=sections,
                window_tokens=window_tokens,
                step=step,
            )
        )

    return chunks


def _chunk_document_fixed_window(
    *,
    doc: CorpusDocument,
    sections: list[CorpusSection],
    window_tokens: int,
    step: int,
) -> list[ChunkRecord]:
    """Slide a fixed token window over a single document while tracking covered sections."""
    token_stream: list[tuple[str, CorpusSection]] = []
    for section in sections:
        for token in _TOKEN_RE.findall(section.text):
            token_stream.append((token, section))

    if not token_stream:
        raise CorpusError(f"Document {doc.doc_id} yielded no tokens")

    chunks: list[ChunkRecord] = []
    total = len(token_stream)
    start = 0
    idx = 0

    while start < total:
        end = min(start + window_tokens, total)
        window = token_stream[start:end]
        text = " ".join(tok for tok, _ in window)

        counts: Counter[str] = Counter()
        section_map: dict[str, CorpusSection] = {}
        for _, sec in window:
            counts[sec.section_id] += 1
            section_map[sec.section_id] = sec

        # Order covered sections by descending token overlap (ties preserve document order).
        ordered_section_ids = sorted(
            counts.keys(),
            key=lambda sid: -counts[sid],
        )
        primary = section_map[ordered_section_ids[0]]

        chunks.append(
            ChunkRecord(
                chunk_id=f"fixed_256_40:{doc.doc_id}:{idx}",
                strategy="fixed_256_40",
                doc_id=doc.doc_id,
                section_id=primary.section_id,
                section_ids=ordered_section_ids,
                language=doc.language,
                title=primary.title,
                heading=primary.heading,
                public_url=doc.public_url,
                text=text,
                token_count=len(window),
                sha256=_sha256_text(text),
            )
        )
        idx += 1
        if end == total:
            break
        start += step

    return chunks


def build_chunks(
    manifest_path: Path,
    repo_root: Path,
    strategy: ChunkStrategy,
) -> tuple[CorpusManifest, list[ChunkRecord]]:
    """Load the verified corpus manifest and emit chunks for the requested strategy."""
    manifest, sections = load_corpus_manifest(manifest_path, repo_root)
    if strategy == "heading_aware":
        return manifest, chunk_heading_aware(sections)
    if strategy == "fixed_256_40":
        return manifest, chunk_fixed_window(manifest, repo_root)
    raise ValueError(f"Unsupported chunking strategy: {strategy}")
