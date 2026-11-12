"""Build an immutable pilot release; publication is a separate PostgreSQL transaction."""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
import logging
import shutil
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

import duckdb

from bakul_core.config import Settings, load_pilot, malaysia_today
from bakul_core.logging_config import configure_logging
from pipelines.audit import prepare, rows
from pipelines.download import digest

RULES_VERSION = "pilot-prices-v1"
LOG = logging.getLogger("bakul.ingest")
EXPECTED_TYPES = {
    "pricecatcher": {
        "date": "DATE",
        "premise_code": "BIGINT",
        "item_code": "BIGINT",
        "price": "DOUBLE",
    },
    "lookup_item": {
        "item_code": "BIGINT",
        "item": "VARCHAR",
        "unit": "VARCHAR",
        "item_group": "VARCHAR",
        "item_category": "VARCHAR",
    },
    "lookup_premise": {
        "premise_code": "BIGINT",
        "premise": "VARCHAR",
        "address": "VARCHAR",
        "premise_type": "VARCHAR",
        "state": "VARCHAR",
        "district": "VARCHAR",
    },
}


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, default=str) + "\n", encoding="utf-8")


def read_reviews(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8", newline="") as stream:
        reviews = list(csv.DictReader(stream))
    keys = set()
    for review in reviews:
        key = (
            review["snapshot_sha256"],
            review["date"],
            int(review["premise_code"]),
            int(review["item_code"]),
            Decimal(review["price"]),
        )
        if key in keys:
            raise ValueError("Duplicate price review key")
        keys.add(key)
        if review["decision"] not in {"accept", "quarantine"}:
            raise ValueError("Review decision must be accept or quarantine")
        if not review.get("reason", "").strip() or not review.get("reviewed_by", "").strip():
            raise ValueError("Every price review needs a reason and reviewer")
        if not review.get("reviewed_on", "").strip():
            raise ValueError("Every price review needs a review date")
        date.fromisoformat(review["reviewed_on"])
    return sorted(reviews, key=lambda r: canonical(r))


def load_sources(connection, manifest_paths: list[Path], as_of: date) -> tuple[list, dict]:
    bundles = [json.loads(p.read_text(encoding="utf-8")) for p in manifest_paths]
    bundles.sort(key=lambda b: b["month"])
    if len({b["month"] for b in bundles}) != len(bundles):
        raise ValueError("Choose exactly one snapshot per observation month")
    sources = []
    for n, bundle in enumerate(bundles):
        year, month = map(int, bundle["month"].split("-"))
        first, last = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
        if first > as_of:
            raise ValueError("Cannot ingest a future observation month")
        if sorted(s["dataset"] for s in bundle["sources"]) != sorted(EXPECTED_TYPES):
            raise ValueError("Each bundle needs exactly one of each official dataset")
        for source in bundle["sources"]:
            path = Path(source["path"])
            if digest(path) != source["sha256"] or path.stat().st_size != source["bytes"]:
                raise ValueError(f"Snapshot integrity check failed: {path}")
            name = source["dataset"]
            table = f"input_{n}_{name}"
            connection.execute(
                f"CREATE TABLE {table} AS SELECT * FROM read_parquet(?)", [str(path)]
            )
            actual = {
                r["column_name"]: r["column_type"] for r in rows(connection, f"DESCRIBE {table}")
            }
            if actual != EXPECTED_TYPES[name]:
                raise ValueError(f"Unknown source schema for {name}: {actual}")
            if name == "pricecatcher":
                outside_month = connection.execute(
                    f"SELECT count(*) FROM {table} WHERE date < ? OR date > ?", [first, last]
                ).fetchone()[0]
                if outside_month:
                    raise ValueError("Observation dates cross their declared source month")
                connection.execute(
                    f"CREATE TABLE source_{n} AS SELECT *, ?::VARCHAR snapshot_sha256 FROM {table}",
                    [source["sha256"]],
                )
                sources.append({**source, "month": bundle["month"]})
        if n == len(bundles) - 1:
            for lookup in ["lookup_item", "lookup_premise"]:
                connection.execute(f"CREATE TABLE {lookup} AS SELECT * FROM input_{n}_{lookup}")
                sources.append(next(s for s in bundle["sources"] if s["dataset"] == lookup))
    union = " UNION ALL ".join(f"SELECT * FROM source_{n}" for n in range(len(bundles)))
    connection.execute(f"CREATE TABLE raw_with_sources AS {union}")
    connection.execute("""
        CREATE TABLE pricecatcher AS SELECT date,premise_code,item_code,price FROM raw_with_sources;
        CREATE TABLE source_months AS
        SELECT DISTINCT date_trunc('month',date)::DATE month_start, snapshot_sha256
        FROM raw_with_sources WHERE date IS NOT NULL;
    """)
    return sources, bundles[0]


def build_release(manifests: list[Path], settings: Settings, *, as_of: date | None = None) -> Path:
    """Deterministic content identity; flagged prices default to explicit quarantine."""
    today = as_of or malaysia_today()
    pilot = load_pilot(settings.pilot_path)
    reviews = read_reviews(settings.review_path)
    connection = duckdb.connect(config={"threads": 1})
    release_area = settings.release_root.resolve()
    staging = release_area / f".building-{uuid4()}"
    staging.mkdir(parents=True, exist_ok=False)
    try:
        sources, first_bundle = load_sources(connection, manifests, today)
        start = date.fromisoformat(first_bundle["month"] + "-01")
        quality = prepare(connection, start, today)
        if not quality["raw_rows"] or not quality["clean_rows"]:
            raise ValueError("Empty or entirely invalid source cannot become a release")
        if quality["rejected_rows"] / quality["raw_rows"] > settings.max_quarantine_fraction:
            raise ValueError("National quarantine fraction exceeds configured publication gate")
        connection.execute("CREATE TABLE allow_items (item_code BIGINT, expected_unit VARCHAR)")
        connection.executemany(
            "INSERT INTO allow_items VALUES (?,?)", [(i.item_code, i.unit) for i in pilot.items]
        )
        connection.execute(
            "CREATE TABLE allow_districts (id VARCHAR,state VARCHAR,district VARCHAR)"
        )
        connection.executemany(
            "INSERT INTO allow_districts VALUES (?,?,?)",
            [(d.id, d.state, d.district) for d in pilot.districts],
        )
        if connection.execute("""
            SELECT count(*) FROM allow_items a LEFT JOIN lookup_item i USING(item_code)
            WHERE i.item_code IS NULL OR a.expected_unit<>i.unit
        """).fetchone()[0]:
            raise ValueError("Pilot code/unit missing or changed in the pinned lookup")
        if connection.execute("""
            SELECT count(*) FROM allow_districts a WHERE NOT EXISTS (
                SELECT 1 FROM lookup_premise p WHERE p.state=a.state AND p.district=a.district)
        """).fetchone()[0]:
            raise ValueError("Pilot district labels missing from the lookup")
        connection.execute("""
            CREATE TABLE candidates AS
            SELECT o.*, a.id district_id, m.snapshot_sha256,
                lag(price) OVER (PARTITION BY premise_code,item_code ORDER BY date) previous_price
            FROM observations o JOIN allow_items USING(item_code)
            JOIN allow_districts a USING(state,district)
            JOIN source_months m ON date_trunc('month',o.date)=m.month_start;
            CREATE TABLE national_reference AS
            SELECT item_code,median(price) national_median FROM clean GROUP BY ALL;
            CREATE TABLE flagged AS
            SELECT c.*, n.national_median,
                price < national_median/5 OR price > national_median*5 AS extreme_vs_item_median,
                coalesce(price>previous_price*2 OR price<previous_price/2,false) AS large_store_jump
            FROM candidates c JOIN national_reference n USING(item_code);
            CREATE TABLE reviews (
                snapshot_sha256 VARCHAR,date DATE,premise_code BIGINT,item_code BIGINT,
                price DECIMAL(18,6),decision VARCHAR,reason VARCHAR,reviewed_by VARCHAR,
                reviewed_on DATE);
        """)
        if reviews:
            connection.executemany(
                "INSERT INTO reviews VALUES (?,?,?,?,?,?,?,?,?)",
                [
                    (
                        r["snapshot_sha256"],
                        r["date"],
                        int(r["premise_code"]),
                        int(r["item_code"]),
                        Decimal(r["price"]),
                        r["decision"],
                        r["reason"],
                        r["reviewed_by"],
                        r["reviewed_on"],
                    )
                    for r in reviews
                ],
            )
        connection.execute("""
            CREATE TABLE pilot_decisions AS
            SELECT f.*, r.decision review_decision, r.reason review_reason,
                CASE WHEN r.decision='quarantine' THEN 'reviewed_quarantine'
                     WHEN (extreme_vs_item_median OR large_store_jump) AND
                         coalesce(r.decision,'')<>'accept' THEN 'positive_price_pending_review'
                     WHEN abs(f.price-round(f.price,2))>0.00000001 THEN 'fractional_sen_price'
                     ELSE NULL END quarantine_reason
            FROM flagged f LEFT JOIN reviews r ON r.snapshot_sha256=f.snapshot_sha256 AND
                r.date=f.date AND r.premise_code=f.premise_code AND r.item_code=f.item_code AND
                r.price=CAST(f.price AS DECIMAL(18,6));
            CREATE TABLE published_observations AS
            SELECT date,premise_code,item_code,CAST(round(price,2) AS DECIMAL(12,2)) price,
                   district_id,snapshot_sha256
            FROM pilot_decisions WHERE quarantine_reason IS NULL;
            CREATE TABLE release_items AS
            SELECT i.* FROM lookup_item i JOIN allow_items USING(item_code);
            CREATE TABLE release_districts AS SELECT * FROM allow_districts;
            CREATE TABLE release_premises AS
            SELECT l.*,a.id district_id FROM lookup_premise l
            JOIN allow_districts a USING(state,district)
            WHERE premise_code IN (SELECT premise_code FROM candidates);
            CREATE TABLE daily_item_district AS
            SELECT district_id,item_code,date,median(price)::DECIMAL(14,3) median_price,
                count(*) premise_count FROM published_observations GROUP BY ALL;
        """)
        missing_inputs = rows(
            connection,
            """
            SELECT d.id district_id,i.item_code FROM allow_districts d CROSS JOIN allow_items i
            WHERE NOT EXISTS (SELECT 1 FROM published_observations p
                WHERE p.district_id=d.id AND p.item_code=i.item_code)
        """,
        )
        if missing_inputs:
            raise ValueError(f"Pilot item/district inputs unaccounted for: {missing_inputs}")
        counts = rows(
            connection,
            """
            SELECT (SELECT count(*) FROM candidates) pilot_candidates,
                (SELECT count(*) FROM published_observations) published_observations,
                (SELECT count(*) FROM pilot_decisions WHERE quarantine_reason IS NOT NULL)
                    pilot_quarantined,
                (SELECT count(*) FROM pilot_decisions
                 WHERE extreme_vs_item_median OR large_store_jump) positive_price_flags,
                (SELECT min(date) FROM published_observations) min_observed_on,
                (SELECT max(date) FROM published_observations) max_observed_on
        """,
        )[0]
        if (
            counts["pilot_quarantined"] / counts["pilot_candidates"]
            > settings.max_quarantine_fraction
        ):
            raise ValueError("Pilot quarantine fraction exceeds configured publication gate")
        identity = {
            "rules_version": RULES_VERSION,
            "transform_sha256": digest(Path(__file__)),
            "validation_sha256": digest(Path(__file__).with_name("audit.py")),
            "dependency_lock_sha256": digest(Path("uv.lock")),
            "duckdb_version": duckdb.__version__,
            "sources": sorted((s["dataset"], s["month"], s["sha256"]) for s in sources),
            "pilot": pilot.model_dump(),
            "reviews": reviews,
            "max_quarantine_fraction": settings.max_quarantine_fraction,
            "minimum_retained_fraction": settings.minimum_retained_fraction,
            "validated_through": min(today, quality["last_date"]),
        }
        release_id = str(uuid5(NAMESPACE_URL, hashlib.sha256(canonical(identity)).hexdigest()))
        destination = release_area / release_id
        if destination.exists():
            verify_release(destination)
            return destination
        for table in [
            "published_observations",
            "release_items",
            "release_districts",
            "release_premises",
            "daily_item_district",
        ]:
            path = (staging / f"{table}.parquet").as_posix()
            connection.execute(
                f"COPY (SELECT * FROM {table} ORDER BY ALL) TO ? (FORMAT PARQUET)", [path]
            )
        for table, query in {
            "quarantine": "SELECT * FROM rejected ORDER BY date,premise_code,item_code,price",
            "pilot_price_review": "SELECT * FROM pilot_decisions WHERE quarantine_reason IS NOT "
            "NULL OR extreme_vs_item_median OR large_store_jump ORDER BY ALL",
        }.items():
            with (staging / f"{table}.csv").open("w", encoding="utf-8", newline="") as stream:
                result = connection.execute(query)
                writer = csv.writer(stream)
                writer.writerow([c[0] for c in result.description])
                writer.writerows(result.fetchall())
        gaps = rows(
            connection,
            """
            SELECT d::DATE date FROM generate_series(?::DATE,?::DATE,INTERVAL 1 DAY) t(d)
            ANTI JOIN (SELECT DISTINCT date FROM published_observations) p ON p.date=d
            ORDER BY d
        """,
            [start, counts["max_observed_on"]],
        )
        metadata = {
            "release_id": release_id,
            "rules_version": RULES_VERSION,
            "created_at_utc": datetime.now(UTC).isoformat(),
            "validated_as_of": today,
            "identity": identity,
            "sources": sources,
            "quality": quality,
            "counts": counts,
            "missing_observation_dates": [g["date"] for g in gaps],
            "review_policy": "Flagged positive prices without an accept decision are quarantined.",
            "artifacts": {p.name: digest(p) for p in sorted(staging.iterdir())},
        }
        write_json(staging / "release.json", metadata)
        if staging.resolve().parent != release_area or destination.resolve().parent != release_area:
            raise ValueError("Release move would escape its configured storage directory")
        try:
            staging.rename(destination)
        except FileExistsError:
            # A concurrent identical build may finish first; preserve that immutable release.
            verify_release(destination)
        return destination
    finally:
        connection.close()
        if staging.exists():
            if staging.resolve().parent != release_area or not staging.name.startswith(
                ".building-"
            ):
                raise ValueError("Staging cleanup would escape its configured storage directory")
            shutil.rmtree(staging)


def verify_release(path: Path) -> dict:
    metadata = json.loads((path / "release.json").read_text(encoding="utf-8"))
    expected_id = str(
        uuid5(NAMESPACE_URL, hashlib.sha256(canonical(metadata["identity"])).hexdigest())
    )
    if metadata["release_id"] != expected_id or path.name != expected_id:
        raise ValueError("Release identity does not match its content manifest")
    for name, expected in metadata["artifacts"].items():
        artifact = path / name
        if artifact.parent != path or digest(artifact) != expected:
            raise ValueError(f"Release artifact integrity check failed: {name}")
    return metadata


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append", required=True)
    args = parser.parse_args()
    settings = Settings()
    jobs = settings.release_root.parent / "jobs"
    jobs.mkdir(parents=True, exist_ok=True)
    job = {
        "job_id": str(uuid4()),
        "started_at_utc": datetime.now(UTC).isoformat(),
        "manifests": [str(p) for p in args.manifest],
    }
    try:
        path = build_release(args.manifest, settings)
        job.update(status="succeeded", release_id=path.name)
        print(path)
    except Exception as error:
        job.update(status="failed", reason=str(error), error_type=type(error).__name__)
        LOG.exception("candidate_build_failed", extra={"job_id": job["job_id"]})
        raise
    finally:
        job["finished_at_utc"] = datetime.now(UTC).isoformat()
        write_json(jobs / f"{job['job_id']}.json", job)


if __name__ == "__main__":
    main()
