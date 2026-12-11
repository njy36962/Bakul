"""Deterministic category-browsing and cross-area comparison executors for Ask Bakul v2."""

from __future__ import annotations

import difflib
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from bakul_bijak.price_service import PriceService
from bakul_bijak.rag.resolver import (
    DEFAULT_TRANSLATIONS_PATH,
    BilingualItemIndex,
    DistrictChoice,
    ItemChoice,
    LocationResolver,
    PriceCardItem,
    load_item_translations,
    normalize_phrase,
    normalize_tokens,
)

# Reviewed official KPDN/PriceCatcher categories matching apps/web/src/lib/language.ts.
CATEGORY_ENGLISH_NAMES: dict[str, str] = {
    "AYAM": "Chicken",
    "BAHAN LAUT": "Seafood",
    "BAHAN-BAHAN MINUMAN": "Drink ingredients",
    "BAWANG": "Onions and garlic",
    "BERAS": "Rice",
    "BIHUN": "Rice vermicelli",
    "BUAH-BUAHAN": "Fruit",
    "CILI KERING": "Dried chillies",
    "DAGING": "Meat",
    "ESEN DAN RAGI": "Flavouring and raising agents",
    "GULA": "Sugar",
    "HASIL LAUT KERING": "Dried seafood",
    "IKAN DALAM TIN": "Canned fish",
    "IKAN DARAT": "Freshwater fish",
    "KACANG": "Nuts and pulses",
    "KELAPA": "Coconut",
    "KICAP DAN SOS": "Soy sauce and condiments",
    "KRIMER DAN SUSU TEPUNG": "Creamer and milk powder",
    "LAMPIN PAKAI BUANG": "Disposable nappies",
    "MAKANAN BAYI": "Baby food",
    "MEE/KUETIAU": "Fresh noodles",
    "MENTEGA": "Butter",
    "MI SEGERA": "Instant noodles",
    "MINYAK DAN LEMAK": "Oils and fats",
    "PENJAGAAN DIRI": "Personal care",
    "PENJAGAAN RUMAH": "Household care",
    "REMPAH RATUS (BERBUNGKUS)": "Packaged spices",
    "REMPAH RATUS (TIDAK BERBUNGKUS)": "Loose spices",
    "SANTAN (KOTAK)": "Carton coconut milk",
    "SAPUAN (SPREADS)": "Spreads",
    "SAYUR-SAYURAN": "Vegetables",
    "SUSU BAYI": "Infant formula",
    "TELUR": "Eggs",
    "TEPUNG": "Flour",
    "TERSEDIA MINUM": "Ready-to-drink beverages",
    "UBI KENTANG": "Potatoes",
}

# Common bilingual shopper synonyms -> official category codes.
CATEGORY_SYNONYMS: dict[str, str] = {
    "vegetable": "SAYUR-SAYURAN",
    "vegetables": "SAYUR-SAYURAN",
    "veggie": "SAYUR-SAYURAN",
    "veggies": "SAYUR-SAYURAN",
    "vege": "SAYUR-SAYURAN",
    "sayur": "SAYUR-SAYURAN",
    "sayuran": "SAYUR-SAYURAN",
    "sayur sayuran": "SAYUR-SAYURAN",
    "fruit": "BUAH-BUAHAN",
    "fruits": "BUAH-BUAHAN",
    "buah": "BUAH-BUAHAN",
    "buahan": "BUAH-BUAHAN",
    "buah buahan": "BUAH-BUAHAN",
    "seafood": "BAHAN LAUT",
    "fish": "BAHAN LAUT",
    "ikan": "BAHAN LAUT",
    "hasil laut": "BAHAN LAUT",
    "bahan laut": "BAHAN LAUT",
    "freshwater fish": "IKAN DARAT",
    "ikan darat": "IKAN DARAT",
    "chicken": "AYAM",
    "ayam": "AYAM",
    "egg": "TELUR",
    "eggs": "TELUR",
    "telur": "TELUR",
    "meat": "DAGING",
    "beef": "DAGING",
    "mutton": "DAGING",
    "daging": "DAGING",
    "rice": "BERAS",
    "beras": "BERAS",
    "sugar": "GULA",
    "gula": "GULA",
    "oil": "MINYAK DAN LEMAK",
    "cooking oil": "MINYAK DAN LEMAK",
    "minyak": "MINYAK DAN LEMAK",
    "minyak masak": "MINYAK DAN LEMAK",
    "onion": "BAWANG",
    "onions": "BAWANG",
    "garlic": "BAWANG",
    "bawang": "BAWANG",
    "potato": "UBI KENTANG",
    "potatoes": "UBI KENTANG",
    "kentang": "UBI KENTANG",
    "flour": "TEPUNG",
    "tepung": "TEPUNG",
    "drinks": "TERSEDIA MINUM",
    "beverage": "TERSEDIA MINUM",
    "beverages": "TERSEDIA MINUM",
    "minuman": "TERSEDIA MINUM",
    "sauce": "KICAP DAN SOS",
    "sauces": "KICAP DAN SOS",
    "kicap": "KICAP DAN SOS",
    "sos": "KICAP DAN SOS",
    "noodles": "MEE/KUETIAU",
    "instant noodles": "MI SEGERA",
    "spices": "REMPAH RATUS (BERBUNGKUS)",
    "rempah": "REMPAH RATUS (BERBUNGKUS)",
    "coconut": "KELAPA",
    "kelapa": "KELAPA",
    "milk": "KRIMER DAN SUSU TEPUNG",
    "susu": "KRIMER DAN SUSU TEPUNG",
    "baby food": "MAKANAN BAYI",
    "infant formula": "SUSU BAYI",
    "diapers": "LAMPIN PAKAI BUANG",
    "nappies": "LAMPIN PAKAI BUANG",
    "lampin": "LAMPIN PAKAI BUANG",
    "canned fish": "IKAN DALAM TIN",
    "sardines": "IKAN DALAM TIN",
    "sardin": "IKAN DALAM TIN",
    "butter": "MENTEGA",
    "mentega": "MENTEGA",
}


