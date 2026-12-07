"""Verify and time shopping endpoints against a running nationwide staging API."""

import argparse
import json
from datetime import date
from decimal import Decimal
from math import ceil
from statistics import median
from time import perf_counter

import httpx

from bakul_bijak.publication import NATIONWIDE_STAGING_RULE


def benchmark(client, district, as_of, samples):
    filters = {"district": district}
    if as_of:
        filters["as_of"] = as_of

    def fetch(path, **options):
        response = client.request("POST" if "json" in options else "GET", path, **options)
        response.raise_for_status()
        body = response.json()
        if body["rules_version"] != NATIONWIDE_STAGING_RULE:
            raise RuntimeError("The API must be connected to the nationwide staging release")
        return body

    catalogue = fetch("items", params=filters)
    assert catalogue["next_cursor"]
    available = [row for row in catalogue["items"] if row["status"] == "available"]
    seen = {row["item_code"] for row in catalogue["items"]}
    cursor = catalogue["next_cursor"]
    while cursor:
        page = fetch("items", params={**filters, "cursor": cursor})
        assert page["release_id"] == catalogue["release_id"]
        codes = {row["item_code"] for row in page["items"]}
        assert codes and seen.isdisjoint(codes)
        seen.update(codes)
        available.extend(row for row in page["items"] if row["status"] == "available")
        if len(available) >= 3:
            break
        cursor = page["next_cursor"]
    if len(available) < 3:
        raise ValueError(f"{district} has fewer than three fresh items on this date")
    item = available[0]
    code = item["item_code"]
    query = item["item"][:100]
    cases = {
        "browse": ("items", {"params": filters}),
        "search": ("items", {"params": {**filters, "q": query}}),
        "store_prices": (f"items/{code}/prices", {"params": filters}),
        "basket": (
            "basket/compare",
            {
                "json": {
                    **filters,
                    "items": [
                        {"item_code": row["item_code"], "quantity": "1"} for row in available[:3]
                    ],
                },
            },
        ),
    }
    results = {}
    for name, (path, options) in cases.items():
        checked = fetch(path, **options)
        assert checked["release_id"] == catalogue["release_id"]
        if name == "search":
            assert code in {row["item_code"] for row in checked["items"]}
        elif name == "store_prices":
            assert checked["total"] == item["fresh_premise_count"]
            assert Decimal(checked["prices"][0]["price"]) == Decimal(item["lowest_price"])
            for price in checked["prices"]:
                age = date.fromisoformat(checked["as_of"]) - date.fromisoformat(
                    price["observed_on"]
                )
                assert 0 <= age.days == price["age_days"] <= checked["max_age_days"]
        elif name == "basket":
            assert checked["complete_count"] + checked["partial_count"] > 0
            for store in checked["complete_stores"]:
                assert not store["missing_item_codes"]
                assert Decimal(store["total"]) == sum(
                    Decimal(line["line_total"]) for line in store["lines"]
                )
            for store in checked["partial_stores"]:
                assert store["total"] is None and store["missing_item_codes"]
                assert all(
                    line["unit_price"] is None
                    for line in store["lines"]
                    if line["item_code"] in store["missing_item_codes"]
                )
        durations = []
        for _ in range(samples):
            start = perf_counter()
            fetch(path, **options)
            durations.append((perf_counter() - start) * 1000)
        results[name] = {
            "median_ms": round(median(durations), 2),
            "p95_ms": round(sorted(durations)[ceil(samples * 0.95) - 1], 2),
        }
    history = fetch(f"items/{code}/history", params={"district": district})
    assert history["observed_days"] > 0
    assert any(point["premise_count"] > 0 for point in history["points"])
    return {
        "district": catalogue["district"],
        "as_of": catalogue["as_of"],
        "release_id": catalogue["release_id"],
        "catalogue_items": catalogue["total"],
        "basket_items": [row["item_code"] for row in available[:3]],
        "timings": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8001/api/v1/")
    parser.add_argument("--district", action="append", required=True)
    parser.add_argument("--as-of", type=lambda value: date.fromisoformat(value).isoformat())
    parser.add_argument("--samples", type=int, default=20)
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    with httpx.Client(base_url=args.base_url, timeout=45) as client:
        cases = [benchmark(client, d, args.as_of, args.samples) for d in args.district]
    print(
        json.dumps(
            {"samples_per_query_per_district": args.samples, "concurrency": 1, "districts": cases},
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
