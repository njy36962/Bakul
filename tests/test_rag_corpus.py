"""Integrity and schema checks for the Phase 1 public RAG corpus and gold eval set."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path

import pytest
import yaml

from bakul_bijak.rag.corpus import (
    CorpusDocument,
    CorpusError,
    extract_sections,
    load_corpus_manifest,
    load_eval_set,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_checked_in_corpus_and_eval_set_are_valid_and_locked():
    manifest, sections = load_corpus_manifest(
        REPO_ROOT / "configs/rag/corpus.yaml", REPO_ROOT
    )
    assert manifest.corpus_id == "bakul-bijak-public-v1"
    assert len(manifest.documents) == 7
    assert {doc.language for doc in manifest.documents} == {"en", "ms"}
    assert len(sections) >= 35

    eval_set = load_eval_set(
        REPO_ROOT / "configs/rag/eval_set.json",
        sections,
        REPO_ROOT / "configs/item_translations.json",
    )
    assert eval_set.eval_set_id == "bakul-rag-gold-v1"
    assert len(eval_set.cases) == 72

    counts = Counter(case.category for case in eval_set.cases)
    assert counts == {"methodology": 30, "price_lookup": 24, "out_of_scope": 18}

    languages = Counter(case.language for case in eval_set.cases)
    assert languages["en"] >= 30
    assert languages["ms"] >= 20
    assert languages["mixed"] >= 6


def test_tampered_corpus_file_fails_sha256_check(tmp_path):
    doc_path = tmp_path / "corpus" / "guide.md"
    doc_path.parent.mkdir(parents=True)
    doc_path.write_text("# Guide\n\n## Rule\n\nValid text.\n", encoding="utf-8")

    manifest_path = tmp_path / "corpus.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "corpus_id": "test-corpus",
                "approved_roots": ["corpus"],
                "documents": [
                    {
                        "doc_id": "guide-en",
                        "language": "en",
                        "title": "Guide",
                        "file_path": "corpus/guide.md",
                        "public_url": "/about-data",
                        "sha256": "0" * 64,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CorpusError, match="SHA-256 mismatch"):
        load_corpus_manifest(manifest_path, tmp_path)


def test_document_outside_approved_roots_is_rejected(tmp_path):
    secret = tmp_path / "secret.md"
    secret.write_text("# Secret\n\n## Note\n\nInternal.\n", encoding="utf-8")
    digest = hashlib.sha256(secret.read_bytes()).hexdigest()

    manifest_path = tmp_path / "corpus.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "corpus_id": "test-corpus",
                "approved_roots": ["corpus"],
                "documents": [
                    {
                        "doc_id": "secret-doc",
                        "language": "en",
                        "title": "Secret",
                        "file_path": "secret.md",
                        "public_url": "/about-data",
                        "sha256": digest,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(CorpusError, match="outside approved roots"):
        load_corpus_manifest(manifest_path, tmp_path)


def test_duplicate_heading_slugs_are_rejected():
    doc = CorpusDocument(
        doc_id="dup-doc",
        language="en",
        title="Dup",
        file_path="corpus/dup.md",
        public_url="/about-data",
        sha256="a" * 64,
    )
    with pytest.raises(CorpusError, match="Duplicate section ID"):
        extract_sections(doc, "# Dup\n\n## Same\n\nOne.\n\n## Same\n\nTwo.\n")


def test_eval_set_rejects_unknown_sections_and_item_codes(tmp_path):
    doc_path = tmp_path / "corpus" / "guide.md"
    doc_path.parent.mkdir(parents=True)
    doc_path.write_text("# Guide\n\n## Rule\n\nValid text.\n", encoding="utf-8")
    digest = hashlib.sha256(doc_path.read_bytes()).hexdigest()

    manifest_path = tmp_path / "corpus.yaml"
    manifest_path.write_text(
        yaml.safe_dump(
            {
                "version": 1,
                "corpus_id": "test-corpus",
                "approved_roots": ["corpus"],
                "documents": [
                    {
                        "doc_id": "guide-en",
                        "language": "en",
                        "title": "Guide",
                        "file_path": "corpus/guide.md",
                        "public_url": "/about-data",
                        "sha256": digest,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    _, sections = load_corpus_manifest(manifest_path, tmp_path)
    translations = tmp_path / "translations.json"
    translations.write_text(json.dumps([{"item_code": 1}]), encoding="utf-8")

    bad_section_eval = tmp_path / "bad_section.json"
    bad_section_eval.write_text(
        json.dumps(
            {
                "version": 1,
                "eval_set_id": "bad",
                "frozen_on": "2026-12-10",
                "description": "bad section",
                "cases": [
                    {
                        "id": "m-1",
                        "category": "methodology",
                        "language": "en",
                        "query": "Q?",
                        "expected_intent": "methodology",
                        "expected_sections": ["guide-en#missing"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorpusError, match="unknown section"):
        load_eval_set(bad_section_eval, sections, translations)

    bad_item_eval = tmp_path / "bad_item.json"
    bad_item_eval.write_text(
        json.dumps(
            {
                "version": 1,
                "eval_set_id": "bad",
                "frozen_on": "2026-12-10",
                "description": "bad item",
                "cases": [
                    {
                        "id": "p-1",
                        "category": "price_lookup",
                        "language": "en",
                        "query": "Price?",
                        "expected_intent": "price_lookup",
                        "expected_item_code": 999999,
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(CorpusError, match="unknown item_code"):
        load_eval_set(bad_item_eval, sections, translations)
