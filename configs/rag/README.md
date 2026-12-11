# Bakul Bijak Public RAG Corpus & Evaluation Set

This directory contains the approved, shopper-facing knowledge corpus and the
locked gold evaluation set for Ask Bakul.

## Contents

- `corpus.yaml` — Versioned manifest pinning every approved document path,
  language (`en` or `ms`), public in-app link (`public_url`), and SHA-256 hash.
- `corpus/*.md` — Bilingual (English and Bahasa Melayu) product guide,
  methodology, basket, nearby-filter, attribution, privacy, and scope
  documentation.
- `retrieval.yaml` — Embedding model, chunking, and hybrid retrieval settings.
- `eval_set.json` — Frozen 72-query gold evaluation dataset (`bakul-rag-gold-v1`)
  authored before retrieval tuning or prompt optimization:
  - **30 methodology Q&A** (English, Bahasa Melayu, and mixed-language)
  - **24 one-item price lookup queries** (exact, code-based, state/district,
    ambiguous item/location clarifications, and missing-item cases)
  - **18 out-of-scope & adversarial queries** (forecasts, live stock, multi-item
    baskets, general web questions, and prompt-injection attempts)

## Section IDs & Integrity

Every Markdown `##` heading produces a stable section ID `<doc_id>#<slug>` (or
`<doc_id>#overview` when a document has no `##` headings). Loaders in
`packages/bakul_bijak/rag/corpus.py` verify path confinement within
`approved_roots`, exact file SHA-256 digests, valid section references, and valid
item codes against `configs/item_translations.json`.
