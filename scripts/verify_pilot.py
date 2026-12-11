"""Check the running API against pinned source files and save reviewable evidence."""

import argparse
import json
import statistics
import time
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import duckdb
import httpx

from bakul_bijak.config import Settings, malaysia_today
from bakul_bijak.database import make_engine
from bakul_bijak.publication import rollback_release


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--output", type=Path, default=Path("data/verification") / str(malaysia_today())
    )
    parser.add_argument("--start", type=date.fromisoformat, default=malaysia_today().replace(day=1))
    parser.add_argument("--end", type=date.fromisoformat, default=malaysia_today())
    parser.add_argument("--exercise-rollback", action="store_true")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    settings = Settings()
    with httpx.Client(base_url=args.base_url, timeout=10) as client, duckdb.connect() as sql:

        def get(path, params=None):
            response = client.get(path, params=params)
            response.raise_for_status()
            return response.json()

        status = get("/api/v1/data-status")
        release_id = status["release_id"]
        manifest = json.loads((settings.release_root / release_id / "release.json").read_text())
        lookup = next(s for s in manifest["sources"] if s["dataset"] == "lookup_premise")
        checks = []
        for district in ["pilot-district-1", "pilot-district-2"]:
            prices = get("/api/v1/items/1/prices", {"district": district, "limit": 100})
            history = get(
                "/api/v1/items/1/history",
                {
                    "district": district,
                    "start": args.start.isoformat(),
                    "end": args.end.isoformat(),
                },
            )
            assert prices["release_id"] == history["release_id"] == release_id
            assert prices["item"]["item_code"] == 1 and prices["item"]["unit"] == "1kg"
            assert prices["status"] == "available" and len(prices["prices"]) >= 3
            ranked = [(Decimal(row["price"]), row["premise_code"]) for row in prices["prices"]]
            assert ranked == sorted(ranked)
            for row in prices["prices"]:
                observed = date.fromisoformat(row["observed_on"])
                age = (date.fromisoformat(prices["as_of"]) - observed).days
                assert 0 <= age <= 7 and age == row["age_days"]
                source = next(
                    s
                    for s in manifest["sources"]
                    if s["dataset"] == "pricecatcher" and s["month"] == observed.strftime("%Y-%m")
                )
                matches = sql.execute(
                    """
                    SELECT count(*) FROM read_parquet(?) WHERE date=? AND premise_code=?
                    AND item_code=1 AND CAST(price AS DECIMAL(12,2))=?
                """,
                    [source["path"], observed, row["premise_code"], Decimal(row["price"])],
                ).fetchone()[0]
                assert matches == 1
                location = sql.execute(
                    "SELECT state,district FROM read_parquet(?) WHERE premise_code=?",
                    [lookup["path"], row["premise_code"]],
                ).fetchone()
                assert location == (prices["district"]["state"], prices["district"]["district"])
            missing = [p["date"] for p in history["points"] if p["median_price"] is None]
            assert all(
                p["premise_count"] == 0 for p in history["points"] if p["median_price"] is None
            )
            expected_rows = sql.execute(
                """
                SELECT date,median_price,premise_count FROM read_parquet(?)
                WHERE district_id=? AND item_code=1 AND date BETWEEN ? AND ?
            """,
                [
                    str(settings.release_root / release_id / "daily_item_district.parquet"),
                    district,
                    args.start,
                    args.end,
                ],
            ).fetchall()
            expected = {str(day): (median, count) for day, median, count in expected_rows}
            for point in history["points"]:
                if point["date"] in expected:
                    median, count = expected[point["date"]]
                    assert (
                        Decimal(point["median_price"]) == median and point["premise_count"] == count
                    )
                else:
                    assert point["median_price"] is None and point["premise_count"] == 0
            for name, value in [("prices", prices), ("history", history)]:
                (args.output / f"chicken_{district}_{name}.json").write_text(
                    json.dumps(value, indent=2) + "\n", encoding="utf-8"
                )
            checks.append(
                {
                    "district_id": district,
                    "current_comparable_stores": prices["total"],
                    "prices_traced_to_raw_source": len(prices["prices"]),
                    "history_missing_dates": missing,
                }
            )
        rollback = None
        if args.exercise_rollback:
            engine = make_engine(settings.database_url)
            from sqlalchemy import select

            from bakul_bijak.database import data_releases

            try:
                with engine.connect() as connection:
                    record = connection.execute(
                        select(data_releases.c.change_summary).where(
                            data_releases.c.id == release_id
                        )
                    ).scalar_one()
                    prior = record["previous_release_id"]
                assert prior is not None
                try:
                    rollback_release(engine, prior)
                    assert get("/api/v1/data-status")["release_id"] == prior
                    rollback = {
                        "restored_release_id": prior,
                        "reactivated_release_id": release_id,
                        "verified": True,
                    }
                finally:
                    rollback_release(engine, release_id)
                assert get("/api/v1/data-status")["release_id"] == release_id
            finally:
                engine.dispose()
        latency = []
        for _ in range(20):
            started = time.perf_counter()
            response = get("/api/v1/items/1/prices", {"district": "pilot-district-1", "limit": 100})
            assert response["release_id"] == release_id
            latency.append((time.perf_counter() - started) * 1000)
        evidence = {
            "verified_at_utc": datetime.now(UTC).isoformat(),
            "release_id": release_id,
            "source_observed_through": status["max_observed_on"],
            "row_count": status["row_count"],
            "pilot_quarantined": status["pilot_quarantined"],
            "unresolved_item_rows": status["unresolved_item_rows"],
            "checks": checks,
            "rollback_exercise": rollback,
            "latency": {
                "scope": "20 sequential warm localhost requests, concurrency 1; not a load test",
                "median_ms": round(statistics.median(latency), 2),
                "p95_ms": round(sorted(latency)[18], 2),
            },
        }
        (args.output / "data-status.json").write_text(
            json.dumps(status, indent=2) + "\n", encoding="utf-8"
        )
        (args.output / "verification.json").write_text(
            json.dumps(evidence, indent=2) + "\n", encoding="utf-8"
        )
        print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
