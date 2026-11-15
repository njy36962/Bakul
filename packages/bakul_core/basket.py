"""Quoted-unit quantities and deterministic recorded-price basket estimates."""

import hashlib
import json
import re
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path

QUANTITY = re.compile(r"^(?:0|[1-9][0-9]{0,2})(?:\.[0-9]{1,2})?$")
WHOLE = {"min": "1", "max": "100", "step": "1", "reviewed": False}


@lru_cache(maxsize=16)
def load_quantity_rules(path: Path):
    data = json.loads(path.read_text(encoding="utf-8"))
    if data["version"] != 1 or not isinstance(data["items"], list):
        raise ValueError("Unsupported basket quantity rules")
    rules = {}
    for entry in data["items"]:
        code = entry["item_code"]
        if type(code) is not int or code <= 0 or code in rules:
            raise ValueError("Invalid or duplicate quantity item code")
        if not entry["item"] or not entry["unit"] or entry["step"] not in ("1", "0.01"):
            raise ValueError("Invalid reviewed quantity rule")
        rules[code] = entry
    digest = hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:16]
    return rules, f"basket-v1-{digest}"


def quantity_rule(item, rules):
    reviewed = rules.get(item["item_code"])
    if reviewed and (reviewed["item"], reviewed["unit"]) == (item["item"], item["unit"]):
        step = reviewed["step"]
        return {"min": step, "max": "100", "step": step, "reviewed": True}
    return dict(WHOLE)


def normalize_lines(raw, item_lookup, rules, error):
    if not 1 <= len(raw) <= 200:
        raise error("invalid_basket", "Use between 1 and 200 basket lines", 422)
    merged = {}
    for line in raw:
        code, value = line["item_code"], line["quantity"]
        item = item_lookup(code)
        if item is None:
            raise error("unknown_item", f"Unknown item {code} in this release", 404)
        for field in ("item", "unit"):
            expected = line.get(f"expected_{field}")
            if expected is not None and expected != item[field]:
                raise error(
                    "saved_item_changed", f"Item {code} changed; remove it and add it again", 422
                )
        if not isinstance(value, str) or not QUANTITY.fullmatch(value):
            raise error("invalid_quantity", f"Use a plain quantity for item {code}", 422)
        quantity = Decimal(value)
        rule = quantity_rule(item, rules)
        if quantity <= 0 or quantity > 100 or quantity % Decimal(rule["step"]):
            raise error(
                "invalid_quantity", f"Item {code} requires {rule['step']} steps, up to 100", 422
            )
        quantity += merged.get(code, {}).get("amount", Decimal(0))
        if quantity > 100:
            raise error("invalid_quantity", f"Merged quantity for item {code} exceeds 100", 422)
        merged[code] = {"item": dict(item), "amount": quantity}
    if len(merged) > 50:
        raise error("invalid_basket", "Use at most 50 distinct items", 422)
    return [
        {"item": merged[code]["item"], "quantity": format(merged[code]["amount"], "f")}
        for code in sorted(merged)
    ]


def compare(items, rows, as_of, premise_count, limit):
    codes = [line["item"]["item_code"] for line in items]
    quantities = {line["item"]["item_code"]: Decimal(line["quantity"]) for line in items}
    by_store, cheapest = {}, {}
    for row in rows:
        code = row["item_code"]
        store = by_store.setdefault(row["premise_code"], {"metadata": row, "prices": {}})
        store["prices"][code] = row
        if code not in cheapest or (row["price"], row["premise_code"]) < (
            cheapest[code]["price"],
            cheapest[code]["premise_code"],
        ):
            cheapest[code] = row

    def price_line(code, row):
        return {
            "item_code": code,
            "unit_price": row["price"] if row else None,
            "line_total": (row["price"] * quantities[code]).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
            if row
            else None,
            "observed_on": row["observed_on"] if row else None,
            "age_days": (as_of - row["observed_on"]).days if row else None,
        }

    def summary(prices):
        lines = [price_line(code, prices.get(code)) for code in codes]
        missing = [line["item_code"] for line in lines if line["unit_price"] is None]
        known = [line["line_total"] for line in lines if line["line_total"] is not None]
        subtotal = sum(known, Decimal("0.00")) if known else None
        return {
            "covered_count": len(known),
            "missing_item_codes": missing,
            "total": subtotal if not missing else None,
            "subtotal": subtotal,
            "lines": lines,
        }

    complete, partial = [], []
    for store in by_store.values():
        row = store["metadata"]
        result = {
            **{key: row[key] for key in ("premise_code", "premise", "address", "premise_type")},
            **summary(store["prices"]),
            "rank": None,
        }
        (complete if not result["missing_item_codes"] else partial).append(result)
    complete.sort(key=lambda row: (row["total"], row["premise_code"]))
    partial.sort(key=lambda row: (-row["covered_count"], row["premise_code"]))
    for rank, row in enumerate(complete, 1):
        row["rank"] = rank
    multi = summary(cheapest)
    multi["status"] = (
        "complete"
        if multi["total"] is not None
        else ("partial" if multi["covered_count"] else "unavailable")
    )
    multi["store_count"] = len({row["premise_code"] for row in cheapest.values()})
    multi["lines"] = [
        {
            **line,
            "premise_code": cheapest[line["item_code"]]["premise_code"]
            if line["item_code"] in cheapest
            else None,
            "premise": cheapest[line["item_code"]]["premise"]
            if line["item_code"] in cheapest
            else None,
        }
        for line in multi["lines"]
    ]
    return {
        "status": "available" if complete else ("partial" if partial else "unavailable"),
        "items": items,
        "complete_stores": complete[:limit],
        "partial_stores": partial[:limit],
        "complete_count": len(complete),
        "partial_count": len(partial),
        "unavailable_count": premise_count - len(by_store),
        "limit": limit,
        "has_more_complete": len(complete) > limit,
        "has_more_partial": len(partial) > limit,
        "multi_store": multi,
    }
