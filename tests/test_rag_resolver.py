"""Unit and PostgreSQL integration tests for Phase 3 bilingual resolver and RecordedPriceCard."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path
from uuid import UUID

from bakul_bijak.price_service import PriceService, state_areas
from bakul_bijak.publication import publish_release
from bakul_bijak.rag.corpus import load_corpus_manifest, load_eval_set
from bakul_bijak.rag.resolver import (
    BilingualItemIndex,
    LocationResolver,
    PriceLookupEngine,
    load_item_translations,
)
from bakul_bijak.repository import PriceRepository
from pipelines.ingest import build_release

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "configs" / "rag" / "corpus.yaml"
EVAL_SET_PATH = REPO_ROOT / "configs" / "rag" / "eval_set.json"
TRANSLATIONS_PATH = REPO_ROOT / "configs" / "item_translations.json"

_SAMPLE_DISTRICTS = [
    {"district_id": "johor-johor-bahru", "state": "Johor", "district": "Johor Bahru"},
    {"district_id": "johor-batu-pahat", "state": "Johor", "district": "Batu Pahat"},
    {"district_id": "perak-kinta", "state": "Perak", "district": "Kinta"},
    {
        "district_id": "wp-kuala-lumpur",
        "state": "W.P. Kuala Lumpur",
        "district": "W.P. Kuala Lumpur",
    },
    {"district_id": "pulau-pinang-timur-laut", "state": "Pulau Pinang", "district": "Timur Laut"},
]


def _make_location_resolver() -> LocationResolver:
    return LocationResolver(
        districts=_SAMPLE_DISTRICTS,
        state_areas=state_areas(_SAMPLE_DISTRICTS),
    )


def test_eval_set_price_lookup_cases_resolve_deterministically() -> None:
    """Verify all 24 frozen price_lookup cases match expected intent, items, and locations."""
    _, sections = load_corpus_manifest(MANIFEST_PATH, REPO_ROOT)
    eval_set = load_eval_set(EVAL_SET_PATH, sections, TRANSLATIONS_PATH)
    item_index = BilingualItemIndex.from_translations_file(TRANSLATIONS_PATH)
    loc_resolver = _make_location_resolver()

    price_cases = [c for c in eval_set.cases if c.category == "price_lookup"]
    assert len(price_cases) == 24

    for case in price_cases:
        loc_res = loc_resolver.resolve(case.query)
        stripped = loc_resolver.strip_matched_location(case.query, loc_res.matched_span)
        item_res = item_index.resolve(stripped)

        if case.expected_intent == "price_lookup":
            assert item_res.status == "resolved", f"{case.id}: got {item_res}"
            assert item_res.item is not None
            assert item_res.item.item_code == case.expected_item_code, f"{case.id}"
            assert loc_res.status == "resolved", f"{case.id}: missing location"
            assert loc_res.district is not None
            assert case.expected_location_query is not None
            assert loc_res.district.district == case.expected_location_query, f"{case.id}"

        elif case.expected_intent == "clarify_item":
            assert item_res.status == "clarify_item", f"{case.id}: got {item_res}"
            returned_codes = {c.item_code for c in item_res.candidates}
            assert set(case.expected_candidate_codes).issubset(returned_codes), (
                f"{case.id}: expected {case.expected_candidate_codes} subset of {returned_codes}"
            )
            assert loc_res.status == "resolved", f"{case.id}"

        elif case.expected_intent == "clarify_location":
            assert item_res.status == "resolved", f"{case.id}: got {item_res}"
            assert item_res.item is not None
            assert item_res.item.item_code == case.expected_item_code, f"{case.id}"
            assert loc_res.status == "clarify_location", f"{case.id}"

        elif case.expected_intent == "item_not_found":
            assert item_res.status == "item_not_found", f"{case.id}: got {item_res}"


def test_location_aliases_and_default_ui_area_option_a() -> None:
    resolver = _make_location_resolver()

    jb = resolver.resolve("Harga tomato kat JB")
    assert jb.status == "resolved" and jb.district is not None
    assert jb.district.district == "Johor Bahru"
    assert jb.used_default_area is False

    kl = resolver.resolve("Standard chicken in KL")
    assert kl.status == "resolved" and kl.district is not None
    assert kl.district.state == "W.P. Kuala Lumpur"

    penang = resolver.resolve("Tomatoes in Penang")
    assert penang.status == "resolved" and penang.district is not None
    assert penang.district.state == "Pulau Pinang" and penang.district.is_state_area is True

    # Option A: missing location falls back to explicit UI default area and labels it.
    with_default = resolver.resolve(
        "What is the cheapest price for tomatoes?",
        default_district_id="johor-johor-bahru",
    )
    assert with_default.status == "resolved" and with_default.district is not None
    assert with_default.district.district_id == "johor-johor-bahru"
    assert with_default.used_default_area is True

    # Explicit location in query overrides UI default area.
    override = resolver.resolve(
        "Cheapest tomatoes in Kinta",
        default_district_id="johor-johor-bahru",
    )
    assert override.status == "resolved" and override.district is not None
    assert override.district.district_id == "perak-kinta"
    assert override.used_default_area is False


class _FakeRepo:
    def __init__(self, release_items: list[dict]) -> None:
        self._items = release_items

    def all_items(self, release_id: UUID) -> list[dict]:
        return self._items


class _FakePriceService:
    def __init__(self, *, fresh_prices: list[dict], history_points: list[dict]) -> None:
        self.release_id = UUID("11111111-1111-1111-1111-111111111111")
        self.today = date(2026, 12, 10)
        self._fresh_prices = fresh_prices
        self._history_points = history_points
        translations = load_item_translations(TRANSLATIONS_PATH)
        self.repository = _FakeRepo(
            [
                {
                    "item_code": code,
                    "item": row["item"],
                    "unit": row["unit"],
                    "item_group": "BARANGAN SEGAR",
                    "item_category": "AYAM" if code in {1, 2} else "SAYUR-SAYURAN",
                }
                for code, row in translations.items()
            ]
        )

    def locations(self, *, state=None, release_id=None):
        return {
            "release_id": release_id or self.release_id,
            "as_of": self.today,
            "rules_version": "v1",
            "states": sorted({d["state"] for d in _SAMPLE_DISTRICTS}),
            "districts": _SAMPLE_DISTRICTS,
            "state_areas": state_areas(_SAMPLE_DISTRICTS),
        }

    def prices(self, item_code, district_id, *, as_of=None, release_id=None, limit=5):
        all_rows = self.repository.all_items(self.release_id)
        item_row = next(r for r in all_rows if r["item_code"] == item_code)
        district = next(
            d
            for d in (*_SAMPLE_DISTRICTS, *state_areas(_SAMPLE_DISTRICTS))
            if d["district_id"] == district_id
        )
        return {
            "release_id": release_id or self.release_id,
            "as_of": as_of or self.today,
            "rules_version": "v1",
            "item": {**item_row, "image": None},
            "district": district,
            "status": "available" if self._fresh_prices else "unavailable",
            "reason": None if self._fresh_prices else "no_fresh_observations",
            "max_age_days": 3,
            "total": len(self._fresh_prices),
            "limit": limit,
            "offset": 0,
            "prices": self._fresh_prices[:limit],
        }

    def history(self, item_code, district_id, *, start=None, end=None, release_id=None):
        observed = [p for p in self._history_points if p["median_price"] is not None]
        return {
            "release_id": release_id or self.release_id,
            "as_of": self.today,
            "observed_days": len(observed),
            "missing_days": len(self._history_points) - len(observed),
            "points": self._history_points,
        }


def test_price_lookup_engine_builds_recorded_price_card_and_handles_stale_items() -> None:
    fresh_service = _FakePriceService(
        fresh_prices=[
            {
                "premise_code": 1001,
                "premise": "PASAR RAYA ECO",
                "address": "12 Jalan Skudai",
                "premise_type": "Pasar Raya",
                "price": Decimal("8.90"),
                "observed_on": date(2026, 12, 9),
                "age_days": 1,
                "chain": None,
            },
            {
                "premise_code": 1002,
                "premise": "PASAR MINI SEGAR",
                "address": "45 Jalan Tebrau",
                "premise_type": "Pasar Mini",
                "price": Decimal("9.40"),
                "observed_on": date(2026, 12, 10),
                "age_days": 0,
                "chain": None,
            },
        ],
        history_points=[],
    )
    engine = PriceLookupEngine(fresh_service)  # type: ignore[arg-type]

    outcome = engine.lookup("What is the lowest price for standard chicken in JB?")
    assert outcome.status == "price_result"
    assert outcome.price_card is not None
    card = outcome.price_card
    assert card.status == "available"
    assert card.item.item_code == 1
    assert card.item.item == "AYAM BERSIH - STANDARD"
    assert card.item.en_name == "Standard chicken"
    assert card.item.unit == "1kg"
    assert card.lowest_price == Decimal("8.90")
    assert card.premise == "PASAR RAYA ECO"
    assert card.observed_on == date(2026, 12, 9)
    assert card.age_days == 1
    assert card.fresh_premise_count == 2
    assert len(card.other_lowest_offers) == 1
    assert card.item_url == "/items/1?district=johor-johor-bahru"
    assert card.history_url == "/items/1?district=johor-johor-bahru#price-history"

    # Clarification chip selection bypasses text parsing cleanly.
    selected = engine.lookup(
        "",
        selected_item_code=1,
        selected_district_id="johor-johor-bahru",
    )
    assert selected.status == "price_result" and selected.price_card is not None
    assert selected.price_card.lowest_price == Decimal("8.90")

    # Stale / no fresh observations: never emits RM0, surfaces older history link instead.
    stale_service = _FakePriceService(
        fresh_prices=[],
        history_points=[
            {"date": date(2026, 11, 28), "median_price": Decimal("9.500"), "premise_count": 4},
            {"date": date(2026, 11, 29), "median_price": None, "premise_count": 0},
        ],
    )
    stale_engine = PriceLookupEngine(stale_service)  # type: ignore[arg-type]
    stale_out = stale_engine.lookup("standard chicken in Johor Bahru")
    assert stale_out.status == "price_result" and stale_out.price_card is not None
    assert stale_out.price_card.status == "no_fresh_price"
    assert stale_out.price_card.lowest_price is None
    assert stale_out.price_card.has_older_history is True
    assert stale_out.price_card.latest_history_date == date(2026, 11, 28)
    assert stale_out.price_card.latest_history_median == Decimal("9.500")
    assert stale_out.price_card.history_observed_days == 1


def test_price_lookup_engine_postgres_integration(postgres_engine, release_fixture) -> None:
    """End-to-end DB check verifying release/date coherence, freshness, and stale fallback."""
    settings, bundle = release_fixture
    path = build_release([bundle(revised_price=11)], settings, as_of=date(2026, 11, 12))
    publish_release(postgres_engine, path, settings)

    with postgres_engine.connect().execution_options(
        isolation_level="REPEATABLE READ"
    ) as conn:
        service = PriceService(PriceRepository(conn), settings, today=lambda: date(2026, 10, 12))
        engine = PriceLookupEngine(service)

        # Fresh lookup on 2026-10-02 (revised price = 11.00).
        fresh = engine.lookup(
            "price for item code 1",
            selected_district_id="pilot-district-1",
            as_of=date(2026, 10, 2),
        )
        assert fresh.status == "price_result" and fresh.price_card is not None
        assert str(fresh.release_id) == path.name
        assert fresh.price_card.status == "available"
        assert fresh.price_card.lowest_price == Decimal("11.00")
        assert fresh.price_card.observed_on == date(2026, 10, 2)
        assert fresh.price_card.age_days == 0

        # Stale date 2026-10-12 (last obs 2026-10-08 -> 4 days > 3-day freshness limit).
        stale = engine.lookup(
            "price for item code 1",
            selected_district_id="pilot-district-1",
            as_of=date(2026, 10, 12),
        )
        assert stale.status == "price_result" and stale.price_card is not None
        assert stale.price_card.status == "no_fresh_price"
        assert stale.price_card.lowest_price is None
        assert stale.price_card.has_older_history is True
        assert stale.price_card.latest_history_date == date(2026, 10, 8)
