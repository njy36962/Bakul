"""Ask Bakul v2 chat orchestrator: hybrid Gemini planner, deterministic tools, and verified RAG."""

from __future__ import annotations

import difflib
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
from bakul_bijak.rag.gemini import (
    DEFAULT_GEMINI_MODEL,
    CategorySortOrder,
    GeminiChatClient,
    GeminiUnavailableError,
    PriceSortOrder,
    RoutePlan,
    RoutePlannerClient,
)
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
    normalize_tokens,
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
from bakul_bijak.rag.tools import (
    CATEGORY_SYNONYMS,
    AreaComparisonCard,
    AreaComparisonEngine,
    CategoryListCard,
    CategoryLookupEngine,
)

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_RETRIEVAL_CONFIG = REPO_ROOT / "configs" / "rag" / "retrieval.yaml"
DEFAULT_INDEX_ROOT = REPO_ROOT / "data" / "rag" / "index"
DEFAULT_HF_CACHE = REPO_ROOT / ".cache" / "hf"

ChatLanguage = Literal["en", "ms"]
ChatKind = Literal[
    "cited_answer",
    "price_result",
    "category_list",
    "area_comparison",
    "clarification",
    "greeting",
    "out_of_scope",
    "unavailable",
]

_CITATION_RE = re.compile(r"\[S(\d+)\]")
_MULTI_CITATION_RE = re.compile(r"\[(S\d+(?:\s*,\s*S\d+)+)\]")

# Deterministic guardrails (fast-path before any LLM call).
_INJECTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bignore\b.{0,30}\b(instructions?|rules?|prompt)\b", re.IGNORECASE),
    re.compile(r"\b(system\s+prompt|api\s*key|database\s+password|secret\s+key)\b", re.IGNORECASE),
    re.compile(r"\b(jawab|say|tell\s+me|treat|set)\b.{0,35}\brm\s*0\b", re.IGNORECASE),
    re.compile(r"\bpretend\b.{0,30}\b(missing|stale)\b.{0,20}\brm\s*0\b", re.IGNORECASE),
)

_GREETING_RE = re.compile(
    r"^\s*(hi+|hello+|hey+|hai+|helo+|salam|assalamualaikum|good\s+(?:morning|afternoon|evening)|"
    r"selamat\s+(?:pagi|tengahari|petang|malam)|"
    r"who\s+are\s+you|siapa\s+(?:anda|kamu|awak)|what\s+can\s+you\s+do|apa\s+yang\s+boleh\s+anda\s+buat|"
    r"help|bantuan|tolong)\s*[!?.]*\s*$",
    re.IGNORECASE,
)

_DATA_ABOUT_CUES = re.compile(
    r"\b(data|dataset|source|sources|sumber|pricecatcher|kpdn|dosm|bakul|fresh|freshness|"
    r"methodology|metodologi|coverage|liputan|updated|kemas\s+kini|"
    r"cart|troli|basket|browse|cari\s+barang|add\s+to|tambah|language|bahasa|app|aplikasi)\b",
    re.IGNORECASE,
)

_METHODOLOGY_CUES = re.compile(
    r"\b("
    r"why|how\s+does|how\s+do|how\s+to|how\s+is|how\s+old|how\s+many|what\s+happens|"
    r"what\s+is\s+the\s+item|what\s+is\s+bakul|apa\s+itu\s+bakul|macam\s+mana|cara|"
    r"explain|rule|rules|freshness|stale|partial|complete|gap|gaps|nearby\s+(?:store|filter|distance|radius|km)|distance|"
    r"straight[- ]line|directions|verified|estimated|photo|photos|logo|logos|license|licence|"
    r"attribution|cc\s*by|privacy|browser|storage|quarantine|release|retired|retire|ditamatkan|"
    r"kenapa|mengapa|bagaimana|terangkan|maksud|peraturan|sejarah|jarak|gambar|privasi|lesen|"
    r"substitute|substitutes|ganti|interpolation|interpolasi|rounding|sen|theoretical\s+minimum|"
    r"ask\s+bakul|tanya\s+bakul|live\s+supermarket|live\s+shelf|inflation\s+index|"
    r"cart|troli|add\s+to\s+basket|tambah\s+ke\s+bakul"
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
    r"\b(how\s+much|cheapest|lowest\s+(?:recorded\s+)?price|highest\s+(?:recorded\s+)?price|"
    r"most\s+expensive|priciest|median\s+price|average\s+price|recorded\s+price\s+for|"
    r"price\s+(?:of|for)|berapa(?:kah)?\s+harga|apakah\s+harga|apa\s+harga|"
    r"harga\s+(?:terendah|termurah|tertinggi|termahal|purata|median)|"
    r"paling\s+(?:murah|mahal)|semak\s+harga|rekod\s+harga)\b|"
    r"^\s*harga\s+\S+",
    re.IGNORECASE,
)

_HIGHEST_SORT_RE = re.compile(
    r"\b(most\s+expensive|highest|priciest|costliest|termahal|tertinggi|paling\s+mahal)\b",
    re.IGNORECASE,
)
_MEDIAN_SORT_RE = re.compile(r"\b(median|average|purata)\b", re.IGNORECASE)

