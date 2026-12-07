from datetime import date
from decimal import Decimal

import pytest

from bakul_bijak.basket import compare, load_quantity_rules, normalize_lines, quantity_rule
from bakul_bijak.price_service import ReadError

ITEMS = {
    1: {"item_code": 1, "item": "Chicken", "unit": "1kg"},
    2: {"item_code": 2, "item": "Eggs", "unit": "30 biji"},
}
RULES = {1: {**ITEMS[1], "step": "0.01"}, 2: {**ITEMS[2], "step": "1"}}


def normalize(lines):
    return normalize_lines(lines, ITEMS.get, RULES, ReadError)


def row(code, store, price, day=8):
    return {
        "item_code": code,
        "premise_code": store,
        "price": Decimal(price),
        "observed_on": date(2026, 10, day),
        "premise": f"Store {store}",
        "address": None,
        "premise_type": None,
    }


def test_merge_exact_codes_round_each_line_before_summing_and_deterministic_ties():
    items = normalize(
        [
            {"item_code": 1, "quantity": "0.01"},
            {"item_code": 1, "quantity": "0.49"},
            {"item_code": 2, "quantity": "1"},
        ]
    )
    assert items[0]["quantity"] == "0.50"
    result = compare(
        items,
        [
            row(1, 3, "1.01"),
            row(2, 3, "2.00"),
            row(1, 1, "1.01"),
            row(2, 1, "2.00"),
            row(1, 4, "0.01"),
            row(2, 5, "1.00"),
        ],
        date(2026, 10, 11),
        6,
        1,
    )
    assert result["complete_count"] == 2
    assert result["complete_stores"][0]["premise_code"] == 1
    assert result["complete_stores"][0]["total"] == Decimal("2.51")
    assert result["complete_stores"][0]["lines"][0]["line_total"] == Decimal("0.51")
    assert result["has_more_complete"] and result["has_more_partial"]
    assert result["partial_stores"][0]["total"] is None
    assert result["partial_stores"][0]["missing_item_codes"] == [2]
    assert result["partial_stores"][0]["lines"][1]["unit_price"] is None
    assert result["unavailable_count"] == 2
    assert result["multi_store"]["total"] == Decimal("1.01")
    assert result["multi_store"]["store_count"] == 2


@pytest.mark.parametrize("quantity", ["0", "-1", "101", "1e1", "NaN", "01", " 1", "1.001", 1, ""])
def test_malformed_or_excessive_quantities_rejected(quantity):
    with pytest.raises(ReadError):
        normalize([{"item_code": 1, "quantity": quantity}])


def test_fractional_pack_identity_drift_and_merged_cap_rejected():
    for lines in [
        [{"item_code": 2, "quantity": "0.5"}],
        [{"item_code": 1, "quantity": "1", "expected_unit": "5kg"}],
        [{"item_code": 1, "quantity": "1", "expected_item": "Other chicken"}],
        [{"item_code": 1, "quantity": "60"}, {"item_code": 1, "quantity": "41"}],
        [],
        [{"item_code": 1, "quantity": "0.01"}] * 201,
    ]:
        with pytest.raises(ReadError):
            normalize(lines)
    with pytest.raises(ReadError) as error:
        normalize([{"item_code": 99, "quantity": "1"}])
    assert error.value.status_code == 404
    assert quantity_rule({**ITEMS[1], "unit": "5kg"}, RULES)["step"] == "1"
    assert quantity_rule({**ITEMS[1], "item": "Changed"}, RULES)["reviewed"] is False


def test_missing_all_is_unknown_partial_cannot_rank_and_multi_can_complete_across_stores():
    items = normalize([{"item_code": 1, "quantity": "1"}, {"item_code": 2, "quantity": "1"}])
    empty = compare(items, [], date(2026, 10, 11), 4, 25)
    assert empty["status"] == "unavailable"
    assert empty["multi_store"]["total"] is None
    assert empty["multi_store"]["subtotal"] is None
    partial = compare(items, [row(1, 1, "10"), row(2, 2, "2")], date(2026, 10, 11), 4, 25)
    assert partial["status"] == "partial"
    assert partial["complete_stores"] == []
    assert all(store["rank"] is None for store in partial["partial_stores"])
    assert partial["multi_store"]["status"] == "complete"
    assert partial["multi_store"]["total"] == Decimal("12.00")


def test_reviewed_pilot_rules_match_exact_identities():
    from pathlib import Path

    from bakul_bijak.config import load_pilot

    rules, version = load_quantity_rules(Path("configs/basket_quantities.json"))
    assert version.startswith("basket-v1-")
    for item in load_pilot(Path("configs/pilot.yaml")).items:
        rule = quantity_rule(item.model_dump(), rules)
        assert rule["reviewed"]
        assert rule["step"] == ("1" if item.item_code == 1110 else "0.01")


def test_distinct_limit_is_after_merging():
    assert len(normalize([{"item_code": 1, "quantity": "0.01"}] * 200)) == 1

    def lookup(code):
        return {"item_code": code, "item": str(code), "unit": "pack"}

    with pytest.raises(ReadError, match="50 distinct"):
        normalize_lines(
            [{"item_code": code, "quantity": "1"} for code in range(1, 52)], lookup, {}, ReadError
        )
