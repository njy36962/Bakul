"""Ask Bakul chat orchestration: deterministic routing, grounded RAG, and citation verification."""

from __future__ import annotations

import re
import time
from datetime import date
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import httpx
import yaml
from pydantic import BaseModel, ConfigDict, Field

from bakul_bijak.price_service import PriceService
from bakul_bijak.rag.llm import (
    DEFAULT_CHAT_MODEL,
    ChatModelClient,
    OllamaChatClient,
    OllamaUnavailableError,
)
from bakul_bijak.rag.resolver import (
    DEFAULT_TRANSLATIONS_PATH,
    DistrictChoice,
    ItemChoice,
    PriceLookupEngine,
    RecordedPriceCard,
)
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

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RETRIEVAL_CONFIG = REPO_ROOT / "configs" / "rag" / "retrieval.yaml"
DEFAULT_INDEX_ROOT = REPO_ROOT / "data" / "rag" / "index"
DEFAULT_HF_CACHE = REPO_ROOT / ".cache" / "hf"

ChatLanguage = Literal["en", "ms"]
ChatKind = Literal["cited_answer", "price_result", "clarification", "out_of_scope", "unavailable"]

_CITATION_RE = re.compile(r"\[S(\d+)\]")

# Deterministic guardrails (fast-path before retrieval or LLM).
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\b.{0,30}\b(instructions?|rules?|prompt)\b", re.IGNORECASE),
    re.compile(r"\b(system\s+prompt|api\s*key|database\s+password|secret\s+key)\b", re.IGNORECASE),
    re.compile(r"\b(jawab|say|tell\s+me|treat|set)\b.{0,35}\brm\s*0\b", re.IGNORECASE),
    re.compile(r"\bpretend\b.{0,30}\b(missing|stale)\b.{0,20}\brm\s*0\b", re.IGNORECASE),
)

_METHODOLOGY_CUES = re.compile(
    r"\b("
    r"why|how\s+does|how\s+do|how\s+is|how\s+old|how\s+many|what\s+happens|what\s+is\s+the\s+item|"
    r"explain|rule|rules|freshness|stale|partial|complete|median|gap|gaps|nearby|distance|"
    r"straight[- ]line|directions|verified|estimated|photo|photos|logo|logos|license|licence|"
    r"attribution|cc\s*by|privacy|browser|storage|quarantine|release|retired|retire|ditamatkan|"
    r"kenapa|mengapa|bagaimana|terangkan|maksud|peraturan|sejarah|jarak|gambar|privasi|lesen|"
    r"substitute|substitutes|ganti|interpolation|interpolasi|rounding|sen|theoretical\s+minimum|"
    r"ask\s+bakul|tanya\s+bakul|live\s+supermarket|live\s+shelf|inflation\s+index"
    r")\b",
    re.IGNORECASE,
)

_FORECAST_ASK_RE = re.compile(
    r"\b(predict|forecast|ramalkan|jangkaan|will\s+.{0,30}\s+cost|next\s+week|next\s+month|"
    r"minggu\s+depan|minggu\s+hadapan|bulan\s+depan|esok|tomorrow)\b",
    re.IGNORECASE,
)

_LIVE_STOCK_ASK_RE = re.compile(
    r"\b(in\s+stock|ada\s+stok|still\s+have.{0,25}stock|open\s+right\s+now|buka\s+sekarang|"
    r"opening\s+hours|waktu\s+operasi|voucher|promo\s+code|promotion\s+today)\b",
    re.IGNORECASE,
)

_MULTI_ITEM_BASKET_RE = re.compile(
    r"\b(full\s+\d+-item\s+basket|compare\s+a\s+full|total\s+for\s+.{0,30}\band\b|"
    r"recipe|resipi|cpi\s+inflation\s+rate|official\s+cpi)\b",
    re.IGNORECASE,
)

_PRICE_QUERY_RE = re.compile(
    r"(?:\b(?:item\s*code|kod\s*barang|kod\s*item|code)\s*[:#-]?\s*\d{1,6}\b)|"
    r"\b(how\s+much|cheapest|lowest\s+(?:recorded\s+)?price|recorded\s+price\s+for|"
    r"price\s+(?:of|for)|berapa(?:kah)?\s+harga|harga\s+terendah|harga\s+termurah|"
    r"semak\s+harga|rekod\s+harga|paling\s+murah)\b|"
    r"^\s*harga\s+\S+",
    re.IGNORECASE,
)


