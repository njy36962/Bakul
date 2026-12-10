"""Deterministic bilingual item/location resolver and RecordedPriceCard lookup engine."""

from __future__ import annotations

import difflib
import json
import re
from collections.abc import Iterable
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from bakul_bijak.price_service import PriceService, ReadError

DEFAULT_TRANSLATIONS_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "item_translations.json"
)

# Explicit, reviewed Malaysian location abbreviations and common English aliases.
LOCATION_ALIASES: dict[str, str] = {
    "jb": "Johor Bahru",
    "kl": "W.P. Kuala Lumpur",
    "kuala lumpur": "W.P. Kuala Lumpur",
    "wp kuala lumpur": "W.P. Kuala Lumpur",
    "putrajaya": "W.P. Putrajaya",
    "wp putrajaya": "W.P. Putrajaya",
    "labuan": "W.P. Labuan",
    "wp labuan": "W.P. Labuan",
    "penang": "Pulau Pinang",
    "malacca": "Melaka",
    "ns": "Negeri Sembilan",
    "n9": "Negeri Sembilan",
    "pj": "Petaling",
    "kk": "Kota Kinabalu",
}

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.ASCII)
_PAREN_RE = re.compile(r"\([^)]*\)")
_ITEM_CODE_RE = re.compile(
    r"(?:\b(?:item\s*code|kod\s*barang|kod\s*item|code|kod)\s*[:#-]?\s*|\#)(\d{1,6})\b",
    re.IGNORECASE,
)
_UNIT_PATTERN_RE = re.compile(
    r"\b(\d+(?:\.\d+)?)\s*(kg|g|gm|gram|l|liter|litre|ml|biji)\b",
    re.IGNORECASE,
)

# Framing words stripped when extracting the core product phrase from a shopper question.
_QUERY_STOPWORDS: frozenset[str] = frozenset(
    {
        # English question & price framing
        "what",
        "whats",
        "is",
        "are",
        "the",
        "a",
        "an",
        "for",
        "of",
        "in",
        "at",
        "on",
        "to",
        "across",
        "all",
        "how",
        "much",
        "lowest",
        "cheapest",
        "cheap",
        "highest",
        "most",
        "expensive",
        "priciest",
        "median",
        "average",
        "recorded",
        "current",
        "latest",
        "today",
        "todays",
        "price",
        "prices",
        "cost",
        "find",
        "check",
        "show",
        "list",
        "look",
        "up",
        "search",
        "fetch",
        "available",
        "nearby",
        "near",
        "around",
        "here",
        "every",
        "each",
        "state",
        "states",
        "district",
        "districts",
        "nationwide",
        "malaysia",
        "area",
        "areas",
        "location",
        "compare",
        "between",
        "versus",
        "vs",
        "tell",
        "me",
        "my",
        "get",
        "give",
        "want",
        "buy",
        "need",
        "about",
        "can",
        "could",
        "would",
        "you",
        "please",
        "store",
        "stores",
        "item",
        "code",
        # Bahasa Melayu & Malaysian colloquial framing
        "apa",
        "apakah",
        "berapa",
        "berapakah",
        "harga",
        "terendah",
        "termurah",
        "tertinggi",
        "termahal",
        "mahal",
        "purata",
        "paling",
        "murah",
        "rekod",
        "semak",
        "cari",
        "senarai",
        "senaraikan",
        "tersedia",
        "banding",
        "bandingkan",
        "antara",
        "dengan",
        "tunjuk",
        "tunjukkan",
        "bagitahu",
        "bagi",
        "tahu",
        "di",
        "kat",
        "dekat",
        "berdekatan",
        "sekitar",
        "sini",
        "dalam",
        "seluruh",
        "semua",
        "setiap",
        "negeri",
        "daerah",
        "kawasan",
        "tempat",
        "untuk",
        "yang",
        "hari",
        "ini",
        "sekarang",
        "kod",
        "barang",
        "kedai",
        "nak",
        "mahu",
        "beli",
        "tolong",
        "bole",
        "boleh",
        "ke",
        "tak",
        "je",
    }
)