class CategoryItemSummary(BaseModel):
    """Single item row rendered inside a CategoryListCard."""

    model_config = ConfigDict(extra="forbid")

    item_code: int = Field(gt=0)
    item: str
    en_name: str | None = None
    unit: str
    status: Literal["available", "unavailable"]
    lowest_price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    fresh_premise_count: int = Field(default=0, ge=0)
    last_observed_on: date | None = None
    image: dict[str, Any] | None = None
    item_url: str


class CategoryListCard(BaseModel):
    """Typed category-and-area browsing card populated directly from PriceService.catalogue()."""

    model_config = ConfigDict(extra="forbid")

    category_code: str
    category_en: str
    district: DistrictChoice
    release_id: UUID
    as_of: date
    max_age_days: int = Field(ge=0)
    used_default_area: bool = False
    sort_mode: Literal["lowest", "highest", "name"] = "lowest"
    total_items: int = Field(ge=0)
    available_count: int = Field(ge=0)
    items: list[CategoryItemSummary] = Field(default_factory=list)
    browse_url: str


class AreaComparisonRow(BaseModel):
    """Single district or state row inside an AreaComparisonCard."""

    model_config = ConfigDict(extra="forbid")

    district: DistrictChoice
    status: Literal["available", "no_fresh_price"]
    price: Decimal | None = Field(default=None, gt=0, max_digits=12, decimal_places=2)
    premise: str | None = None
    observed_on: date | None = None
    fresh_premise_count: int = Field(default=0, ge=0)
    item_url: str


class AreaComparisonCard(BaseModel):
    """Typed cross-area price comparison card populated directly from PriceService.prices()."""

    model_config = ConfigDict(extra="forbid")

    item: PriceCardItem
    sort_mode: Literal["lowest", "highest"] = "lowest"
    scope_label: str
    release_id: UUID
    as_of: date
    max_age_days: int = Field(ge=0)
    best_district_id: str | None = None
    rows: list[AreaComparisonRow] = Field(default_factory=list)


class CategoryLookupOutcome(BaseModel):
    """Outcome of a deterministic category-and-area browse request."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["category_list", "clarify_location", "category_not_found"]
    release_id: UUID
    as_of: date
    category_card: CategoryListCard | None = None
    category_code: str | None = None
    category_en: str | None = None
    location_candidates: list[DistrictChoice] = Field(default_factory=list)
    available_categories: list[str] = Field(default_factory=list)


class AreaComparisonOutcome(BaseModel):
    """Outcome of a deterministic cross-area comparison request."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["area_comparison", "clarify_item", "clarify_location", "item_not_found"]
    release_id: UUID
    as_of: date
    comparison_card: AreaComparisonCard | None = None
    resolved_item: ItemChoice | None = None
    item_candidates: list[ItemChoice] = Field(default_factory=list)
    location_candidates: list[DistrictChoice] = Field(default_factory=list)