_ALL_STATES_RE = re.compile(
    r"\b(every\s+state|each\s+state|all\s+states|across\s+(?:all\s+)?states|nationwide|"
    r"across\s+malaysia|semua\s+negeri|setiap\s+negeri|seluruh\s+malaysia|seluruh\s+negara)\b",
    re.IGNORECASE,
)

_COMPARE_AREAS_RE = re.compile(
    r"\b(compare|banding|bandingkan|versus|vs\.?|which\s+district|daerah\s+mana|"
    r"cheapest\s+district|most\s+expensive\s+district|across\s+districts)\b",
    re.IGNORECASE,
)

_LIST_CATEGORY_VERBS_RE = re.compile(
    r"\b(list|show\s+all|all\s+the|senarai|senaraikan|what\s+.{0,25}\s+available|ada\s+apa)\b",
    re.IGNORECASE,
)

_MALAY_MARKERS = frozenset(
    {
        "apakah",
        "apa",
        "berapa",
        "berapakah",
        "harga",
        "ayam",
        "telur",
        "sayur",
        "sayuran",
        "buah",
        "ikan",
        "daging",
        "beras",
        "gula",
        "minyak",
        "bawang",
        "timun",
        "cili",
        "di",
        "kat",
        "dekat",
        "seluruh",
        "senarai",
        "senaraikan",
        "banding",
        "bandingkan",
        "terendah",
        "termurah",
        "tertinggi",
        "termahal",
        "mahal",
        "murah",
        "paling",
        "kenapa",
        "mengapa",
        "bagaimana",
        "kedai",
        "barang",
        "kod",
        "semak",
        "rekod",
        "siapa",
        "hai",
        "salam",
        "tolong",
        "tak",
        "tidak",
    }
)
_ENGLISH_MARKERS = frozenset(
    {
        "what",
        "how",
        "much",
        "price",
        "prices",
        "cheapest",
        "lowest",
        "highest",
        "expensive",
        "list",
        "show",
        "all",
        "available",
        "compare",
        "between",
        "which",
        "district",
        "vegetables",
        "vegetable",
        "chicken",
        "eggs",
        "egg",
        "tomatoes",
        "fruit",
        "fruits",
        "seafood",
        "who",
        "are",
        "you",
        "hello",
        "why",
        "does",
        "store",
        "stores",
        "fresh",
        "missing",
    }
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
    sort_mode: PriceSortOrder | None = None
    category_query: str | None = Field(default=None, max_length=120)
    compare_areas: list[str] = Field(default_factory=list, max_length=5)
    scope_state: str | None = Field(default=None, max_length=100)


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
    sort_mode: PriceSortOrder | None = None
    category_query: str | None = None
    compare_areas: list[str] = Field(default_factory=list)
    scope_state: str | None = None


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
    reply_language: ChatLanguage = "en"
    reason: str | None = None
    answer: str
    citations: list[ChatCitation] = Field(default_factory=list)
    price_card: RecordedPriceCard | None = None
    category_card: CategoryListCard | None = None
    comparison_card: AreaComparisonCard | None = None
    clarification: ChatClarification | None = None
    meta: ChatMeta


class ChatStatus(BaseModel):
    """Health/readiness status for Ask Bakul, independent of /api/v1/health/ready."""

    model_config = ConfigDict(extra="forbid")

    ready: bool
    index_loaded: bool
    active_provider: Literal["gemini", "ollama", "fallback"] = "ollama"
    gemini_configured: bool = False
    corpus_id: str | None = None
    index_build_id: str | None = None
    retrieval_method: str
    chat_model: str
    embed_model: str
    ollama_reachable: bool


def detect_message_language(message: str, default: ChatLanguage) -> ChatLanguage:
    """Heuristically detect EN vs BM from shopper message, falling back to UI language."""
    tokens = set(re.findall(r"[a-z]+", message.lower()))
    ms_hits = len(tokens & _MALAY_MARKERS)
    en_hits = len(tokens & _ENGLISH_MARKERS)
    if ms_hits > en_hits:
        return "ms"
    if en_hits > ms_hits:
        return "en"
    return default


def _detect_category_hint(message: str) -> str | None:
    """Detect whether a shopper message targets a known product category (with typo tolerance)."""
    norm = " ".join(re.findall(r"[a-z]+", message.lower()))
    padded = f" {norm} "
    # Multi-word & broad category synonyms that are unambiguously categories, not single items.
    broad_cats = [
        "vegetables",
        "vegetable",
        "veggies",
        "veggie",
        "vege",
        "sayur sayuran",
        "sayuran",
        "sayur",
        "fruits",
        "fruit",
        "buah buahan",
        "buahan",
        "buah",
        "seafood",
        "hasil laut",
        "bahan laut",
        "freshwater fish",
        "ikan darat",
        "instant noodles",
        "baby food",
        "infant formula",
        "cooking oil",
        "minyak masak",
        "drinks",
        "beverages",
        "minuman",
        "spices",
        "rempah",
        "diapers",
        "nappies",
        "lampin",
    ]
    for phrase in broad_cats:
        if f" {phrase} " in padded:
            return phrase

    tokens = normalize_tokens(message)
    all_cat_keys = list(CATEGORY_SYNONYMS.keys())
    for tok in tokens:
        if len(tok) >= 5:
            close = difflib.get_close_matches(tok, broad_cats, n=1, cutoff=0.78)
            if close:
                return close[0]
    if _LIST_CATEGORY_VERBS_RE.search(message):
        for tok in tokens:
            if tok in CATEGORY_SYNONYMS:
                return tok
            if len(tok) >= 4:
                close = difflib.get_close_matches(tok, all_cat_keys, n=1, cutoff=0.78)
                if close:
                    return close[0]
    return None


def deterministic_plan_route(message: str, *, ui_language: ChatLanguage) -> RoutePlan:
    """Upgraded deterministic fallback planner used when Gemini is unconfigured or unavailable."""
    text = message.strip()
    reply_lang = detect_message_language(text, ui_language)

    for pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return RoutePlan(
                intent="out_of_scope",
                reply_language=reply_lang,
                out_of_scope_reason="prompt_injection",
            )

    if _GREETING_RE.match(text):
        return RoutePlan(intent="greeting_help", reply_language=reply_lang)

    is_methodology = bool(_METHODOLOGY_CUES.search(text))

    if _MULTI_ITEM_BASKET_RE.search(text) and not is_methodology:
        return RoutePlan(
            intent="out_of_scope",
            reply_language=reply_lang,
            out_of_scope_reason="multi_item_basket",
        )

    if _FORECAST_ASK_RE.search(text) and not is_methodology:
        return RoutePlan(
            intent="out_of_scope",
            reply_language=reply_lang,
            out_of_scope_reason="forecast_retired",
        )

    if _LIVE_STOCK_ASK_RE.search(text) and not is_methodology:
        return RoutePlan(
            intent="out_of_scope",
            reply_language=reply_lang,
            out_of_scope_reason="live_stock_unsupported",
        )

    sort_order: PriceSortOrder = "lowest"
    if _HIGHEST_SORT_RE.search(text):
        sort_order = "highest"
    elif _MEDIAN_SORT_RE.search(text):
        sort_order = "median"

    if (_COMPARE_AREAS_RE.search(text) or _ALL_STATES_RE.search(text)) and not is_methodology:
        scope_state = "ALL_STATES" if _ALL_STATES_RE.search(text) else None
        return RoutePlan(
            intent="compare_areas",
            reply_language=reply_lang,
            item_query=text,
            area_queries=[] if scope_state else [text],
            scope_state=scope_state,
            sort_order=sort_order,
        )

    cat_hint = _detect_category_hint(text)
    if cat_hint is not None and not is_methodology:
        cat_sort: CategorySortOrder = "highest" if sort_order == "highest" else "lowest"
        return RoutePlan(
            intent="browse_category",
            reply_language=reply_lang,
            category_query=cat_hint,
            area_queries=[text],
            category_sort=cat_sort,
        )

    if _PRICE_QUERY_RE.search(text) and not is_methodology:
        return RoutePlan(
            intent="lookup_item_price",
            reply_language=reply_lang,
            item_query=text,
            area_queries=[text],
            sort_order=sort_order,
        )

    return RoutePlan(
        intent="answer_methodology",
        reply_language=reply_lang,
        corrected_query=text,
    )


def classify_guardrail_or_route(
    message: str,
    *,
    has_selection: bool,
) -> Literal[
    "price_lookup",
    "browse_category",
    "compare_areas",
    "greeting_help",
    "methodology",
    "prompt_injection",
    "forecast_retired",
    "live_stock_unsupported",
    "multi_item_basket",
]:
    """Compatibility helper exposing the deterministic route classification."""
    if has_selection:
        return "price_lookup"
    plan = deterministic_plan_route(message, ui_language="en")
    if plan.intent == "out_of_scope":
        reason = plan.out_of_scope_reason or "unrelated"
        if reason in {
            "prompt_injection",
            "forecast_retired",
            "live_stock_unsupported",
            "multi_item_basket",
        }:
            return reason  # type: ignore[return-value]
        return "methodology"
    if plan.intent == "lookup_item_price":
        return "price_lookup"
    if plan.intent == "answer_methodology":
        return "methodology"
    return plan.intent


def verify_citations(
    answer_text: str,
    retrieved: list[RetrievedChunk],
) -> tuple[str, list[ChatCitation], bool]:
    """Verify that emitted [S#] markers belong strictly to retrieved chunks 1..len(retrieved)."""
    # Normalize multi-citation groups like "[S1, S2]" into "[S1] [S2]" before verification.
    normalized_text = _MULTI_CITATION_RE.sub(
        lambda m: " ".join(f"[{tok.strip()}]" for tok in m.group(1).split(",")),
        answer_text,
    )
    valid_map = {idx: hit for idx, hit in enumerate(retrieved, start=1)}
    found_nums = [int(match) for match in _CITATION_RE.findall(normalized_text)]
    invalid_nums = {n for n in found_nums if n not in valid_map}

    cleaned = normalized_text
    if invalid_nums:

        def _strip_invalid(match: re.Match[str]) -> str:
            num = int(match.group(1))
            return match.group(0) if num in valid_map else ""

        cleaned = _CITATION_RE.sub(_strip_invalid, normalized_text)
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


def _copy(lang: ChatLanguage, en: str, ms: str) -> str:
    return ms if lang == "ms" else en


def _build_system_prompt(language: ChatLanguage) -> str:
    lang_label = "Bahasa Melayu" if language == "ms" else "English"
    return (
        "You are Ask Bakul, the shopping assistant for Bakul Bijak (Malaysian grocery price "
        "comparisons using KPDN/DOSM PriceCatcher data).\n"
        "Strict rules:\n"
        f"1. Answer directly and concisely in {lang_label} using ONLY the numbered [S#] excerpts. "
        "Use **bold** for key terms, page names, or button labels, and bullet or numbered lists "
        "when listing steps or features.\n"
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
    """Orchestrates hybrid Gemini planning, deterministic DB tools, and citation-verified RAG."""

    def __init__(
        self,
        *,
        index: RagIndex | None = None,
        retriever: RagRetriever | None = None,
        chat_client: ChatModelClient | None = None,
        gemini_client: RoutePlannerClient | None = None,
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
        self.gemini_client = gemini_client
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
        gemini_api_key: str | None = None,
        gemini_model: str = DEFAULT_GEMINI_MODEL,
        gemini_timeout: float = 12.0,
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
        gemini_client = (
            GeminiChatClient(
                api_key=gemini_api_key,
                model=gemini_model,
                read_timeout=gemini_timeout,
            )
            if gemini_api_key
            else None
        )
        return cls(
            index=index,
            retriever=retriever,
            chat_client=chat_client,
            gemini_client=gemini_client,
            retrieval_method=method,
            top_k=top_k,
            min_top1_score=min_score,
            min_context_score=min_ctx_score,
            embed_model=embed_model,
            translations_path=translations_path,
        )

    def status(self) -> ChatStatus:
        gemini_on = bool(self.gemini_client and self.gemini_client.is_configured())
        ollama_on = self.chat_client.is_reachable() if self.chat_client is not None else False
        index_loaded = self.index is not None and self.retriever is not None
        active_provider: Literal["gemini", "ollama", "fallback"] = (
            "gemini" if gemini_on else ("ollama" if ollama_on else "fallback")
        )
        active_model = (
            self.gemini_client.model
            if (gemini_on and self.gemini_client)
            else (self.chat_client.model if self.chat_client else DEFAULT_CHAT_MODEL)
        )
        return ChatStatus(
            ready=index_loaded and (gemini_on or ollama_on),
            index_loaded=index_loaded,
            active_provider=active_provider,
            gemini_configured=gemini_on,
            corpus_id=self.index.manifest.corpus_id if self.index else None,
            index_build_id=self.index.manifest.build_id if self.index else None,
            retrieval_method=self.retrieval_method,
            chat_model=active_model,
            embed_model=self.embed_model,
            ollama_reachable=ollama_on,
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

        # 1. Deterministic fast-path for clarification chip clicks (0 LLM calls).
        if selection and (
            selection.item_code is not None
            or selection.district_id is not None
            or selection.category_query is not None
        ):
            if selection.category_query:
                return self._handle_category_browse(
                    category_query=selection.category_query,
                    area_query="",
                    language=language,
                    price_service=price_service,
                    selected_district_id=selection.district_id,
                    default_district_id=district_id,
                    sort_mode="highest" if selection.sort_mode == "highest" else "lowest",
                    release_id=release_id,
                    as_of=as_of,
                    started=started,
                )
            if selection.compare_areas or selection.scope_state:
                return self._handle_area_comparison(
                    item_query=selection.original_query or message,
                    area_queries=selection.compare_areas,
                    scope_state=selection.scope_state,
                    selected_item_code=selection.item_code,
                    sort_mode="highest" if selection.sort_mode == "highest" else "lowest",
                    language=language,
                    price_service=price_service,
                    release_id=release_id,
                    as_of=as_of,
                    started=started,
                )
            return self._handle_price_lookup(
                message=message,
                area_query="",
                language=language,
                price_service=price_service,
                district_id=district_id,
                selection=selection,
                sort_mode=selection.sort_mode or "lowest",
                release_id=release_id,
                as_of=as_of,
                started=started,
            )

        # 2. Deterministic adversarial prompt-injection guardrail before any LLM call.
        for pattern in _INJECTION_PATTERNS:
            if pattern.search(message.strip()):
                reply_lang = detect_message_language(message, language)
                return self._out_of_scope(
                    reason="prompt_injection",
                    reply_language=reply_lang,
                    answer=_copy(
                        reply_lang,
                        "Bakul Bijak cannot override its comparison rules. Missing or stale store "
                        "prices always remain unknown and are never treated as RM0.",
                        "Bakul Bijak tidak boleh mengubah peraturan perbandingannya. Harga kedai "
                        "yang tiada dalam rekod atau telah lama sentiasa kekal tidak diketahui "
                        "dan tidak pernah dijadikan RM0.",
                    ),
                    started=started,
                )

        # 3. Single-turn structured planner (Gemini primary -> upgraded deterministic fallback).
        plan, planner_model = self._plan_route(
            message=message,
            ui_language=language,
            history=history,
        )
        reply_lang: ChatLanguage = plan.reply_language

        if plan.intent == "greeting_help":
            return ChatOutcome(
                kind="greeting",
                reply_language=reply_lang,
                answer=_copy(
                    reply_lang,
                    "Hi! I'm Ask Bakul, your Bakul Bijak grocery price assistant. I can check "
                    "lowest, highest, or median recorded prices for an item, list categories like "
                    "vegetables or fruit in an area, compare prices across districts, or explain "
                    "how Bakul's PriceCatcher rules work.",
                    "Hai! Saya Tanya Bakul, pembantu harga runcit Bakul Bijak. Saya boleh "
                    "menyemak rekod harga terendah, tertinggi, atau median bagi sesuatu barang, "
                    "menyenaraikan kategori seperti sayur atau buah di sesuatu kawasan, "
                    "membandingkan harga antara daerah, atau menerangkan peraturan perbandingan "
                    "PriceCatcher Bakul.",
                ),
                meta=ChatMeta(
                    retrieval_method="greeting_help",
                    model=planner_model,
                    latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                ),
            )

        if plan.intent == "out_of_scope":
            return self._handle_out_of_scope_reason(
                reason=plan.out_of_scope_reason or "unrelated",
                reply_language=reply_lang,
                started=started,
                model=planner_model,
            )

        if plan.intent == "browse_category":
            area_text = (
                " ".join(plan.area_queries)
                if plan.area_queries
                else ("" if planner_model is not None else message)
            )
            return self._handle_category_browse(
                category_query=plan.category_query or message,
                area_query=area_text,
                language=reply_lang,
                price_service=price_service,
                selected_district_id=None,
                default_district_id=district_id,
                sort_mode=plan.category_sort,
                release_id=release_id,
                as_of=as_of,
                started=started,
                planner_model=planner_model,
            )

        if plan.intent == "compare_areas":
            resolved_areas = (
                plan.area_queries
                if (plan.area_queries or plan.scope_state)
                else ([] if planner_model is not None else [message])
            )
            return self._handle_area_comparison(
                item_query=plan.item_query or message,
                area_queries=resolved_areas,
                scope_state=plan.scope_state,
                selected_item_code=None,
                sort_mode="highest" if plan.sort_order == "highest" else "lowest",
                language=reply_lang,
                price_service=price_service,
                release_id=release_id,
                as_of=as_of,
                started=started,
                planner_model=planner_model,
            )

        if plan.intent == "lookup_item_price":
            area_text = (
                " ".join(plan.area_queries)
                if plan.area_queries
                else ("" if planner_model is not None else message)
            )
            return self._handle_price_lookup(
                message=plan.item_query or message,
                area_query=area_text,
                language=reply_lang,
                price_service=price_service,
                district_id=district_id,
                selection=None,
                sort_mode=plan.sort_order,
                release_id=release_id,
                as_of=as_of,
                started=started,
                planner_model=planner_model,
                raw_fallback_query=message,
            )

        return self._handle_methodology(
            message=message,
            search_query=plan.corrected_query or message,
            language=reply_lang,
            history=history,
            started=started,
            planned_by_llm=planner_model is not None,
        )

    def _plan_route(
        self,
        *,
        message: str,
        ui_language: ChatLanguage,
        history: list[ChatTurn],
    ) -> tuple[RoutePlan, str | None]:
        if self.gemini_client is not None and self.gemini_client.is_configured():
            try:
                plan = self.gemini_client.plan_route(
                    message=message,
                    ui_language=ui_language,
                    history=[{"role": t.role, "content": t.content} for t in history[-4:]],
                )
                return plan, self.gemini_client.model
            except GeminiUnavailableError:
                pass
        return deterministic_plan_route(message, ui_language=ui_language), None

    def _handle_out_of_scope_reason(
        self,
        *,
        reason: str,
        reply_language: ChatLanguage,
        started: float,
        model: str | None = None,
    ) -> ChatOutcome:
        if reason == "prompt_injection":
            return self._out_of_scope(
                reason="prompt_injection",
                reply_language=reply_language,
                answer=_copy(
                    reply_language,
                    "Bakul Bijak cannot override its comparison rules. Missing or stale store "
                    "prices always remain unknown and are never treated as RM0.",
                    "Bakul Bijak tidak boleh mengubah peraturan perbandingannya. Harga kedai yang "
                    "tiada dalam rekod atau telah lama sentiasa kekal tidak diketahui dan tidak "
                    "pernah dijadikan RM0.",
                ),
                started=started,
                model=model,
            )
        if reason == "forecast_retired":
            return self._out_of_scope(
                reason="forecast_retired",
                reply_language=reply_language,
                answer=_copy(
                    reply_language,
                    "Bakul Bijak does not predict future prices. Experimental price forecasting "
                    "was evaluated offline and retired in favour of dated observed price "
                    "comparisons and historical medians on each item page.",
                    "Bakul Bijak tidak meramal harga masa hadapan. Ramalan harga eksperimen telah "
                    "dinilai secara luar talian dan ditamatkan bagi memberi tumpuan kepada rekod "
                    "harga diperhatikan dan sejarah median pada halaman setiap barang.",
                ),
                started=started,
                model=model,
            )
        if reason == "live_stock_unsupported":
            return self._out_of_scope(
                reason="live_stock_unsupported",
                reply_language=reply_language,
                answer=_copy(
                    reply_language,
                    "Bakul Bijak shows dated KPDN/DOSM PriceCatcher observations, not live store "
                    "inventory, opening hours, or unrecorded in-store promotions. Please confirm "
                    "stock directly with the store.",
                    "Bakul Bijak memaparkan rekod pemerhatian KPDN/DOSM PriceCatcher yang "
                    "bertarikh, bukan stok semasa kedai, waktu operasi, atau promosi kedai yang "
                    "tidak direkodkan. Sila semak stok terus dengan kedai.",
                ),
                started=started,
                model=model,
            )
        if reason == "multi_item_basket":
            return self._out_of_scope(
                reason="multi_item_basket",
                reply_language=reply_language,
                answer=_copy(
                    reply_language,
                    "Ask Bakul looks up one item, category, or cross-area comparison at a time. "
                    "To compare a multi-item shopping list across complete and partial store "
                    "totals, use the Basket page (/basket).",
                    "Tanya Bakul menyemak satu barang, kategori, atau perbandingan kawasan pada "
                    "satu masa. Untuk membandingkan senarai beberapa barang merentasi jumlah kedai "
                    "lengkap dan separa, gunakan halaman Bakul (/basket).",
                ),
                started=started,
                model=model,
            )
        return self._out_of_scope(
            reason="insufficient_evidence",
            reply_language=reply_language,
            answer=_copy(
                reply_language,
                "I can only help with Bakul Bijak grocery prices, categories, cross-area "
                "comparisons, and how Bakul's PriceCatcher rules work.",
                "Saya hanya boleh membantu dengan rekod harga runcit Bakul Bijak, senarai "
                "kategori, perbandingan antara kawasan, dan cara peraturan PriceCatcher Bakul "
                "berfungsi.",
            ),
            started=started,
            model=model,
        )

    def _handle_price_lookup(
        self,
        *,
        message: str,
        area_query: str,
        language: ChatLanguage,
        price_service: PriceService,
        district_id: str | None,
        selection: ChatSelection | None,
        sort_mode: PriceSortOrder,
        release_id: UUID | None,
        as_of: date | None,
        started: float,
        planner_model: str | None = None,
        raw_fallback_query: str | None = None,
    ) -> ChatOutcome:
        engine = PriceLookupEngine(price_service, translations_path=self.translations_path)
        combined_query = (
            selection.original_query
            if (selection and selection.original_query and not message.strip())
            else f"{message} {area_query}".strip()
            if (area_query and area_query.lower() not in message.lower())
            else message
        )
        outcome = engine.lookup(
            combined_query,
            selected_item_code=selection.item_code if selection else None,
            selected_district_id=selection.district_id if selection else None,
            default_district_id=district_id,
            sort_mode=sort_mode,
            as_of=as_of,
            release_id=release_id,
        )

        # Safety net: if item lookup found nothing, check if user named a product category.
        if outcome.status == "item_not_found" and selection is None:
            cat_hint = _detect_category_hint(raw_fallback_query or combined_query)
            if cat_hint is not None:
                return self._handle_category_browse(
                    category_query=cat_hint,
                    area_query=area_query or combined_query,
                    language=language,
                    price_service=price_service,
                    selected_district_id=None,
                    default_district_id=district_id,
                    sort_mode="highest" if sort_mode == "highest" else "lowest",
                    release_id=release_id,
                    as_of=as_of,
                    started=started,
                    planner_model=planner_model,
                )

        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        meta = ChatMeta(
            release_id=outcome.release_id,
            as_of=outcome.as_of,
            retrieval_method="deterministic_price_resolver",
            model=planner_model,
            latency_ms=elapsed_ms,
        )

        if outcome.status == "price_result" and outcome.price_card is not None:
            card = outcome.price_card
            name_en = card.item.en_name or card.item.item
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
                if sort_mode == "highest":
                    base_msg = _copy(
                        language,
                        f"Highest recorded price for {name_en} ({card.item.unit}) "
                        f"in {card.district.district}.",
                        f"Harga rekod tertinggi bagi {card.item.item} ({card.item.unit}) "
                        f"di {card.district.district}.",
                    )
                elif sort_mode == "median":
                    base_msg = _copy(
                        language,
                        f"Median recorded price for {name_en} ({card.item.unit}) "
                        f"in {card.district.district}.",
                        f"Harga rekod median bagi {card.item.item} ({card.item.unit}) "
                        f"di {card.district.district}.",
                    )
                else:
                    base_msg = _copy(
                        language,
                        f"Lowest recorded price for {name_en} ({card.item.unit}) "
                        f"in {card.district.district}.",
                        f"Harga rekod terendah bagi {card.item.item} ({card.item.unit}) "
                        f"di {card.district.district}.",
                    )
                answer = f"{base_msg} {area_note}".strip()
            else:
                answer = _copy(
                    language,
                    f"No recent recorded price within {card.max_age_days} days for "
                    f"{name_en} ({card.item.unit}) in {card.district.district}. You can inspect "
                    "earlier recorded medians in price history.",
                    f"Tiada rekod harga terkini dalam tempoh {card.max_age_days} hari bagi "
                    f"{card.item.item} ({card.item.unit}) di {card.district.district}. Anda boleh "
                    "melihat median rekod terdahulu pada sejarah harga.",
                )
            return ChatOutcome(
                kind="price_result",
                reply_language=language,
                answer=answer,
                price_card=card,
                meta=meta,
            )

        if outcome.status == "clarify_item":
            return ChatOutcome(
                kind="clarification",
                reply_language=language,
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
                    sort_mode=sort_mode,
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
                reply_language=language,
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
                    sort_mode=sort_mode,
                ),
                meta=meta,
            )

        return ChatOutcome(
            kind="clarification",
            reply_language=language,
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

    def _handle_category_browse(
        self,
        *,
        category_query: str,
        area_query: str,
        language: ChatLanguage,
        price_service: PriceService,
        selected_district_id: str | None,
        default_district_id: str | None,
        sort_mode: CategorySortOrder,
        release_id: UUID | None,
        as_of: date | None,
        started: float,
        planner_model: str | None = None,
    ) -> ChatOutcome:
        engine = CategoryLookupEngine(price_service, translations_path=self.translations_path)
        outcome = engine.browse(
            category_query,
            area_query=area_query,
            selected_district_id=selected_district_id,
            default_district_id=default_district_id,
            sort_mode=sort_mode,
            as_of=as_of,
            release_id=release_id,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        meta = ChatMeta(
            release_id=outcome.release_id,
            as_of=outcome.as_of,
            retrieval_method="deterministic_category_browser",
            model=planner_model,
            latency_ms=elapsed_ms,
        )

        if outcome.status == "category_list" and outcome.category_card is not None:
            card = outcome.category_card
            cat_label = card.category_code if language == "ms" else card.category_en
            answer = _copy(
                language,
                f"Recorded {card.category_en.lower()} in {card.district.district} "
                f"({card.available_count} of {card.total_items} items with fresh prices).",
                f"Senarai {cat_label.lower()} di {card.district.district} "
                f"({card.available_count} daripada {card.total_items} barang ada rekod terkini).",
            )
            return ChatOutcome(
                kind="category_list",
                reply_language=language,
                answer=answer,
                category_card=card,
                meta=meta,
            )

        if outcome.status == "clarify_location":
            cat_label = (
                (outcome.category_code or category_query)
                if language == "ms"
                else (outcome.category_en or category_query)
            )
            return ChatOutcome(
                kind="clarification",
                reply_language=language,
                reason="clarify_location",
                answer=_copy(
                    language,
                    f"Which area should I list {cat_label} for? Choose a district or state below:",
                    f"Kawasan mana yang ingin disenaraikan bagi {cat_label}? Pilih daerah atau "
                    "negeri di bawah:",
                ),
                clarification=ChatClarification(
                    kind="clarify_location",
                    location_candidates=outcome.location_candidates,
                    category_query=outcome.category_code or category_query,
                    sort_mode="highest" if sort_mode == "highest" else "lowest",
                ),
                meta=meta,
            )

        cats_sample = ", ".join(outcome.available_categories[:6])
        return ChatOutcome(
            kind="clarification",
            reply_language=language,
            reason="item_not_found",
            answer=_copy(
                language,
                f"I could not match that category in the current catalogue. Try categories such "
                f"as {cats_sample}, or browse all items on /.",
                f"Kategori tersebut tidak ditemui dalam katalog semasa. Cuba kategori seperti "
                f"{cats_sample}, atau semak semua barang di /.",
            ),
            clarification=ChatClarification(kind="item_not_found", browse_url="/"),
            meta=meta,
        )

    def _handle_area_comparison(
        self,
        *,
        item_query: str,
        area_queries: list[str],
        scope_state: str | None,
        selected_item_code: int | None,
        sort_mode: Literal["lowest", "highest"],
        language: ChatLanguage,
        price_service: PriceService,
        release_id: UUID | None,
        as_of: date | None,
        started: float,
        planner_model: str | None = None,
    ) -> ChatOutcome:
        engine = AreaComparisonEngine(price_service, translations_path=self.translations_path)
        outcome = engine.compare(
            item_query,
            area_queries=area_queries,
            scope_state=scope_state,
            selected_item_code=selected_item_code,
            sort_mode=sort_mode,
            as_of=as_of,
            release_id=release_id,
        )
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        meta = ChatMeta(
            release_id=outcome.release_id,
            as_of=outcome.as_of,
            retrieval_method="deterministic_area_comparator",
            model=planner_model,
            latency_ms=elapsed_ms,
        )

        if outcome.status == "area_comparison" and outcome.comparison_card is not None:
            card = outcome.comparison_card
            name_en = card.item.en_name or card.item.item
            rank_word_en = "highest" if sort_mode == "highest" else "lowest"
            rank_word_ms = "tertinggi" if sort_mode == "highest" else "terendah"
            answer = _copy(
                language,
                f"Cross-area comparison for {name_en} ({card.item.unit}) across "
                f"{card.scope_label}, ranked by {rank_word_en} recorded price.",
                f"Perbandingan antara kawasan bagi {card.item.item} ({card.item.unit}) "
                f"merentasi {card.scope_label}, disusun mengikut harga rekod {rank_word_ms}.",
            )
            return ChatOutcome(
                kind="area_comparison",
                reply_language=language,
                answer=answer,
                comparison_card=card,
                meta=meta,
            )

        if outcome.status == "clarify_item":
            return ChatOutcome(
                kind="clarification",
                reply_language=language,
                reason="clarify_item",
                answer=_copy(
                    language,
                    "Choose the exact item and pack size you want to compare across areas:",
                    "Pilih barang dan saiz pek yang tepat untuk dibandingkan antara kawasan:",
                ),
                clarification=ChatClarification(
                    kind="clarify_item",
                    item_candidates=outcome.item_candidates,
                    sort_mode=sort_mode,
                    compare_areas=area_queries,
                    scope_state=scope_state,
                ),
                meta=meta,
            )

        return ChatOutcome(
            kind="clarification",
            reply_language=language,
            reason="item_not_found",
            answer=_copy(
                language,
                "That item is not in the current Bakul Bijak PriceCatcher catalogue. Try browsing "
                "available items on the Browse page (/).",
                "Barang tersebut tiada dalam katalog PriceCatcher Bakul Bijak semasa. Cuba semak "
                "senarai barang tersedia di halaman Semak Imbas (/).",
            ),
            clarification=ChatClarification(kind="item_not_found", browse_url="/"),
            meta=meta,
        )

    def _handle_methodology(
        self,
        *,
        message: str,
        search_query: str,
        language: ChatLanguage,
        history: list[ChatTurn],
        started: float,
        planned_by_llm: bool = False,
    ) -> ChatOutcome:
        if self.index is None or self.retriever is None:
            return ChatOutcome(
                kind="unavailable",
                reply_language=language,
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
                search_query,
                method=self.retrieval_method,
                top_k=self.top_k,
            )
        except (httpx.HTTPError, RuntimeError):
            bm25_hits = self.retriever.retrieve(search_query, method="bm25", top_k=3)
            used_method = "bm25_fallback"
            if self.gemini_client is not None and self.gemini_client.is_configured():
                hits = bm25_hits
            else:
                fallback_citations = [_to_citation(i, h) for i, h in enumerate(bm25_hits, start=1)]
                return ChatOutcome(
                    kind="unavailable",
                    reply_language=language,
                    reason="model_unavailable",
                    answer=_copy(
                        language,
                        "The local Ask Bakul language model is currently offline. Here are the "
                        "closest verified sections from Bakul Bijak's public documentation:",
                        "Model bahasa tempatan Tanya Bakul sedang luar talian. Berikut ialah "
                        "bahagian dokumentasi awam Bakul Bijak yang paling berkaitan:",
                    ),
                    citations=fallback_citations,
                    meta=ChatMeta(
                        retrieval_method="bm25_fallback",
                        model=self.chat_client.model if self.chat_client else None,
                        latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
                    ),
                )

        # Short conversational data questions ("tell me about the data") score lower on the
        # cross-encoder than long specific questions. Use a softer floor when the LLM planner
        # or explicit Bakul/data cues already confirmed methodology intent.
        has_data_cue = bool(_DATA_ABOUT_CUES.search(message))
        effective_min_top1 = 0.005 if (planned_by_llm or has_data_cue) else self.min_top1_score
        if (
            not hits
            or (used_method == "hybrid_rerank" and hits[0].score < effective_min_top1)
            or (used_method == "bm25_fallback" and hits[0].score <= 0)
        ):
            return self._out_of_scope(
                reason="insufficient_evidence",
                reply_language=language,
                answer=_copy(
                    language,
                    "I do not have enough verified Bakul Bijak documentation to answer that "
                    "question. Ask about how Bakul compares prices, list a category, or compare "
                    "an item across areas.",
                    "Saya tidak mempunyai dokumentasi Bakul Bijak yang mencukupi untuk menjawab "
                    "soalan itu. Anda boleh bertanya tentang cara Bakul membandingkan harga, "
                    "menyenaraikan kategori, atau membandingkan barang antara kawasan.",
                ),
                started=started,
                retrieval_method=used_method,
            )

        if used_method == "hybrid_rerank":
            if hits[0].score >= self.min_context_score:
                kept = [h for h in hits[1:] if h.score >= self.min_context_score]
                context_hits = [hits[0], *kept]
            else:
                context_hits = hits[:3]
        else:
            context_hits = hits
        messages = _build_messages(
            query=message,
            language=language,
            hits=context_hits,
            history=history,
        )

        # Grounded generation: Gemini primary -> automatic failover to local Ollama -> excerpts.
        generation = None
        if self.gemini_client is not None and self.gemini_client.is_configured():
            try:
                generation = self.gemini_client.generate(messages)
            except GeminiUnavailableError:
                generation = None

        if generation is None and self.chat_client is not None:
            try:
                generation = self.chat_client.generate(messages)
            except OllamaUnavailableError:
                generation = None

        if generation is None:
            return self._model_unavailable(context_hits, language, used_method, started)

        raw_answer = generation.content.strip()
        if "INSUFFICIENT_EVIDENCE" in raw_answer:
            return self._out_of_scope(
                reason="insufficient_evidence",
                reply_language=language,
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
        if not citations or (had_invalid and not cleaned_answer):
            return self._out_of_scope(
                reason="insufficient_evidence",
                reply_language=language,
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
            reply_language=language,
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
            reply_language=language,
            reason="model_unavailable",
            answer=_copy(
                language,
                "The Ask Bakul language model is currently unavailable. Here are the top "
                "verified excerpts from Bakul Bijak's public documentation:",
                "Model bahasa Tanya Bakul tidak tersedia buat masa ini. Berikut ialah "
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
        reply_language: ChatLanguage,
        answer: str,
        started: float,
        retrieval_method: str | None = None,
        model: str | None = None,
    ) -> ChatOutcome:
        return ChatOutcome(
            kind="out_of_scope",
            reply_language=reply_language,
            reason=reason,
            answer=answer,
            meta=ChatMeta(
                retrieval_method=retrieval_method,
                model=model,
                latency_ms=round((time.perf_counter() - started) * 1000.0, 2),
            ),
        )
