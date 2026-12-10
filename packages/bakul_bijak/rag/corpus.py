"""Validated public RAG corpus and locked evaluation set loaders."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator


class CorpusError(ValueError):
    """Raised when the public RAG corpus manifest or evaluation set is invalid."""


def slugify_heading(text: str) -> str:
    """Return a deterministic lowercase ASCII anchor slug for a Markdown heading."""
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    if not slug:
        raise CorpusError(f"Heading produces an empty slug: {text!r}")
    return slug


class CorpusDocument(BaseModel):
    """Single approved public document listed in the corpus manifest."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    language: Literal["en", "ms"]
    title: str = Field(min_length=1, max_length=200)
    file_path: str = Field(min_length=1, max_length=300)
    public_url: str = Field(min_length=1, max_length=200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")

    @field_validator("public_url")
    @classmethod
    def check_public_url(cls, value: str) -> str:
        if not value.startswith("/") or value.startswith("//"):
            raise ValueError("public_url must be a site-relative path starting with '/'")
        return value


class CorpusManifest(BaseModel):
    """Manifest of approved public documents and integrity digests."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    corpus_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    approved_roots: list[str] = Field(min_length=1)
    documents: list[CorpusDocument] = Field(min_length=1)


class CorpusSection(BaseModel):
    """Heading-delimited section extracted from an approved corpus document."""

    model_config = ConfigDict(extra="forbid")

    section_id: str
    doc_id: str
    language: Literal["en", "ms"]
    title: str
    heading: str
    public_url: str
    text: str


class EvalCase(BaseModel):
    """Single locked test case in the Ask Bakul gold evaluation set."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=60, pattern=r"^[a-z0-9-]+$")
    category: Literal["methodology", "price_lookup", "out_of_scope"]
    language: Literal["en", "ms", "mixed"]
    query: str = Field(min_length=1, max_length=500)
    expected_intent: Literal[
        "methodology",
        "price_lookup",
        "clarify_item",
        "clarify_location",
        "item_not_found",
        "out_of_scope",
    ]
    expected_sections: list[str] = Field(default_factory=list)
    required_facts: list[str] = Field(default_factory=list)
    forbidden_claims: list[str] = Field(default_factory=list)
    expected_item_code: int | None = Field(default=None, gt=0)
    expected_candidate_codes: list[int] = Field(default_factory=list)
    expected_location_query: str | None = None


class EvalSet(BaseModel):
    """Frozen gold evaluation dataset authored before retrieval tuning."""

    model_config = ConfigDict(extra="forbid")

    version: Literal[1]
    eval_set_id: str = Field(min_length=1, max_length=100, pattern=r"^[a-z0-9-]+$")
    frozen_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    description: str = Field(min_length=1, max_length=500)
    cases: list[EvalCase] = Field(min_length=1)


def _is_within_root(target: Path, root: Path) -> bool:
    return target == root or target.is_relative_to(root)


def extract_sections(doc: CorpusDocument, content: str) -> list[CorpusSection]:
    """Split a Markdown document into deterministic heading-anchored sections."""
    lines = content.splitlines()
    doc_heading = doc.title
    current_heading: str | None = None
    body_lines: list[str] = []
    raw_sections: list[tuple[str, str]] = []

    for line in lines:
        if line.startswith("# ") and not line.startswith("## "):
            doc_heading = line[2:].strip() or doc.title
            continue
        if line.startswith("## "):
            if current_heading is not None:
                raw_sections.append((current_heading, "\n".join(body_lines).strip()))
            current_heading = line[3:].strip()
            body_lines = []
            continue
        body_lines.append(line)

    if current_heading is not None:
        raw_sections.append((current_heading, "\n".join(body_lines).strip()))
    elif lines:
        overview = "\n".join(line for line in lines if not line.startswith("# ")).strip()
        if overview:
            raw_sections.append(("Overview", overview))

    if not raw_sections:
        raise CorpusError(f"Document {doc.doc_id} yielded no sections")

    seen_ids: set[str] = set()
    sections: list[CorpusSection] = []
    for heading, body in raw_sections:
        if not body:
            raise CorpusError(f"Empty section {heading!r} in document {doc.doc_id}")
        slug = slugify_heading(heading)
        section_id = f"{doc.doc_id}#{slug}"
        if section_id in seen_ids:
            raise CorpusError(f"Duplicate section ID {section_id}")
        seen_ids.add(section_id)
        sections.append(
            CorpusSection(
                section_id=section_id,
                doc_id=doc.doc_id,
                language=doc.language,
                title=doc_heading,
                heading=heading,
                public_url=doc.public_url,
                text=f"{doc_heading} — {heading}\n\n{body}",
            )
        )
    return sections


def load_corpus_manifest(
    manifest_path: Path, repo_root: Path
) -> tuple[CorpusManifest, list[CorpusSection]]:
    """Load, path-check, hash-verify, and section-parse the approved public corpus."""
    resolved_root = repo_root.resolve()
    raw = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    manifest = CorpusManifest.model_validate(raw)

    approved = [(resolved_root / rel).resolve() for rel in manifest.approved_roots]
    for root in approved:
        if not _is_within_root(root, resolved_root):
            raise CorpusError(f"Approved root escapes repository: {root}")

    seen_docs: set[str] = set()
    all_sections: list[CorpusSection] = []
    for doc in manifest.documents:
        if doc.doc_id in seen_docs:
            raise CorpusError(f"Duplicate doc_id: {doc.doc_id}")
        seen_docs.add(doc.doc_id)

        target = (resolved_root / doc.file_path).resolve()
        if not any(_is_within_root(target, root) for root in approved):
            raise CorpusError(f"Document outside approved roots: {doc.file_path}")
        if not target.is_file():
            raise CorpusError(f"Missing corpus file: {doc.file_path}")

        raw_bytes = target.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if digest != doc.sha256:
            raise CorpusError(
                f"SHA-256 mismatch for {doc.file_path}: expected {doc.sha256}, got {digest}"
            )
        all_sections.extend(extract_sections(doc, raw_bytes.decode("utf-8")))

    return manifest, all_sections


def load_eval_set(
    eval_path: Path, sections: list[CorpusSection], translations_path: Path
) -> EvalSet:
    """Load and cross-verify the frozen evaluation set against corpus sections and items."""
    eval_set = EvalSet.model_validate(json.loads(eval_path.read_text(encoding="utf-8")))
    section_ids = {section.section_id for section in sections}
    item_codes = {
        entry["item_code"]
        for entry in json.loads(translations_path.read_text(encoding="utf-8"))
    }

    seen_ids: set[str] = set()
    for case in eval_set.cases:
        if case.id in seen_ids:
            raise CorpusError(f"Duplicate eval case ID: {case.id}")
        seen_ids.add(case.id)

        if case.category == "methodology":
            if case.expected_intent != "methodology" or not case.expected_sections:
                raise CorpusError(f"Methodology case {case.id} must define expected_sections")
            missing = [sid for sid in case.expected_sections if sid not in section_ids]
            if missing:
                raise CorpusError(f"Case {case.id} references unknown section(s): {missing}")

        if case.expected_item_code is not None and case.expected_item_code not in item_codes:
            raise CorpusError(
                f"Case {case.id} references unknown item_code {case.expected_item_code}"
            )
        unknown_candidates = [c for c in case.expected_candidate_codes if c not in item_codes]
        if unknown_candidates:
            raise CorpusError(
                f"Case {case.id} references unknown candidate codes: {unknown_candidates}"
            )

    return eval_set