class BilingualCategoryIndex:
    """Deterministic bilingual + bounded fuzzy category matcher against active categories."""

    def __init__(self, active_categories: list[str]) -> None:
        self.active_set = set(active_categories)
        self.active_sorted = sorted(self.active_set)
        self._alias_map: dict[str, str] = {}

        for cat in self.active_sorted:
            norm_bm = normalize_phrase(cat)
            if norm_bm:
                self._alias_map[norm_bm] = cat
            en = CATEGORY_ENGLISH_NAMES.get(cat)
            if en:
                self._alias_map[normalize_phrase(en)] = cat

        for alias, cat in CATEGORY_SYNONYMS.items():
            if cat in self.active_set:
                self._alias_map[normalize_phrase(alias)] = cat

        self._aliases = sorted(self._alias_map.keys(), key=lambda a: (-len(a), a))

    def resolve(self, raw_query: str) -> tuple[str, str] | None:
        """Return (official_category_code, english_label) or None if no category matches."""
        norm = normalize_phrase(raw_query)
        if not norm:
            return None

        # 1. Exact alias match
        if norm in self._alias_map:
            cat = self._alias_map[norm]
            return cat, CATEGORY_ENGLISH_NAMES.get(cat, cat.title())

        # 2. Substring phrase match (longest alias first)
        padded = f" {norm} "
        for alias in self._aliases:
            if f" {alias} " in padded:
                cat = self._alias_map[alias]
                return cat, CATEGORY_ENGLISH_NAMES.get(cat, cat.title())

        # 3. Token-level exact or bounded fuzzy match (e.g. 'vegatables' -> 'vegetables')
        tokens = normalize_tokens(raw_query)
        alias_list = list(self._alias_map.keys())
        for tok in tokens:
            if tok in self._alias_map:
                cat = self._alias_map[tok]
                return cat, CATEGORY_ENGLISH_NAMES.get(cat, cat.title())
            if len(tok) >= 4:
                close = difflib.get_close_matches(tok, alias_list, n=1, cutoff=0.78)
                if close:
                    cat = self._alias_map[close[0]]
                    return cat, CATEGORY_ENGLISH_NAMES.get(cat, cat.title())
        return None


class CategoryLookupEngine:
    """Zero-hallucination category listing executor reusing PriceService.catalogue()."""

    def __init__(
        self,
        price_service: PriceService,
        *,
        translations_path: Path = DEFAULT_TRANSLATIONS_PATH,
    ) -> None:
        self.price_service = price_service
        self.translations = load_item_translations(translations_path)

    def browse(
        self,
        category_query: str,
        *,
        area_query: str = "",
        selected_district_id: str | None = None,
        default_district_id: str | None = None,
        sort_mode: Literal["lowest", "highest", "name"] = "lowest",
        as_of: date | None = None,
        release_id: UUID | None = None,
    ) -> CategoryLookupOutcome:
        loc_payload = self.price_service.locations(release_id=release_id)
        pinned_release_id: UUID = loc_payload["release_id"]
        effective_as_of: date = as_of or loc_payload["as_of"]

        release_items = self.price_service.repository.all_items(pinned_release_id)
        active_cats = sorted(
            {str(row["item_category"]) for row in release_items if row.get("item_category")}
        )
        cat_index = BilingualCategoryIndex(active_cats)
        cat_match = cat_index.resolve(category_query)

        if cat_match is None:
            return CategoryLookupOutcome(
                status="category_not_found",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                available_categories=[CATEGORY_ENGLISH_NAMES.get(c, c) for c in active_cats[:8]],
            )

        category_code, category_en = cat_match
        loc_resolver = LocationResolver(
            districts=loc_payload["districts"],
            state_areas=loc_payload["state_areas"],
        )
        loc_res = loc_resolver.resolve(
            area_query,
            selected_district_id=selected_district_id,
            default_district_id=default_district_id,
        )
        if loc_res.status == "clarify_location" or loc_res.district is None:
            return CategoryLookupOutcome(
                status="clarify_location",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                category_code=category_code,
                category_en=category_en,
                location_candidates=loc_res.candidates,
            )

        district = loc_res.district
        cat_resp = self.price_service.catalogue(
            district.district_id,
            category=category_code,
            as_of=effective_as_of,
            limit=50,
            release_id=pinned_release_id,
        )

        summaries: list[CategoryItemSummary] = []
        for row in cat_resp["items"]:
            code = int(row["item_code"])
            tr = self.translations.get(code)
            en_name = str(tr["en"]) if tr and tr.get("en") else None
            qs = urlencode({"district": district.district_id})
            summaries.append(
                CategoryItemSummary(
                    item_code=code,
                    item=str(row["item"]),
                    en_name=en_name,
                    unit=str(row["unit"]),
                    status="available" if row["status"] == "available" else "unavailable",
                    lowest_price=row["lowest_price"],
                    fresh_premise_count=int(row["fresh_premise_count"]),
                    last_observed_on=row.get("last_observed_on"),
                    image=row.get("image"),
                    item_url=f"/items/{code}?{qs}",
                )
            )

        if sort_mode == "highest":
            summaries.sort(
                key=lambda it: (
                    it.lowest_price is None,
                    -(it.lowest_price or Decimal("0")),
                    it.item_code,
                )
            )
        elif sort_mode == "name":
            summaries.sort(key=lambda it: ((it.en_name or it.item).lower(), it.item_code))
        else:
            summaries.sort(
                key=lambda it: (
                    it.lowest_price is None,
                    it.lowest_price if it.lowest_price is not None else Decimal("999999"),
                    it.item_code,
                )
            )

        available_count = sum(1 for it in summaries if it.status == "available")
        browse_qs = urlencode({"district": district.district_id, "category": category_code})
        card = CategoryListCard(
            category_code=category_code,
            category_en=category_en,
            district=district,
            release_id=pinned_release_id,
            as_of=effective_as_of,
            max_age_days=int(cat_resp["max_age_days"]),
            used_default_area=loc_res.used_default_area,
            sort_mode=sort_mode,
            total_items=int(cat_resp["total"]),
            available_count=available_count,
            items=summaries,
            browse_url=f"/?{browse_qs}",
        )
        return CategoryLookupOutcome(
            status="category_list",
            release_id=pinned_release_id,
            as_of=effective_as_of,
            category_card=card,
            category_code=category_code,
            category_en=category_en,
        )


