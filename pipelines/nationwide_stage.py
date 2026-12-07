"""Build and time a nationwide comparison release in the dedicated staging database."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import NAMESPACE_URL, uuid5

import duckdb
from sqlalchemy import text

from bakul_bijak.config import Settings, load_pilot, malaysia_today
from bakul_bijak.database import make_engine
from bakul_bijak.publication import (
    NATIONWIDE_STAGING_RULE,
    publish_release,
    require_nationwide_staging_database,
)
from pipelines import audit, ingest
from pipelines.download import digest, validate_month

RETAIL_TYPES = (
    "Pasar Mini",
    "Pasar Raya / Supermarket",
    "Kedai Runcit",
    "Pasar Basah",
    "Hypermarket",
)


def select_observations(connection, coverage_month, districts, reviews):
    month = date.fromisoformat(coverage_month + "-01")
    connection.execute(
        """CREATE TABLE coverage AS
        SELECT premise_code,item_code FROM observations
        WHERE date_trunc('month',date)=? AND trim(premise_type) IN (SELECT unnest(?))""",
        [month, list(RETAIL_TYPES)],
    )
    connection.execute("CREATE TABLE known_districts (id VARCHAR,state VARCHAR,district VARCHAR)")
    connection.executemany(
        "INSERT INTO known_districts VALUES (?,?,?)",
        [(d.id, d.state, d.district) for d in districts],
    )
    connection.execute("""
        CREATE TABLE district_keys AS
        SELECT coalesce(k.id,'district-' || substr(sha256(to_json([l.state,l.district])),1,20)) id,
               l.state,l.district
        FROM (SELECT DISTINCT state,district FROM lookup_premise) l
        LEFT JOIN known_districts k USING(state,district);
        CREATE TABLE candidates AS
        SELECT o.date,o.premise_code,o.item_code,o.price,k.id district_id,m.snapshot_sha256,
               lag(price) OVER (PARTITION BY premise_code,item_code ORDER BY date) previous_price
        FROM observations o JOIN district_keys k USING(state,district)
        JOIN source_months m ON date_trunc('month',o.date)=m.month_start
        SEMI JOIN (SELECT DISTINCT premise_code FROM coverage) p USING(premise_code)
        SEMI JOIN (SELECT DISTINCT item_code FROM coverage) i USING(item_code);
        CREATE TABLE national_reference AS
        SELECT item_code,median(price) national_median FROM clean GROUP BY ALL;
        CREATE TABLE reviews (
            snapshot_sha256 VARCHAR,date DATE,premise_code BIGINT,item_code BIGINT,
            price DECIMAL(18,6),decision VARCHAR,reason VARCHAR);
    """)
    if reviews:
        connection.executemany(
            "INSERT INTO reviews VALUES (?,?,?,?,?,?,?)",
            [
                (
                    r["snapshot_sha256"],
                    r["date"],
                    int(r["premise_code"]),
                    int(r["item_code"]),
                    Decimal(r["price"]),
                    r["decision"],
                    r["reason"],
                )
                for r in reviews
            ],
        )
    connection.execute("""
        CREATE TABLE decisions AS
        WITH flagged AS (
            SELECT c.*,n.national_median,
                   price<national_median/5 OR price>national_median*5 AS extreme_vs_item_median,
                   coalesce(price>previous_price*2 OR price<previous_price/2,false)
                       AS large_store_jump
            FROM candidates c JOIN national_reference n USING(item_code)
        )
        SELECT f.*,r.decision review_decision,r.reason review_reason,
               CASE WHEN r.decision='quarantine' THEN 'reviewed_quarantine'
                    WHEN (extreme_vs_item_median OR large_store_jump)
                        AND coalesce(r.decision,'')<>'accept' THEN 'positive_price_pending_review'
                    WHEN abs(f.price-round(f.price,2))>0.00000001 THEN 'fractional_sen_price'
                    WHEN try_cast(round(f.price,2) AS DECIMAL(12,2)) IS NULL
                        OR round(f.price,2)<=0 THEN 'unrepresentable_price'
                    ELSE NULL END quarantine_reason
        FROM flagged f LEFT JOIN reviews r ON r.snapshot_sha256=f.snapshot_sha256 AND
             r.date=f.date AND r.premise_code=f.premise_code AND r.item_code=f.item_code AND
             r.price=try_cast(f.price AS DECIMAL(18,6));
        CREATE TABLE published_observations AS
        SELECT date,premise_code,item_code,round(price,2)::DECIMAL(12,2) price,
               district_id,snapshot_sha256 FROM decisions WHERE quarantine_reason IS NULL;
        CREATE TABLE release_items AS SELECT i.* FROM lookup_item i
        SEMI JOIN published_observations USING(item_code);
        CREATE TABLE release_districts AS SELECT d.* FROM district_keys d
        WHERE id IN (SELECT district_id FROM published_observations);
        CREATE TABLE release_premises AS SELECT l.*,d.id district_id
        FROM lookup_premise l JOIN release_districts d USING(state,district)
        SEMI JOIN published_observations USING(premise_code);
        CREATE TABLE daily_item_district AS
        SELECT district_id,item_code,date,median(price::DECIMAL(14,3))::DECIMAL(14,3) median_price,
               count(*) premise_count FROM published_observations GROUP BY ALL;
    """)


def build_release(manifests, settings, coverage_month, *, as_of=None):
    validate_month(coverage_month)
    if not manifests:
        raise ValueError("Supply at least the coverage month's source bundle")
    today = as_of or malaysia_today()
    districts = load_pilot(settings.pilot_path).districts
    reviews = ingest.read_reviews(settings.review_path)
    area = settings.release_root.resolve()
    area.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(prefix=".building-nationwide-", dir=area) as folder,
        duckdb.connect(config={"threads": 1, "temp_directory": str(Path(folder) / "spill")}) as c,
    ):
        stage = Path(folder)
        sources, first = ingest.load_sources(c, manifests, today)
        if coverage_month not in {s["month"] for s in sources if s["dataset"] == "pricecatcher"}:
            raise ValueError("The coverage month needs its own pinned observation bundle")
        start = date.fromisoformat(first["month"] + "-01")
        quality = audit.prepare(c, start, today)
        if not quality["clean_rows"]:
            raise ValueError("Empty or entirely invalid source cannot become a release")
        if quality["rejected_rows"] / quality["raw_rows"] > settings.max_quarantine_fraction:
            raise ValueError("National quarantine fraction exceeds configured publication gate")
        select_observations(c, coverage_month, districts, reviews)
        counts = audit.rows(
            c,
            """
            SELECT (SELECT count(DISTINCT premise_code) FROM coverage) coverage_premises,
                   (SELECT count(DISTINCT item_code) FROM coverage) coverage_items,
                   (SELECT count(*) FROM candidates) selected_observations,
                   (SELECT count(*) FROM decisions WHERE quarantine_reason IS NOT NULL)
                       pilot_quarantined,
                   count(*) published_observations, count(DISTINCT premise_code) premises,
                   count(DISTINCT item_code) items, count(DISTINCT district_id) districts,
                   min(date) min_observed_on,max(date) max_observed_on
            FROM published_observations
        """,
        )[0]
        if not counts["published_observations"]:
            raise ValueError("No publishable observations in the nationwide scope")
        if counts["pilot_quarantined"] / counts["selected_observations"] > (
            settings.max_quarantine_fraction
        ):
            raise ValueError(
                "Selected price quarantine fraction exceeds configured publication gate"
            )
        identity = {
            "rules_version": NATIONWIDE_STAGING_RULE,
            "sources": sorted((s["dataset"], s["month"], s["sha256"]) for s in sources),
            "coverage_month": coverage_month,
            "retail_types": RETAIL_TYPES,
            "known_districts": [d.model_dump() for d in districts],
            "reviews": reviews,
            "duckdb_version": duckdb.__version__,
            "max_quarantine_fraction": settings.max_quarantine_fraction,
            "minimum_retained_fraction": settings.minimum_retained_fraction,
            "validated_through": min(today, quality["last_date"]),
            "transform_sha256": digest(Path(__file__)),
            "source_loader_sha256": digest(Path(ingest.__file__)),
            "validation_sha256": digest(Path(audit.__file__)),
            "dependency_lock_sha256": digest(Path("uv.lock")),
        }
        release_id = str(
            uuid5(NAMESPACE_URL, hashlib.sha256(ingest.canonical(identity)).hexdigest())
        )
        destination = area / release_id
        if destination.exists():
            ingest.verify_release(destination)
            return destination
        artifacts = {}
        for name in (
            "published_observations",
            "release_items",
            "release_districts",
            "release_premises",
            "daily_item_district",
        ):
            path = stage / f"{name}.parquet"
            c.execute(
                f"COPY (SELECT * FROM {name} ORDER BY ALL) TO ? (FORMAT PARQUET)", [str(path)]
            )
            artifacts[path.name] = digest(path)
        for name, conditions in (
            ("rejected", "TRUE"),
            (
                "decisions",
                "quarantine_reason IS NOT NULL OR extreme_vs_item_median OR large_store_jump",
            ),
        ):
            path = stage / f"{name}.csv"
            c.execute(
                f"COPY (SELECT * FROM {name} WHERE {conditions} ORDER BY ALL) TO ? (HEADER)",
                [str(path)],
            )
            artifacts[path.name] = digest(path)
        gaps = c.execute(
            """
            SELECT date FROM calendar
            ANTI JOIN published_observations USING(date) WHERE date<=? ORDER BY date
        """,
            [counts["max_observed_on"]],
        ).fetchall()
        ingest.write_json(
            stage / "release.json",
            {
                "release_id": release_id,
                "rules_version": NATIONWIDE_STAGING_RULE,
                "created_at_utc": datetime.now(UTC).isoformat(),
                "identity": identity,
                "sources": sources,
                "counts": counts,
                "quality": quality,
                "missing_observation_dates": [row[0] for row in gaps],
                "artifacts": artifacts,
            },
        )
        c.close()  # Release any Windows spill-file handles before the atomic rename.
        if stage.resolve().parent != area or destination.resolve().parent != area:
            raise ValueError("Staging release would escape its configured storage directory")
        try:
            stage.rename(destination)
        except OSError:
            if not destination.is_dir():
                raise
            ingest.verify_release(destination)
        return destination


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, action="append", required=True)
    parser.add_argument("--coverage-month", required=True)
    args = parser.parse_args()
    settings = Settings(release_root=Path("data/nationwide-staging/releases"))
    engine = make_engine(settings.database_url)
    try:
        with engine.connect() as c:
            require_nationwide_staging_database(c)
            size_before = c.scalar(text("SELECT pg_database_size(current_database())"))
        started = perf_counter()
        release = build_release(args.manifest, settings, args.coverage_month)
        built = perf_counter()
        result = publish_release(engine, release, settings)
        finished = perf_counter()
        with engine.connect() as c:
            size_after = c.scalar(text("SELECT pg_database_size(current_database())"))
        print(
            json.dumps(
                {
                    **result,
                    "release_path": str(release),
                    "counts": ingest.verify_release(release)["counts"],
                    "build_seconds": round(built - started, 2),
                    "publish_seconds": round(finished - built, 2),
                    "refresh_seconds": round(finished - started, 2),
                    "database_bytes_before": size_before,
                    "database_bytes_after": size_after,
                },
                indent=2,
            )
        )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