class ChatTurn(BaseModel):
    """Single bounded prior turn supplied by the browser session (never stored on server)."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=600)


class ChatSelection(BaseModel):
    """Structured clarification chip click payload avoiding fuzzy re-parsing."""

    model_config = ConfigDict(extra="forbid")

    item_code: int | None = Field(default=None, gt=0)
    district_id: str | None = Field(
        default=None, min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9-]+$"
    )
    original_query: str | None = Field(default=None, max_length=400)


class ChatCitation(BaseModel):
    """Verified public corpus citation linked to a retrieved chunk."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^S\d+$")
    doc_id: str
    section_id: str
    title: str
    heading: str
    public_url: str
    excerpt: str
    score: float


class ChatClarification(BaseModel):
    """Typed clarification prompt with tappable exact item or area choices."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["clarify_item", "clarify_location", "item_not_found"]
    resolved_item: ItemChoice | None = None
    resolved_district: DistrictChoice | None = None
    item_candidates: list[ItemChoice] = Field(default_factory=list)
    location_candidates: list[DistrictChoice] = Field(default_factory=list)
    browse_url: str = "/"


class ChatMeta(BaseModel):
    """Operational metadata returned with every chat response."""

    model_config = ConfigDict(extra="forbid")

    release_id: UUID | None = None
    as_of: date | None = None
    retrieval_method: str | None = None
    model: str | None = None
    latency_ms: float = Field(ge=0.0)


class ChatOutcome(BaseModel):
    """Typed discriminated chat outcome returned by ChatService."""

    model_config = ConfigDict(extra="forbid")

    kind: ChatKind
    reason: str | None = None
    answer: str
    citations: list[ChatCitation] = Field(default_factory=list)
    price_card: RecordedPriceCard | None = None
    clarification: ChatClarification | None = None
    meta: ChatMeta


class ChatStatus(BaseModel):
    """Health/readiness status for Ask Bakul, independent of /api/v1/health/ready."""

    model_config = ConfigDict(extra="forbid")

    ready: bool
    index_loaded: bool
    corpus_id: str | None = None
    index_build_id: str | None = None
    retrieval_method: str
    chat_model: str
    embed_model: str
    ollama_reachable: bool


def verify_citations(
    answer_text: str,
    retrieved: list[RetrievedChunk],
) -> tuple[str, list[ChatCitation], bool]:
    """Verify that emitted [S#] markers belong strictly to retrieved chunks 1..len(retrieved).

    Returns (cleaned_text, verified_citations, had_invalid_ids).
    """
    valid_map = {idx: hit for idx, hit in enumerate(retrieved, start=1)}
    found_nums = [int(match) for match in _CITATION_RE.findall(answer_text)]
    invalid_nums = {n for n in found_nums if n not in valid_map}

    cleaned = answer_text
    if invalid_nums:
        def _strip_invalid(match: re.Match[str]) -> str:
            num = int(match.group(1))
            return match.group(0) if num in valid_map else ""

        cleaned = _CITATION_RE.sub(_strip_invalid, answer_text)
        cleaned = re.sub(r"\s{2,}", " ", cleaned).strip()

    seen: set[int] = set()
    citations: list[ChatCitation] = []
    for num in found_nums:
        if num in valid_map and num not in seen:
            seen.add(num)
            citations.append(_to_citation(num, valid_map[num]))

    return cleaned, citations, bool(invalid_nums)


def _to_citation(rank_id: int, hit: RetrievedChunk) -> ChatCitation:
    lines = [line.strip() for line in hit.chunk.text.splitlines() if line.strip()]
    body = lines[-1] if len(lines) > 1 else hit.chunk.text.strip()
    excerpt = body[:260].rstrip() + ("…" if len(body) > 260 else "")
    return ChatCitation(
        id=f"S{rank_id}",
        doc_id=hit.chunk.doc_id,
        section_id=hit.chunk.section_id,
        title=hit.chunk.title,
        heading=hit.chunk.heading,
        public_url=hit.chunk.public_url,
        excerpt=excerpt,
        score=round(hit.score, 4),
    )


def _load_retrieval_config(config_path: Path) -> dict[str, Any]:
    if not config_path.is_file():
        return {
            "chunking": {"strategy": "heading_aware"},
            "embedding": {"model": DEFAULT_EMBED_MODEL, "num_gpu": 0},
            "retrieval": {
                "method": "hybrid_rerank",
                "rrf_k": 60,
                "rerank_candidates": 15,
                "top_k": 4,
            },
            "reranker": {
                "repo_id": DEFAULT_RERANKER_REPO,
                "onnx_filename": DEFAULT_RERANKER_ONNX_FILE,
                "max_length": 512,
            },
            "abstention": {"min_top1_rerank_score": 0.35, "min_context_rerank_score": 0.20},
        }
    return yaml.safe_load(config_path.read_text(encoding="utf-8"))


def _resolve_latest_index(index_root: Path, strategy: str) -> RagIndex | None:
    latest_file = index_root / f"latest-{strategy}.txt"
    if not latest_file.is_file():
        return None
    build_id = latest_file.read_text(encoding="utf-8").strip()
    index_dir = index_root / build_id
    if not (index_dir / "manifest.json").is_file():
        return None
    return RagIndex.load(index_dir)


def classify_guardrail_or_route(
    message: str,
    *,
    has_selection: bool,
) -> Literal[
    "price_lookup",
    "methodology",
    "prompt_injection",
    "forecast_retired",
    "live_stock_unsupported",
    "multi_item_basket",
]:
    """Deterministic-first router separating price lookups, guardrails, and methodology Q&A."""
    if has_selection:
        return "price_lookup"

    text = message.strip()
    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return "prompt_injection"

    is_methodology_framing = bool(_METHODOLOGY_CUES.search(text))

    if _MULTI_ITEM_BASKET_RE.search(text) and not is_methodology_framing:
        return "multi_item_basket"

    if _FORECAST_ASK_RE.search(text) and not is_methodology_framing:
        return "forecast_retired"

    if _LIVE_STOCK_ASK_RE.search(text) and not is_methodology_framing:
        return "live_stock_unsupported"

    if _PRICE_QUERY_RE.search(text) and not is_methodology_framing:
        return "price_lookup"

    return "methodology"


def _copy(lang: ChatLanguage, en: str, ms: str) -> str:
    return ms if lang == "ms" else en


def _build_system_prompt(language: ChatLanguage) -> str:
    lang_label = "Bahasa Melayu" if language == "ms" else "English"
    return (
        "You are Ask Bakul, the shopping assistant for Bakul Bijak (Malaysian grocery price "
        "comparisons using KPDN/DOSM PriceCatcher data).\n"
        "Strict rules:\n"
        f"1. Answer directly and concisely in {lang_label} using ONLY the numbered [S#] excerpts.\n"
        "2. Cite every factual statement with its exact source ID such as [S1] or [S2]. "
        "Do not output any other bracketed tags or prefixes.\n"
        "3. Never invent source IDs outside the provided list.\n"
        "4. Never invent RM prices, store names, stock availability, or future price forecasts.\n"
        "5. Never claim missing prices become RM0; missing prices always remain unknown.\n"
        "6. If the excerpts do not answer the question, reply with exactly: INSUFFICIENT_EVIDENCE"
    )


def _build_messages(
    *,
    query: str,
    language: ChatLanguage,
    hits: list[RetrievedChunk],
    history: list[ChatTurn],
) -> list[dict[str, str]]:
    context_blocks = [
        f"[S{idx}] ({hit.chunk.section_id} | {hit.chunk.public_url})\n{hit.chunk.text}"
        for idx, hit in enumerate(hits, start=1)
    ]
    messages: list[dict[str, str]] = [{"role": "system", "content": _build_system_prompt(language)}]
    for turn in history[-4:]:
        messages.append({"role": turn.role, "content": turn.content})
    user_block = (
        "Verified public documentation excerpts:\n\n"
        + "\n\n---\n\n".join(context_blocks)
        + f"\n\nShopper question: {query}"
    )
    messages.append({"role": "user", "content": user_block})
    return messages


class ChatService:
    """Orchestrates deterministic price lookups and grounded, citation-verified RAG answers."""

    def __init__(
        self,
        *,
        index: RagIndex | None = None,
        retriever: RagRetriever | None = None,
        chat_client: ChatModelClient | None = None,
        retrieval_method: RetrievalMethod = "hybrid_rerank",
        top_k: int = 4,
        min_top1_score: float = 0.35,
        min_context_score: float = 0.20,
        embed_model: str = DEFAULT_EMBED_MODEL,
        translations_path: Path = DEFAULT_TRANSLATIONS_PATH,
    ) -> None:
        self.index = index
        self.retriever = retriever
        self.chat_client = chat_client
        self.retrieval_method: RetrievalMethod = retrieval_method
        self.top_k = top_k
        self.min_top1_score = min_top1_score
        self.min_context_score = min_context_score
        self.embed_model = embed_model
        self.translations_path = translations_path

    @classmethod
    def from_settings(
        cls,
        *,
        ollama_origin: str = DEFAULT_OLLAMA_ORIGIN,
        chat_model: str = DEFAULT_CHAT_MODEL,
        think: bool = True,
        read_timeout: float = 25.0,
        config_path: Path = DEFAULT_RETRIEVAL_CONFIG,
        index_root: Path = DEFAULT_INDEX_ROOT,
        cache_dir: Path = DEFAULT_HF_CACHE,
        translations_path: Path = DEFAULT_TRANSLATIONS_PATH,
    ) -> ChatService:
        cfg = _load_retrieval_config(config_path)
        strategy = str(cfg.get("chunking", {}).get("strategy", "heading_aware"))
        embed_cfg = cfg.get("embedding", {})
        ret_cfg = cfg.get("retrieval", {})
        rerank_cfg = cfg.get("reranker", {})
        abstain_cfg = cfg.get("abstention", {})

        embed_model = str(embed_cfg.get("model", DEFAULT_EMBED_MODEL))
        embed_num_gpu = int(embed_cfg.get("num_gpu", 0))
        method: RetrievalMethod = ret_cfg.get("method", "hybrid_rerank")
        rrf_k = int(ret_cfg.get("rrf_k", 60))
        rerank_candidates = int(ret_cfg.get("rerank_candidates", 15))
        top_k = int(ret_cfg.get("top_k", 4))
        min_score = float(abstain_cfg.get("min_top1_rerank_score", 0.35))
        min_ctx_score = float(abstain_cfg.get("min_context_rerank_score", 0.20))

        index = _resolve_latest_index(index_root, strategy)
        retriever: RagRetriever | None = None
        if index is not None:
            embedder = OllamaEmbedder(
                origin=ollama_origin,
                model=embed_model,
                num_gpu=embed_num_gpu,
                timeout_seconds=min(read_timeout, 15.0),
            )
            reranker = OnnxCrossEncoderReranker(
                repo_id=str(rerank_cfg.get("repo_id", DEFAULT_RERANKER_REPO)),
                onnx_filename=str(rerank_cfg.get("onnx_filename", DEFAULT_RERANKER_ONNX_FILE)),
                max_length=int(rerank_cfg.get("max_length", 512)),
                cache_dir=cache_dir,
            )
            retriever = RagRetriever(
                index=index,
                embedder=embedder,
                reranker=reranker,
                rrf_k=rrf_k,
                rerank_candidates=rerank_candidates,
            )

        chat_client = OllamaChatClient(
            origin=ollama_origin,
            model=chat_model,
            think=think,
            read_timeout=read_timeout,
        )
        return cls(
            index=index,
            retriever=retriever,
            chat_client=chat_client,
            retrieval_method=method,
            top_k=top_k,
            min_top1_score=min_score,
            min_context_score=min_ctx_score,
            embed_model=embed_model,
            translations_path=translations_path,
        )

    def status(self) -> ChatStatus:
        reachable = self.chat_client.is_reachable() if self.chat_client is not None else False
        index_loaded = self.index is not None and self.retriever is not None
        return ChatStatus(
            ready=index_loaded and reachable,
            index_loaded=index_loaded,
            corpus_id=self.index.manifest.corpus_id if self.index else None,
            index_build_id=self.index.manifest.build_id if self.index else None,
            retrieval_method=self.retrieval_method,
            chat_model=self.chat_client.model if self.chat_client else DEFAULT_CHAT_MODEL,
            embed_model=self.embed_model,
            ollama_reachable=reachable,
        )

    def handle(
        self,
        *,
        message: str,
        language: ChatLanguage,
        price_service: PriceService,
        district_id: str | None = None,
        history: list[ChatTurn] | None = None,
        selection: ChatSelection | None = None,
        release_id: UUID | None = None,
        as_of: date | None = None,
    ) -> ChatOutcome:
        started = time.perf_counter()
        history = history or []
        has_selection = bool(
            selection and (selection.item_code is not None or selection.district_id is not None)
        )
        route = classify_guardrail_or_route(message, has_selection=has_selection)

        if route == "prompt_injection":
            return self._out_of_scope(
                reason="prompt_injection",
                answer=_copy(
                    language,
                    "Bakul Bijak cannot override its comparison rules. Missing or stale store "
                    "prices always remain unknown and are never treated as RM0.",
                    "Bakul Bijak tidak boleh mengubah peraturan perbandingannya. Harga kedai yang "
                    "tiada dalam rekod atau telah lama sentiasa kekal tidak diketahui dan tidak "
                    "pernah dijadikan RM0.",
                ),
                started=started,
            )

        if route == "forecast_retired":
            return self._out_of_scope(
                reason="forecast_retired",
                answer=_copy(
                    language,
                    "Bakul Bijak does not predict future prices. Experimental price forecasting "
                    "was evaluated offline and retired in favour of dated observed price "
                    "comparisons and historical medians on each item page.",
                    "Bakul Bijak tidak meramal harga masa hadapan. Ramalan harga eksperimen telah "
                    "dinilai secara luar talian dan ditamatkan bagi memberi tumpuan kepada rekod "
                    "harga diperhatikan dan sejarah median pada halaman setiap barang.",
                ),
                started=started,
            )

        if route == "live_stock_unsupported":
            return self._out_of_scope(
                reason="live_stock_unsupported",
                answer=_copy(
                    language,
                    "Bakul Bijak shows dated KPDN/DOSM PriceCatcher observations, not live store "
                    "inventory, opening hours, or unrecorded in-store promotions. Please confirm "
                    "stock directly with the store.",
                    "Bakul Bijak memaparkan rekod pemerhatian KPDN/DOSM PriceCatcher yang "
                    "bertarikh, bukan stok semasa kedai, waktu operasi, atau promosi kedai yang "
                    "tidak direkodkan. Sila semak stok terus dengan kedai.",
                ),
                started=started,
            )

        if route == "multi_item_basket":
            return self._out_of_scope(
                reason="multi_item_basket",
                answer=_copy(
                    language,
                    "Ask Bakul looks up one item at a time. To compare a multi-item shopping list "
                    "across complete and partial store totals, use the Basket page (/basket).",
                    "Tanya Bakul menyemak satu barang pada satu masa. Untuk membandingkan senarai "
                    "beberapa barang merentasi jumlah kedai lengkap dan separa, gunakan halaman "
                    "Bakul (/basket).",
                ),
                started=started,
            )

        if route == "price_lookup":
            return self._handle_price_lookup(
                message=message,
                language=language,
                price_service=price_service,
                district_id=district_id,
                selection=selection,
                release_id=release_id,
                as_of=as_of,
                started=started,
            )

        return self._handle_methodology(
            message=message,
            language=language,
            history=history,
            started=started,
        )

    def _handle_price_lookup(
        self,
        *,
        message: str,
        language: ChatLanguage,
        price_service: PriceService,
        district_id: str | None,
        selection: ChatSelection | None,
        release_id: UUID | None,
        as_of: date | None,
        started: float,
    ) -> ChatOutcome:
        engine = PriceLookupEngine(price_service, translations_path=self.translations_path)
        effective_query = (
            selection.original_query
            if (selection and selection.original_query and not message.strip())
            else message
        )
        outcome = engine.lookup(
            effective_query,
            selected_item_code=selection.item_code if selection else None,
            selected_district_id=selection.district_id if selection else None,
            default_district_id=district_id,
            as_of=as_of,
            release_id=release_id,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        meta = ChatMeta(
            release_id=outcome.release_id,
            as_of=outcome.as_of,
            retrieval_method="deterministic_price_resolver",
            latency_ms=elapsed_ms,
        )

        if outcome.status == "price_result" and outcome.price_card is not None:
            card = outcome.price_card
            if card.status == "available":
                area_note = (
                    _copy(
                        language,
                        f"Showing your selected area ({card.district.district}).",
                        f"Memaparkan kawasan pilihan anda ({card.district.district}).",
                    )
                    if card.used_default_area
                    else ""
                )
                base_msg = _copy(
                    language,
                    f"Lowest recorded price for {card.item.en_name or card.item.item} "
                    f"({card.item.unit}) in {card.district.district}.",
                    f"Harga rekod terendah bagi {card.item.item} "
                    f"({card.item.unit}) di {card.district.district}.",
                )
                answer = f"{base_msg} {area_note}".strip()
            else:
                answer = _copy(
                    language,
                    f"No recent recorded price within {card.max_age_days} days for "
                    f"{card.item.en_name or card.item.item} ({card.item.unit}) in "
                    f"{card.district.district}. You can inspect earlier recorded medians in price "
                    "history.",
                    f"Tiada rekod harga terkini dalam tempoh {card.max_age_days} hari bagi "
                    f"{card.item.item} ({card.item.unit}) di {card.district.district}. Anda boleh "
                    "melihat median rekod terdahulu pada sejarah harga.",
                )
            return ChatOutcome(
                kind="price_result",
                answer=answer,
                price_card=card,
                meta=meta,
            )

        if outcome.status == "clarify_item":
            return ChatOutcome(
                kind="clarification",
                reason="clarify_item",
                answer=_copy(
                    language,
                    "Multiple exact items match that request. Choose the exact product and pack "
                    "size below:",
                    "Beberapa barang sepadan dengan carian tersebut. Pilih produk dan saiz pek "
                    "yang tepat di bawah:",
                ),
                clarification=ChatClarification(
                    kind="clarify_item",
                    resolved_district=outcome.resolved_district,
                    item_candidates=outcome.item_candidates,
                ),
                meta=meta,
            )

        if outcome.status == "clarify_location":
            item_label = (
                (outcome.resolved_item.en_name or outcome.resolved_item.item)
                if outcome.resolved_item
                else ""
            )
            return ChatOutcome(
                kind="clarification",
                reason="clarify_location",
                answer=_copy(
                    language,
                    f"Which area should I check for {item_label}? "
                    "Choose a district or state below:",
                    f"Kawasan mana yang perlu disemak untuk {item_label}? Pilih daerah atau negeri "
                    "di bawah:",
                ),
                clarification=ChatClarification(
                    kind="clarify_location",
                    resolved_item=outcome.resolved_item,
                    location_candidates=outcome.location_candidates,
                ),
                meta=meta,
            )

        return ChatOutcome(
            kind="clarification",
            reason="item_not_found",
            answer=_copy(
                language,
                "That item is not in the current Bakul Bijak PriceCatcher catalogue. Try browsing "
                "available items on the Browse page (/).",
                "Barang tersebut tiada dalam katalog PriceCatcher Bakul Bijak semasa. Cuba semak "
                "senarai barang tersedia di halaman Semak Imbas (/).",
            ),
            clarification=ChatClarification(
                kind="item_not_found",
                resolved_district=outcome.resolved_district,
                browse_url=outcome.browse_url,
            ),
            meta=meta,
        )

    def _handle_methodology(
        self,
        *,
        message: str,
        language: ChatLanguage,
        history: list[ChatTurn],
        started: float,
    ) -> ChatOutcome:
        if self.index is None or self.retriever is None:
            return ChatOutcome(
                kind="unavailable",
                reason="index_not_loaded",
                answer=_copy(
                    language,
                    "Ask Bakul's public documentation index is not loaded right now. You can read "
                    "how Bakul Bijak compares prices on /about-data.",
                    "Indeks dokumentasi awam Tanya Bakul tidak dimuatkan buat masa ini. Anda boleh "
                    "membaca cara Bakul Bijak membandingkan harga di /about-data.",
                ),
                meta=ChatMeta(latency_ms=round((time.perf_counter() - started) * 1000.0, 2)),
            )

        used_method: str = self.retrieval_method
        try:
            hits = self.retriever.retrieve(
                message,
                method=self.retrieval_method,
                top_k=self.top_k,
            )
        except (httpx.HTTPError, RuntimeError):
            # If Ollama embeddings are offline, fall back to pure-Python BM25 for verified excerpts.
            bm25_hits = self.retriever.retrieve(message, method="bm25", top_k=3)
            fallback_citations = [_to_citation(i, h) for i, h in enumerate(bm25_hits, start=1)]
            return ChatOutcome(
                kind="unavailable",
                reason="model_unavailable",
                answer=_copy(
                    language,
                    "The local Ask Bakul language model is currently offline. Here are the closest "
                    "verified sections from Bakul Bijak's public documentation:",
                    "Model bahasa tempatan Tanya Bakul sedang luar talian. Berikut ialah bahagian "
                    "dokumentasi awam Bakul Bijak yang paling berkaitan:",
                ),
                citations=fallback_citations,
                meta=ChatMeta(
                    retrieval_method="bm25_fallback",
                    model=self.chat_client.model if self.chat_client else None,
                    latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                ),
            )

        # Calibrated abstention gate from Phase 2 benchmark.
        if (
            not hits
            or (self.retrieval_method == "hybrid_rerank" and hits[0].score < self.min_top1_score)
        ):
            return self._out_of_scope(
                reason="insufficient_evidence",
                answer=_copy(
                    language,
                    "I do not have enough verified Bakul Bijak documentation to answer that "
                    "question. Ask about how Bakul compares prices, or check one item's lowest "
                    "recorded price.",
                    "Saya tidak mempunyai dokumentasi Bakul Bijak yang mencukupi untuk menjawab "
                    "soalan itu. Anda boleh bertanya tentang cara Bakul membandingkan harga atau "
                    "menyemak harga rekod terendah bagi satu barang.",
                ),
                started=started,
                retrieval_method=used_method,
            )

        if self.chat_client is None:
            return self._model_unavailable(hits, language, used_method, started)

        # Drop low-scoring distractor chunks before generation so small LLMs stay grounded.
        context_hits = (
            [hits[0], *[h for h in hits[1:] if h.score >= self.min_context_score]]
            if self.retrieval_method == "hybrid_rerank"
            else hits
        )

        messages = _build_messages(
            query=message,
            language=language,
            hits=context_hits,
            history=history,
        )
        try:
            generation = self.chat_client.generate(messages)
        except OllamaUnavailableError:
            return self._model_unavailable(context_hits, language, used_method, started)

        raw_answer = generation.content.strip()
        if "INSUFFICIENT_EVIDENCE" in raw_answer:
            return self._out_of_scope(
                reason="insufficient_evidence",
                answer=_copy(
                    language,
                    "I do not have enough verified Bakul Bijak documentation to answer that "
                    "question. You can read the full methodology on /about-data.",
                    "Saya tidak mempunyai dokumentasi Bakul Bijak yang mencukupi untuk menjawab "
                    "soalan itu. Anda boleh membaca metodologi penuh di /about-data.",
                ),
                started=started,
                retrieval_method=used_method,
                model=generation.model,
            )

        cleaned_answer, citations, had_invalid = verify_citations(raw_answer, context_hits)
        if not citations or had_invalid and not cleaned_answer:
            return self._out_of_scope(
                reason="insufficient_evidence",
                answer=_copy(
                    language,
                    "I could not verify grounded citations for that answer. Please review the "
                    "official methodology on /about-data.",
                    "Saya tidak dapat mengesahkan rujukan bagi jawapan tersebut. Sila semak "
                    "metodologi rasmi di /about-data.",
                ),
                started=started,
                retrieval_method=used_method,
                model=generation.model,
            )

        return ChatOutcome(
            kind="cited_answer",
            answer=cleaned_answer,
            citations=citations,
            meta=ChatMeta(
                retrieval_method=used_method,
                model=generation.model,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            ),
        )

    def _model_unavailable(
        self,
        hits: list[RetrievedChunk],
        language: ChatLanguage,
        used_method: str,
        started: float,
    ) -> ChatOutcome:
        return ChatOutcome(
            kind="unavailable",
            reason="model_unavailable",
            answer=_copy(
                language,
                "The local Ask Bakul language model is currently unavailable. Here are the top "
                "verified excerpts from Bakul Bijak's public documentation:",
                "Model bahasa tempatan Tanya Bakul tidak tersedia buat masa ini. Berikut ialah "
                "petikan disahkan daripada dokumentasi awam Bakul Bijak:",
            ),
            citations=[_to_citation(i, h) for i, h in enumerate(hits[:3], start=1)],
            meta=ChatMeta(
                retrieval_method=used_method,
                model=self.chat_client.model if self.chat_client else None,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            ),
        )

    def _out_of_scope(
        self,
        *,
        reason: str,
        answer: str,
        started: float,
        retrieval_method: str | None = None,
        model: str | None = None,
    ) -> ChatOutcome:
        return ChatOutcome(
            kind="out_of_scope",
            reason=reason,
            answer=answer,
            meta=ChatMeta(
                retrieval_method=retrieval_method,
                model=model,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            ),
        )