class AreaComparisonEngine:
    """Zero-hallucination cross-area price comparison reusing PriceService.prices()."""

    def __init__(
        self,
        price_service: PriceService,
        *,
        translations_path: Path = DEFAULT_TRANSLATIONS_PATH,
    ) -> None:
        self.price_service = price_service
        self.translations = load_item_translations(translations_path)

    def compare(
        self,
        item_query: str,
        *,
        area_queries: list[str] | None = None,
        scope_state: str | None = None,
        selected_item_code: int | None = None,
        sort_mode: Literal["lowest", "highest"] = "lowest",
        as_of: date | None = None,
        release_id: UUID | None = None,
    ) -> AreaComparisonOutcome:
        loc_payload = self.price_service.locations(release_id=release_id)
        pinned_release_id: UUID = loc_payload["release_id"]
        effective_as_of: date = as_of or loc_payload["as_of"]

        loc_resolver = LocationResolver(
            districts=loc_payload["districts"],
            state_areas=loc_payload["state_areas"],
        )

        target_areas: list[DistrictChoice] = []
        scope_label = ""

        all_states_sentinels = {
            "all states",
            "all_states",
            "all",
            "every state",
            "each state",
            "malaysia",
            "nationwide",
            "semua negeri",
            "seluruh malaysia",
            "seluruh negara",
        }
        if scope_state:
            norm_scope = normalize_phrase(scope_state)
            if norm_scope in all_states_sentinels or scope_state.strip().lower() == "all_states":
                target_areas = list(loc_resolver.state_areas)
                scope_label = "All states"
            else:
                canon_state, state_districts = loc_resolver.districts_in_state(scope_state)
                if canon_state and state_districts:
                    target_areas = state_districts[:12]
                    scope_label = canon_state

        if not target_areas and area_queries:
            seen_ids: set[str] = set()
            for aq in area_queries:
                for hit in loc_resolver.resolve_all(aq, max_areas=5):
                    if hit.district_id not in seen_ids:
                        seen_ids.add(hit.district_id)
                        target_areas.append(hit)
                if not target_areas:
                    single = loc_resolver.resolve(aq)
                    if (
                        single.status == "resolved"
                        and single.district
                        and single.district.district_id not in seen_ids
                    ):
                        seen_ids.add(single.district.district_id)
                        target_areas.append(single.district)
            if len(target_areas) == 1 and target_areas[0].is_state_area:
                canon_state, state_districts = loc_resolver.districts_in_state(
                    target_areas[0].state
                )
                if len(state_districts) >= 2:
                    target_areas = state_districts[:12]
                    scope_label = canon_state or target_areas[0].state
            else:
                scope_label = " vs ".join(a.district for a in target_areas)

        cleaned_item_query = item_query
        for area in target_areas:
            cleaned_item_query = loc_resolver.strip_matched_location(
                cleaned_item_query, normalize_phrase(area.district)
            )
            cleaned_item_query = loc_resolver.strip_matched_location(
                cleaned_item_query, normalize_phrase(area.state)
            )
        for alias_key in ("jb", "kl", "pj", "kk", "ns", "n9", "penang", "malacca"):
            cleaned_item_query = loc_resolver.strip_matched_location(cleaned_item_query, alias_key)

        release_items = self.price_service.repository.all_items(pinned_release_id)
        item_index = BilingualItemIndex.from_release_items(release_items, self.translations)
        item_res = item_index.resolve(cleaned_item_query, selected_item_code=selected_item_code)

        if item_res.status == "item_not_found":
            return AreaComparisonOutcome(
                status="item_not_found",
                release_id=pinned_release_id,
                as_of=effective_as_of,
            )

        if item_res.status == "clarify_item":
            return AreaComparisonOutcome(
                status="clarify_item",
                release_id=pinned_release_id,
                as_of=effective_as_of,
                item_candidates=item_res.candidates,
            )

        assert item_res.item is not None
        if len(target_areas) < 2:
            # If no explicit areas or only 1 area given, compare across top available districts.
            if len(loc_resolver.districts) >= 2:
                target_areas = loc_resolver.districts[:6]
                scope_label = "Represented districts"
            else:
                return AreaComparisonOutcome(
                    status="clarify_location",
                    release_id=pinned_release_id,
                    as_of=effective_as_of,
                    resolved_item=item_res.item,
                    location_candidates=loc_resolver.default_suggestions(),
                )

        rows: list[AreaComparisonRow] = []
        card_item: PriceCardItem | None = None
        max_age_days = 7

        for area in target_areas:
            try:
                prices_resp = self.price_service.prices(
                    item_res.item.item_code,
                    area.district_id,
                    as_of=effective_as_of,
                    release_id=pinned_release_id,
                    limit=1,
                    sort=sort_mode,
                )
            except TypeError:
                prices_resp = self.price_service.prices(
                    item_res.item.item_code,
                    area.district_id,
                    as_of=effective_as_of,
                    release_id=pinned_release_id,
                    limit=1,
                )
            max_age_days = int(prices_resp["max_age_days"])
            if card_item is None:
                item_row = prices_resp["item"]
                card_item = PriceCardItem(
                    item_code=int(item_row["item_code"]),
                    item=str(item_row["item"]),
                    en_name=item_res.item.en_name,
                    unit=str(item_row["unit"]),
                    item_group=str(item_row["item_group"]),
                    item_category=str(item_row["item_category"]),
                    image=item_row.get("image"),
                )

            qs = urlencode({"district": area.district_id})
            item_url = f"/items/{item_res.item.item_code}?{qs}"
            price_list = prices_resp["prices"]
            if price_list:
                best = price_list[0]
                rows.append(
                    AreaComparisonRow(
                        district=area,
                        status="available",
                        price=best["price"],
                        premise=str(best["premise"]),
                        observed_on=best["observed_on"],
                        fresh_premise_count=int(prices_resp["total"]),
                        item_url=item_url,
                    )
                )
            else:
                rows.append(
                    AreaComparisonRow(
                        district=area,
                        status="no_fresh_price",
                        fresh_premise_count=0,
                        item_url=item_url,
                    )
                )

        if sort_mode == "highest":
            rows.sort(
                key=lambda r: (
                    r.price is None,
                    -(r.price or Decimal("0")),
                    r.district.district,
                )
            )
        else:
            rows.sort(
                key=lambda r: (
                    r.price is None,
                    r.price if r.price is not None else Decimal("999999"),
                    r.district.district,
                )
            )

        best_id = next((r.district.district_id for r in rows if r.status == "available"), None)
        assert card_item is not None
        card = AreaComparisonCard(
            item=card_item,
            sort_mode=sort_mode,
            scope_label=scope_label,
            release_id=pinned_release_id,
            as_of=effective_as_of,
            max_age_days=max_age_days,
            best_district_id=best_id,
            rows=rows,
        )
        return AreaComparisonOutcome(
            status="area_comparison",
            release_id=pinned_release_id,
            as_of=effective_as_of,
            comparison_card=card,
            resolved_item=item_res.item,
        )