class ItemChoice(BaseModel):
    """Exact catalog item choice shown in clarification chips or resolved lookups."""

    model_config = ConfigDict(extra="forbid")

    item_code: int = Field(gt=0)
    item: str
    en_name: str | None = None
    unit: str
    item_group: str | None = None
    item_category: str | None = None


class DistrictChoice(BaseModel):
    """Exact district or whole-state comparison area in the active release."""

    model_config = ConfigDict(extra="forbid")

    district_id: str
    state: str
    district: str
    is_state_area: bool = False


class StoreOfferSummary(BaseModel):
    """Single validated store observation from PriceService.prices()."""

    model_config = ConfigDict(extra="forbid")

    premise_code: int
    premise: str
    address: str | None = None
    premise_type: str | None = None
    price: Decimal = Field(gt=0, max_digits=12, decimal_places=2)
    observed_on: date
    age_days: int = Field(ge=0)
    chain: dict[str, Any] | None = None


class PriceCardItem(BaseModel):
    """Exact item identity rendered on a RecordedPriceCard."""

    model_config = ConfigDict(extra="forbid")

    item_code: int = Field(gt=0)
    item: str
    en_name: str | None = None
    unit: str
    item_group: str
    item_category: str
    image: dict[str, Any] | None = None


class RecordedPriceCard(BaseModel):
    """Zero-hallucination price card populated exclusively from PriceService."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["available", "no_fresh_price"]
    sort_mode: Literal["lowest", "highest", "median"] = "lowest"
    release_id: UUID
    as_of: date
    max_age_days: int = Field(ge=0)
    used_default_area: bool = False
    item: PriceCardItem
    district: DistrictChoice
    lowest_price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    median_price: Decimal | None = Field(default=None, gt=0, max_digits=14, decimal_places=3)
    premise: str | None = None
    address: str | None = None
    premise_type: str | None = None
    chain: dict[str, Any] | None = None
    observed_on: date | None = None
    age_days: int | None = Field(default=None, ge=0)
    fresh_premise_count: int = Field(default=0, ge=0)
    other_lowest_offers: list[StoreOfferSummary] = Field(default_factory=list)
    has_older_history: bool = False
    latest_history_date: date | None = None
    latest_history_median: Decimal | None = Field(
        default=None, gt=0, max_digits=14, decimal_places=3
    )
    history_observed_days: int = Field(default=0, ge=0)
    item_url: str
    history_url: str


class ItemResolution(BaseModel):
    """Deterministic item resolution result before or alongside location resolution."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "clarify_item", "item_not_found"]
    item: ItemChoice | None = None
    candidates: list[ItemChoice] = Field(default_factory=list)
    extracted_query: str = ""


class LocationResolution(BaseModel):
    """Deterministic location resolution result against the active release."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["resolved", "clarify_location"]
    district: DistrictChoice | None = None
    used_default_area: bool = False
    matched_span: str | None = None
    candidates: list[DistrictChoice] = Field(default_factory=list)


class PriceLookupOutcome(BaseModel):
    """Typed outcome of a deterministic one-item price lookup."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["price_result", "clarify_item", "clarify_location", "item_not_found"]
    release_id: UUID
    as_of: date
    price_card: RecordedPriceCard | None = None
    resolved_item: ItemChoice | None = None
    resolved_district: DistrictChoice | None = None
    item_candidates: list[ItemChoice] = Field(default_factory=list)
    location_candidates: list[DistrictChoice] = Field(default_factory=list)
    browse_url: str = "/"
    extracted_item_query: str = ""


def _normalize_token(token: str) -> str:
    """Light, deterministic singularization for English grocery plurals."""
    low = token.lower()
    if len(low) > 4 and low.endswith("ies"):
        return low[:-3] + "y"
    if len(low) > 4 and low.endswith("oes"):
        return low[:-2]
    if len(low) > 3 and low.endswith("s") and not low.endswith("ss"):
        return low[:-1]
    return low


def normalize_phrase(text: str) -> str:
    """Lowercase alphanumeric normalization collapsing punctuation and extra spaces."""
    return " ".join(_TOKEN_RE.findall(text.lower()))


def normalize_tokens(text: str) -> list[str]:
    """Return lightly singularized lowercase alphanumeric tokens."""
    return [_normalize_token(tok) for tok in _TOKEN_RE.findall(text.lower())]


def extract_unit_tokens(text: str) -> set[str]:
    """Extract normalized pack-size tokens such as '5kg', '1kg', '30biji', '500g'."""
    units: set[str] = set()
    for amount, unit in _UNIT_PATTERN_RE.findall(text):
        u = unit.lower()
        if u in {"gm", "gram"}:
            u = "g"
        elif u in {"litre", "l"}:
            u = "liter"
        clean_amount = amount.rstrip("0").rstrip(".") if "." in amount else amount
        units.add(f"{clean_amount}{u}")
    return units


def load_item_translations(path: Path = DEFAULT_TRANSLATIONS_PATH) -> dict[int, dict[str, Any]]:
    """Load reviewed EN<->BM item translations keyed by official item_code."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    return {int(row["item_code"]): row for row in rows}


class _IndexedItem:
    __slots__ = (
        "choice",
        "bm_norm",
        "bm_base_norm",
        "en_norm",
        "en_base_norm",
        "bm_tokens",
        "bm_base_tokens",
        "en_tokens",
        "en_base_tokens",
        "all_tokens",
        "unit_tokens",
        "bm_head",
        "en_head",
    )

    def __init__(self, choice: ItemChoice) -> None:
        self.choice = choice
        bm_base = _PAREN_RE.sub(" ", choice.item)
        en_base = _PAREN_RE.sub(" ", choice.en_name or "")

        self.bm_norm = " ".join(normalize_tokens(choice.item))
        self.bm_base_norm = " ".join(normalize_tokens(bm_base))
        self.en_norm = " ".join(normalize_tokens(choice.en_name or ""))
        self.en_base_norm = " ".join(normalize_tokens(en_base))

        self.bm_tokens = set(normalize_tokens(choice.item))
        self.bm_base_tokens = set(normalize_tokens(bm_base))
        self.en_tokens = set(normalize_tokens(choice.en_name or ""))
        self.en_base_tokens = set(normalize_tokens(en_base))
        self.unit_tokens = extract_unit_tokens(choice.unit)
        self.all_tokens = (
            self.bm_tokens | self.en_tokens | set(normalize_tokens(choice.unit)) | self.unit_tokens
        )

        bm_seq = normalize_tokens(bm_base)
        en_seq = normalize_tokens(en_base)
        self.bm_head = bm_seq[0] if bm_seq else ""
        self.en_head = en_seq[0] if en_seq else ""


class BilingualItemIndex:
    """Deterministic bilingual (EN/BM/item_code) item matcher scoped to one release."""

    def __init__(self, entries: Iterable[ItemChoice]) -> None:
        self._by_code: dict[int, _IndexedItem] = {}
        self._items: list[_IndexedItem] = []
        vocab: set[str] = set()
        for entry in sorted(entries, key=lambda c: c.item_code):
            indexed = _IndexedItem(entry)
            self._by_code[entry.item_code] = indexed
            self._items.append(indexed)
            vocab.update(indexed.all_tokens)
        self._vocab = sorted(vocab)

    def _fuzzy_correct_tokens(self, tokens: list[str]) -> list[str] | None:
        """Correct genuine spelling typos (len >= 4, cutoff >= 0.80) against catalog vocabulary."""
        changed = False
        corrected: list[str] = []
        for tok in tokens:
            if tok in self._vocab or len(tok) < 4 or tok.isdigit():
                corrected.append(tok)
                continue
            matches = difflib.get_close_matches(tok, self._vocab, n=1, cutoff=0.80)
            if matches:
                corrected.append(matches[0])
                changed = True
            else:
                corrected.append(tok)
        return corrected if changed else None

    @classmethod
    def from_translations_file(
        cls, path: Path = DEFAULT_TRANSLATIONS_PATH
    ) -> BilingualItemIndex:
        """Build an index directly from configs/item_translations.json (useful for unit tests)."""
        translations = load_item_translations(path)
        choices = [
            ItemChoice(
                item_code=code,
                item=str(row["item"]),
                en_name=str(row["en"]) if row.get("en") else None,
                unit=str(row["unit"]),
            )
            for code, row in translations.items()
        ]
        return cls(choices)

    @classmethod
    def from_release_items(
        cls,
        release_items: Iterable[dict[str, Any]],
        translations: dict[int, dict[str, Any]],
    ) -> BilingualItemIndex:
        """Merge active release catalog rows with reviewed English display names."""
        choices: list[ItemChoice] = []
        for row in release_items:
            code = int(row["item_code"])
            tr = translations.get(code)
            choices.append(
                ItemChoice(
                    item_code=code,
                    item=str(row["item"]),
                    en_name=str(tr["en"]) if tr and tr.get("en") else None,
                    unit=str(row["unit"]),
                    item_group=str(row["item_group"]) if row.get("item_group") else None,
                    item_category=str(row["item_category"]) if row.get("item_category") else None,
                )
            )
        return cls(choices)

    def get(self, item_code: int) -> ItemChoice | None:
        hit = self._by_code.get(item_code)
        return hit.choice if hit else None

    def resolve(
        self,
        raw_query: str,
        *,
        selected_item_code: int | None = None,
        max_candidates: int = 6,
    ) -> ItemResolution:
        """Resolve an exact item_code, EN/BM name, or return exact clarification candidates."""
        if selected_item_code is not None:
            hit = self.get(selected_item_code)
            if hit is not None:
                return ItemResolution(
                    status="resolved", item=hit, extracted_query=raw_query.strip()
                )
            return ItemResolution(status="item_not_found", extracted_query=raw_query.strip())

        code_match = _ITEM_CODE_RE.search(raw_query)
        if code_match is not None:
            code = int(code_match.group(1))
            hit = self.get(code)
            if hit is not None:
                return ItemResolution(status="resolved", item=hit, extracted_query=str(code))
            return ItemResolution(status="item_not_found", extracted_query=str(code))

        # Check standalone numeric query like "1110".
        stripped = raw_query.strip()
        if stripped.isdigit():
            hit = self.get(int(stripped))
            if hit is not None:
                return ItemResolution(status="resolved", item=hit, extracted_query=stripped)
            return ItemResolution(status="item_not_found", extracted_query=stripped)

        unit_filters = extract_unit_tokens(raw_query)
        cleaned_text = _UNIT_PATTERN_RE.sub(" ", raw_query)
        raw_tokens = [
            tok for tok in _TOKEN_RE.findall(cleaned_text.lower()) if tok not in _QUERY_STOPWORDS
        ]
        query_tokens = [_normalize_token(tok) for tok in raw_tokens]
        extracted = " ".join(raw_tokens)

        if not query_tokens:
            return ItemResolution(status="item_not_found", extracted_query=extracted)

        return self._resolve_tokens(
            query_tokens=query_tokens,
            extracted=extracted,
            unit_filters=unit_filters,
            max_candidates=max_candidates,
            allow_fuzzy=True,
        )

    def _resolve_tokens(
        self,
        *,
        query_tokens: list[str],
        extracted: str,
        unit_filters: set[str],
        max_candidates: int,
        allow_fuzzy: bool,
    ) -> ItemResolution:
        query_norm = " ".join(query_tokens)

        # Tier 1a: Exact normalized full-name match (respecting unit filter if given).
        full_exact = [
            idx_item
            for idx_item in self._items
            if query_norm in {idx_item.bm_norm, idx_item.en_norm}
            and (not unit_filters or unit_filters.issubset(idx_item.unit_tokens))
        ]
        # Tier 1b: Fall back to parenthetical-stripped base name only when no full match exists.
        exact_matches = full_exact or [
            idx_item
            for idx_item in self._items
            if query_norm in {idx_item.bm_base_norm, idx_item.en_base_norm}
            and (not unit_filters or unit_filters.issubset(idx_item.unit_tokens))
        ]
        if len(exact_matches) == 1:
            return ItemResolution(
                status="resolved",
                item=exact_matches[0].choice,
                extracted_query=extracted,
            )
        if len(exact_matches) > 1:
            return ItemResolution(
                status="clarify_item",
                candidates=[m.choice for m in exact_matches[:max_candidates]],
                extracted_query=extracted,
            )

        # Tier 2: Full token-coverage matching across BM + EN names (and unit filter if given).
        q_set = set(query_tokens)
        full_matches: list[_IndexedItem] = []
        for idx_item in self._items:
            if unit_filters and not unit_filters.issubset(idx_item.unit_tokens):
                continue
            if q_set.issubset(idx_item.all_tokens):
                full_matches.append(idx_item)

        if not full_matches:
            # Tier 3: Bounded fuzzy typo correction as final fallback only.
            if allow_fuzzy:
                corrected = self._fuzzy_correct_tokens(query_tokens)
                if corrected is not None:
                    return self._resolve_tokens(
                        query_tokens=corrected,
                        extracted=" ".join(corrected),
                        unit_filters=unit_filters,
                        max_candidates=max_candidates,
                        allow_fuzzy=False,
                    )
            return ItemResolution(status="item_not_found", extracted_query=extracted)

        if len(full_matches) == 1:
            return ItemResolution(
                status="resolved",
                item=full_matches[0].choice,
                extracted_query=extracted,
            )

        # Narrow incidental parenthetical/modifier matches using general structural tiers:
        # 1) Prefer matches whose non-parenthetical base name contains all query tokens.
        base_matches = [
            m
            for m in full_matches
            if q_set.issubset(m.bm_base_tokens) or q_set.issubset(m.en_base_tokens)
        ]
        pool = base_matches if base_matches else full_matches

        # 2) Prefer matches where the query's leading token is the item's leading head noun
        #    (e.g. 'ayam' -> AYAM BERSIH rather than SARDIN CAP AYAM; 'gula' -> GULA PUTIH/MERAH).
        lead_tok = query_tokens[0]
        head_matches = [m for m in pool if m.bm_head == lead_tok or m.en_head == lead_tok]
        if head_matches:
            pool = head_matches

        # 3) Prefer contiguous phrase match in BM/EN base name if a subset has it.
        if len(query_tokens) >= 2:
            phrase_matches = [
                m
                for m in pool
                if query_norm in m.bm_base_norm or query_norm in m.en_base_norm
            ]
            if phrase_matches:
                pool = phrase_matches

        if len(pool) == 1:
            return ItemResolution(
                status="resolved",
                item=pool[0].choice,
                extracted_query=extracted,
            )

        # Ambiguous (2+ exact products): never guess; return sorted clarification chips.
        ordered = sorted(
            pool,
            key=lambda m: (
                abs(len(m.bm_base_tokens) - len(q_set)),
                m.choice.item_code,
            ),
        )
        return ItemResolution(
            status="clarify_item",
            candidates=[m.choice for m in ordered[:max_candidates]],
            extracted_query=extracted,
        )


class LocationResolver:
    """Deterministic district and whole-state area resolver for one pinned release."""

    def __init__(
        self,
        *,
        districts: Iterable[dict[str, Any]],
        state_areas: Iterable[dict[str, Any]],
        aliases: dict[str, str] | None = None,
    ) -> None:
        self.districts = [
            DistrictChoice(
                district_id=str(d["district_id"]),
                state=str(d["state"]),
                district=str(d["district"]),
                is_state_area=False,
            )
            for d in districts
        ]
        self.state_areas = [
            DistrictChoice(
                district_id=str(s["district_id"]),
                state=str(s["state"]),
                district=str(s["district"]),
                is_state_area=True,
            )
            for s in state_areas
        ]
        self._by_id: dict[str, DistrictChoice] = {
            area.district_id: area for area in (*self.districts, *self.state_areas)
        }
        self._aliases = {normalize_phrase(k): v for k, v in (aliases or LOCATION_ALIASES).items()}

        # Build phrase -> list[DistrictChoice] lookup table.
        # Specific district names take precedence over whole-state names of equal length.
        self._phrase_targets: list[tuple[str, DistrictChoice, bool]] = []
        seen_keys: set[tuple[str, str]] = set()

        for area in self.districts:
            norm = normalize_phrase(area.district)
            if norm and (norm, area.district_id) not in seen_keys:
                self._phrase_targets.append((norm, area, False))
                seen_keys.add((norm, area.district_id))

        for area in self.state_areas:
            norm = normalize_phrase(area.state)
            if norm and (norm, area.district_id) not in seen_keys:
                self._phrase_targets.append((norm, area, True))
                seen_keys.add((norm, area.district_id))
            for prefix in ("seluruh ", "all of ", "negeri "):
                prefixed = f"{prefix}{norm}"
                if (prefixed, area.district_id) not in seen_keys:
                    self._phrase_targets.append((prefixed, area, True))
                    seen_keys.add((prefixed, area.district_id))

        # Map reviewed aliases to matching district or state_area in this release.
        for alias_norm, canonical in self._aliases.items():
            canon_norm = normalize_phrase(canonical)
            matched_area = next(
                (a for a in self.districts if normalize_phrase(a.district) == canon_norm),
                None,
            ) or next(
                (a for a in self.state_areas if normalize_phrase(a.state) == canon_norm),
                None,
            )
            if matched_area is not None and (alias_norm, matched_area.district_id) not in seen_keys:
                self._phrase_targets.append((alias_norm, matched_area, matched_area.is_state_area))
                seen_keys.add((alias_norm, matched_area.district_id))

        # Match longest phrases first so 'Johor Bahru' beats 'Johor'.
        self._phrase_targets.sort(
            key=lambda entry: (-len(entry[0]), entry[2], entry[1].district_id)
        )

    def get(self, district_id: str) -> DistrictChoice | None:
        return self._by_id.get(district_id)

    def default_suggestions(self, limit: int = 6) -> list[DistrictChoice]:
        """Return a deterministic sample of available areas for location clarification chips."""
        ordered = [*self.districts[:limit]]
        if len(ordered) < limit:
            ordered.extend(self.state_areas[: limit - len(ordered)])
        return ordered

    def resolve(
        self,
        raw_query: str,
        *,
        selected_district_id: str | None = None,
        default_district_id: str | None = None,
    ) -> LocationResolution:
        """Resolve an explicit selection, query-mentioned location, or UI default area."""
        if selected_district_id:
            area = self.get(selected_district_id)
            if area is not None:
                return LocationResolution(
                    status="resolved",
                    district=area,
                    used_default_area=False,
                )

        norm_query = f" {normalize_phrase(raw_query)} "
        for phrase, area, _ in self._phrase_targets:
            if f" {phrase} " in norm_query:
                return LocationResolution(
                    status="resolved",
                    district=area,
                    used_default_area=False,
                    matched_span=phrase,
                )

        # Final bounded fuzzy fallback for minor location typos (e.g. 'jhor bahru').
        fuzzy_hit = self._fuzzy_resolve_location(raw_query)
        if fuzzy_hit is not None:
            return LocationResolution(
                status="resolved",
                district=fuzzy_hit[0],
                used_default_area=False,
                matched_span=fuzzy_hit[1],
            )

        if default_district_id:
            default_area = self.get(default_district_id)
            if default_area is not None:
                return LocationResolution(
                    status="resolved",
                    district=default_area,
                    used_default_area=True,
                )

        return LocationResolution(
            status="clarify_location",
            candidates=self.default_suggestions(),
        )

    def _fuzzy_resolve_location(self, raw_query: str) -> tuple[DistrictChoice, str] | None:
        tokens = normalize_phrase(raw_query).split()
        if not tokens:
            return None
        phrase_map = {
            phrase: area
            for phrase, area, _ in self._phrase_targets
            if len(phrase) >= 5 and not phrase.startswith(("seluruh ", "all of ", "negeri "))
        }
        phrases = list(phrase_map.keys())
        for n_gram in (2, 1):
            for i in range(len(tokens) - n_gram + 1):
                candidate = " ".join(tokens[i : i + n_gram])
                if len(candidate) < 5 or candidate in _QUERY_STOPWORDS:
                    continue
                close = difflib.get_close_matches(candidate, phrases, n=1, cutoff=0.82)
                if close:
                    return phrase_map[close[0]], candidate
        return None

    def resolve_all(self, raw_query: str, *, max_areas: int = 5) -> list[DistrictChoice]:
        """Extract up to max_areas distinct non-overlapping districts/states mentioned in query."""
        remaining = f" {normalize_phrase(raw_query)} "
        found: list[DistrictChoice] = []
        seen_ids: set[str] = set()
        for phrase, area, _ in self._phrase_targets:
            padded = f" {phrase} "
            if padded in remaining and area.district_id not in seen_ids:
                found.append(area)
                seen_ids.add(area.district_id)
                remaining = remaining.replace(padded, " ", 1)
                if len(found) >= max_areas:
                    break
        return found

    def districts_in_state(self, state_query: str) -> tuple[str | None, list[DistrictChoice]]:
        """Return canonical state name and all represented districts in that state."""
        res = self.resolve(state_query)
        if res.status != "resolved" or res.district is None:
            return None, []
        canonical_state = res.district.state
        return canonical_state, [d for d in self.districts if d.state == canonical_state]

    def strip_matched_location(self, raw_query: str, matched_span: str | None) -> str:
        """Remove the matched location phrase from raw_query before item resolution."""
        if not matched_span:
            return raw_query
        tokens = matched_span.split()
        pattern = re.compile(
            r"\b" + r"[\s.,/-]+".join(re.escape(tok) for tok in tokens) + r"\b",
            re.IGNORECASE,
        )
        return pattern.sub(" ", raw_query)


class PriceLookupEngine:
    """Zero-hallucination single-item price lookup engine reusing PriceService."""

    def __init__(
        self,
        price_service: PriceService,
        *,
        translations_path: Path = DEFAULT_TRANSLATIONS_PATH,
    ) -> None:
        self.price_service = price_service
        self.translations = load_item_translations(translations_path)

    def lookup(
        self,
        query: str,
        *,
        selected_item_code: int | None = None,
        selected_district_id: str | None = None,
        default_district_id: str | None = None,
        sort_mode: Literal["lowest", "highest", "median"] = "lowest",
        as_of: date | None = None,
        release_id: UUID | None = None,
        price_limit: int = 5,
    ) -> PriceLookupOutcome:
        """Resolve item + area deterministically and return a RecordedPriceCard or clarification."""
        loc_payload = self.price_service.locations(release_id=release_id)
        pinned_release_id: UUID = loc_payload["release_id"]
        effective_as_of: date = as_of or loc_payload["as_of"]

        location_resolver = LocationResolver(
            districts=loc_payload["districts"],
            state_areas=loc_payload["state_areas"],
        )
        loc_res = location_resolver.resolve(
            query,
            selected_district_id=selected_district_id,
            default_district_id=default_district_id,
        )

        item_query_text = location_resolver.strip_matched_location(query, loc_res.matched_span)
        release_items = self.price_service.repository.all_items(pinned_release_id)
        item_index = BilingualItemIndex.from_release_items(release_items, self.translations)
        item_res = item_index.resolve(item_query_text, selected_item_code=selected_item_code)

        if item_res.status == "item_not_found":
            return PriceLookupOutcome(
                status="item_not_found",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                resolved_district=loc_res.district,
                browse_url="/",
                extracted_item_query=item_res.extracted_query,
            )

        if item_res.status == "clarify_item":
            return PriceLookupOutcome(
                status="clarify_item",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                resolved_district=loc_res.district,
                item_candidates=item_res.candidates,
                extracted_item_query=item_res.extracted_query,
            )

        assert item_res.item is not None
        if loc_res.status == "clarify_location" or loc_res.district is None:
            return PriceLookupOutcome(
                status="clarify_location",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                resolved_item=item_res.item,
                location_candidates=loc_res.candidates,
                extracted_item_query=item_res.extracted_query,
            )

        card = self._build_price_card(
            item_choice=item_res.item,
            district_choice=loc_res.district,
            used_default_area=loc_res.used_default_area,
            sort_mode=sort_mode,
            as_of=effective_as_of,
            release_id=pinned_release_id,
            limit=price_limit,
        )
        return PriceLookupOutcome(
            status="price_result",
            release_id=pinned_release_id,
            as_of=effective_as_of,
            price_card=card,
            resolved_item=item_res.item,
            resolved_district=loc_res.district,
            extracted_item_query=item_res.extracted_query,
        )

    def _build_price_card(
        self,
        *,
        item_choice: ItemChoice,
        district_choice: DistrictChoice,
        used_default_area: bool,
        sort_mode: Literal["lowest", "highest", "median"],
        as_of: date,
        release_id: UUID,
        limit: int,
    ) -> RecordedPriceCard:
        sort_dir = "highest" if sort_mode == "highest" else "lowest"
        try:
            prices_resp = self.price_service.prices(
                item_choice.item_code,
                district_choice.district_id,
                as_of=as_of,
                release_id=release_id,
                limit=limit,
                sort=sort_dir,
            )
        except TypeError:
            prices_resp = self.price_service.prices(
                item_choice.item_code,
                district_choice.district_id,
                as_of=as_of,
                release_id=release_id,
                limit=limit,
            )
        item_row = prices_resp["item"]
        card_item = PriceCardItem(
            item_code=int(item_row["item_code"]),
            item=str(item_row["item"]),
            en_name=item_choice.en_name,
            unit=str(item_row["unit"]),
            item_group=str(item_row["item_group"]),
            item_category=str(item_row["item_category"]),
            image=item_row.get("image"),
        )

        qs = urlencode({"district": district_choice.district_id})
        item_url = f"/items/{card_item.item_code}?{qs}"
        history_url = f"{item_url}#price-history"

        rows = prices_resp["prices"]
        if rows:
            best = rows[0]
            median_val: Decimal | None = None
            if sort_mode == "median" and hasattr(self.price_service, "price_median"):
                median_val = self.price_service.price_median(
                    item_choice.item_code,
                    district_choice.district_id,
                    as_of=as_of,
                    release_id=release_id,
                )
            elif sort_mode == "median":
                sorted_p = sorted(r["price"] for r in rows)
                median_val = sorted_p[len(sorted_p) // 2]
            others = [
                StoreOfferSummary(
                    premise_code=int(r["premise_code"]),
                    premise=str(r["premise"]),
                    address=r.get("address"),
                    premise_type=r.get("premise_type"),
                    price=r["price"],
                    observed_on=r["observed_on"],
                    age_days=int(r["age_days"]),
                    chain=r.get("chain"),
                )
                for r in rows[1:]
            ]
            return RecordedPriceCard(
                status="available",
                sort_mode=sort_mode,
                release_id=prices_resp["release_id"],
                as_of=prices_resp["as_of"],
                max_age_days=int(prices_resp["max_age_days"]),
                used_default_area=used_default_area,
                item=card_item,
                district=district_choice,
                lowest_price=best["price"],
                median_price=median_val,
                premise=str(best["premise"]),
                address=best.get("address"),
                premise_type=best.get("premise_type"),
                chain=best.get("chain"),
                observed_on=best["observed_on"],
                age_days=int(best["age_days"]),
                fresh_premise_count=int(prices_resp["total"]),
                other_lowest_offers=others,
                item_url=item_url,
                history_url=history_url,
            )

        # No fresh observation within max_age_days: inspect older history cleanly.
        has_older = False
        latest_hist_date: date | None = None
        latest_hist_median: Decimal | None = None
        observed_days = 0
        try:
            hist = self.price_service.history(
                card_item.item_code,
                district_choice.district_id,
                end=as_of,
                release_id=release_id,
            )
            observed_days = int(hist["observed_days"])
            observed_points = [p for p in hist["points"] if p["median_price"] is not None]
            if observed_points:
                has_older = True
                last = observed_points[-1]
                latest_hist_date = last["date"]
                latest_hist_median = last["median_price"]
        except ReadError:
            pass

        return RecordedPriceCard(
            status="no_fresh_price",
            sort_mode=sort_mode,
            release_id=prices_resp["release_id"],
            as_of=prices_resp["as_of"],
            max_age_days=int(prices_resp["max_age_days"]),
            used_default_area=used_default_area,
            item=card_item,
            district=district_choice,
            fresh_premise_count=0,
            has_older_history=has_older,
            latest_history_date=latest_hist_date,
            latest_history_median=latest_hist_median,
            history_observed_days=observed_days,
            item_url=item_url,
            history_url=history_url,
        )
