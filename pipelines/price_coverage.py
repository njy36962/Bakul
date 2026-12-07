"""Reconcile a pinned nationwide release with PriceCatcher and PostgreSQL."""

import argparse
import csv
import json
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb
import psycopg
from sqlalchemy.engine import make_url

from bakul_bijak.config import District, Settings
from bakul_bijak.publication import NATIONWIDE_STAGING_RULE
from pipelines import audit, ingest, nationwide_stage
from pipelines.download import digest

KEY = "date, premise_code, item_code"
METRICS = """
    sum(source_rows)::BIGINT source_rows, max(date) FILTER (WHERE source_rows>0) latest_source,
    count(clean_price) clean_keys, max(date) FILTER (WHERE clean_price IS NOT NULL) latest_clean,
    count(served_price) served_keys,
    max(date) FILTER (WHERE served_price IS NOT NULL) latest_served,
    count(*) FILTER (WHERE pinned_prices IS DISTINCT FROM source_prices) source_changed_keys,
    count(*) FILTER (WHERE source_rows>0 AND pinned_prices IS NULL) source_added_keys,
    count(*) FILTER (WHERE source_rows=0 AND pinned_prices IS NOT NULL) source_removed_keys,
    count(*) FILTER (WHERE source_rows>0 AND pinned_prices IS NOT NULL
        AND pinned_prices IS DISTINCT FROM source_prices) source_repriced_keys,
    count(*) FILTER (WHERE artifact_diff) transform_artifact_diff_keys,
    count(*) FILTER (WHERE serving_diff) artifact_serving_diff_keys
"""


def read_serving(settings, release, start, end, path):
    url = make_url(settings.database_url).set(drivername="postgresql")
    with psycopg.connect(url.render_as_string(hide_password=False)) as database:
        database.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        active = database.execute("SELECT release_id FROM active_release").fetchone()[0]
        manifest = database.execute(
            "SELECT manifest FROM data_releases WHERE id=%s", [release["release_id"]]
        ).fetchone()
        if not manifest or manifest[0] != release:
            raise ValueError("PostgreSQL manifest differs from the verified release")
        with (
            database.cursor().copy(
                """COPY (
                    SELECT o.date,o.premise_code,o.item_code,o.price,s.sha256 snapshot_sha256
                    FROM price_observations o JOIN source_snapshots s ON s.id=o.snapshot_id
                    WHERE o.release_id=%s AND o.date BETWEEN %s AND %s
                ) TO STDOUT WITH (FORMAT CSV, HEADER)""",
                [release["release_id"], start, end],
            ) as copy,
            path.open("wb") as stream,
        ):
            for block in copy:
                stream.write(block)
    return str(active)


def replay(c, release, manifests, as_of, directory):
    identity = release["identity"]
    for filename, field in (
        ("nationwide_stage.py", "transform_sha256"),
        ("ingest.py", "source_loader_sha256"),
        ("audit.py", "validation_sha256"),
        ("../uv.lock", "dependency_lock_sha256"),
    ):
        if digest(Path(__file__).parent / filename) != identity[field]:
            raise ValueError(f"Use the release-pinned version of {filename}")
    if duckdb.__version__ != identity["duckdb_version"]:
        raise ValueError("Use the release-pinned DuckDB version")
    bundles = [json.loads(path.read_text(encoding="utf-8")) for path in manifests]
    current = {
        (s["dataset"], s["month"], s["sha256"]): s for bundle in bundles for s in bundle["sources"]
    }
    months = {(as_of - timedelta(days=offset)).strftime("%Y-%m") for offset in range(1, 31)}
    if not months <= {b["month"] for b in bundles}:
        raise ValueError("Supply all official months in the 30-day window")
    archives = {}
    for s in release["sources"]:
        key = (s["dataset"], s["month"], s["sha256"])
        archives.setdefault(s["month"], []).append(current.get(key, s))
    latest_month = max(archives)
    pinned_paths = []
    for month, sources in sorted(archives.items()):
        if month != latest_month:
            sources += [s for s in archives[latest_month] if s["dataset"] != "pricecatcher"]
        path = directory / f"pinned-{month}.json"
        ingest.write_json(path, {"month": month, "sources": sources})
        pinned_paths.append(path)

    validated = date.fromisoformat(identity["validated_through"])
    sources, first = ingest.load_sources(c, pinned_paths, validated)
    if sorted([s["dataset"], s["month"], s["sha256"]] for s in sources) != identity["sources"]:
        raise ValueError("Archived sources differ from the release identity")
    audit.prepare(c, date.fromisoformat(first["month"] + "-01"), validated)
    if list(nationwide_stage.RETAIL_TYPES) != identity["retail_types"]:
        raise ValueError("Retail eligibility differs from the release identity")
    nationwide_stage.select_observations(
        c,
        identity["coverage_month"],
        [District(**d) for d in identity["known_districts"]],
        identity["reviews"],
    )
    with duckdb.connect(config={"threads": 1}) as official:
        official_sources, _ = ingest.load_sources(official, manifests, as_of)
        path = directory / "official.parquet"
        official.execute("COPY pricecatcher TO ? (FORMAT PARQUET)", [str(path)])
    c.execute("CREATE TABLE official AS SELECT * FROM read_parquet(?)", [str(path)])
    return official_sources


def reconcile(c, start, end, release_path, serving_path):
    c.execute("CREATE TABLE audit_dates AS SELECT ?::DATE start_on, ?::DATE end_on", [start, end])
    c.execute(
        "CREATE TABLE artifact AS SELECT * FROM read_parquet(?)",
        [str(release_path / "published_observations.parquet")],
    )
    c.execute(
        """CREATE TABLE serving AS SELECT * FROM read_csv(?, header=true, columns={
            'date':'DATE', 'premise_code':'BIGINT', 'item_code':'BIGINT',
            'price':'DECIMAL(12,2)', 'snapshot_sha256':'VARCHAR'})""",
        [str(serving_path)],
    )
    c.execute(f"""
        CREATE TABLE ledger AS
        WITH raw AS (
            SELECT *, true pinned FROM pricecatcher UNION ALL SELECT *, false pinned FROM official
        ), raw_keys AS (
            SELECT {KEY}, count(*) FILTER (WHERE NOT pinned) source_rows,
                count(*) FILTER (WHERE pinned) pinned_rows,
                list(DISTINCT price ORDER BY price) FILTER (WHERE NOT pinned) source_prices,
                list(DISTINCT price ORDER BY price) FILTER (WHERE pinned) pinned_prices
            FROM raw, audit_dates WHERE date BETWEEN start_on AND end_on GROUP BY ALL
        ), keys AS (
            SELECT {KEY} FROM raw_keys
            UNION SELECT {KEY} FROM serving
            UNION SELECT {KEY} FROM artifact, audit_dates WHERE date BETWEEN start_on AND end_on
        ), rejection AS (
            SELECT {KEY}, concat_ws(',',
                CASE WHEN bool_or(invalid_date) THEN 'invalid_date' END,
                CASE WHEN bool_or(invalid_key) THEN 'invalid_key' END,
                CASE WHEN bool_or(invalid_price) THEN 'invalid_price' END,
                CASE WHEN bool_or(unresolved_item) THEN 'unresolved_item' END,
                CASE WHEN bool_or(unresolved_premise) THEN 'unresolved_premise' END,
                CASE WHEN bool_or(conflicting_key) THEN 'conflicting_key' END) reasons
            FROM rejected GROUP BY {KEY}
        )
        SELECT k.*, p.state,p.district,p.premise,p.premise_type,i.item,i.unit,
            coalesce(r.source_rows,0) source_rows, coalesce(r.pinned_rows,0) pinned_rows,
            r.source_prices,r.pinned_prices,v.price clean_price,x.price expected_price,
            a.price artifact_price,s.price served_price,
            (x.price IS DISTINCT FROM a.price OR
                x.snapshot_sha256 IS DISTINCT FROM a.snapshot_sha256 OR
                x.district_id IS DISTINCT FROM a.district_id) artifact_diff,
            (a.price IS DISTINCT FROM s.price OR
                a.snapshot_sha256 IS DISTINCT FROM s.snapshot_sha256) serving_diff,
            CASE WHEN s.price IS NOT NULL AND a.price IS NOT NULL THEN 'served'
                 WHEN a.price IS NOT NULL OR s.price IS NOT NULL OR x.price IS NOT NULL
                    THEN 'unexplained_publication_difference'
                 WHEN r.pinned_rows=0 THEN 'new_source_key'
                 WHEN q.reasons IS NOT NULL THEN 'source_validation:' || q.reasons
                 WHEN v.price IS NOT NULL AND NOT EXISTS
                      (SELECT 1 FROM coverage WHERE premise_code=k.premise_code)
                    THEN 'out_of_scope_premise'
                 WHEN v.price IS NOT NULL AND NOT EXISTS
                      (SELECT 1 FROM coverage WHERE item_code=k.item_code)
                    THEN 'out_of_scope_item'
                 ELSE coalesce(d.quarantine_reason,'unexplained_missing') END disposition
        FROM keys k
        LEFT JOIN clean v USING ({KEY})
        LEFT JOIN decisions d USING ({KEY})
        LEFT JOIN published_observations x USING ({KEY})
        LEFT JOIN artifact a USING ({KEY})
        LEFT JOIN serving s USING ({KEY})
        LEFT JOIN raw_keys r ON k.date=r.date AND k.premise_code IS NOT DISTINCT FROM r.premise_code
            AND k.item_code IS NOT DISTINCT FROM r.item_code
        LEFT JOIN rejection q ON k.date=q.date
            AND k.premise_code IS NOT DISTINCT FROM q.premise_code
            AND k.item_code IS NOT DISTINCT FROM q.item_code
        LEFT JOIN lookup_item i ON k.item_code=i.item_code
        LEFT JOIN lookup_premise p ON k.premise_code=p.premise_code;
    """)


def write_report(c, output, focus, cutoff, metadata):
    summary = audit.rows(c, f"SELECT {METRICS} FROM ledger")[0]
    summary["dispositions"] = audit.rows(
        c,
        """
        SELECT disposition,count(*) keys,sum(source_rows) source_rows,sum(pinned_rows) pinned_rows
        FROM ledger GROUP BY disposition ORDER BY disposition
    """,
    )
    c.execute(
        f"""
        CREATE TABLE series AS
        SELECT state,district,premise_code,premise,item_code,item,unit,{METRICS},
               count(*) FILTER (WHERE source_rows>0) source_days,
               count(*) FILTER (WHERE source_rows>0 AND date>=?) fresh_source_days
        FROM ledger WHERE item IS NOT NULL AND premise IS NOT NULL GROUP BY ALL
    """,
        [cutoff],
    )
    summary["known_pairs_and_source_gap_days"] = audit.rows(
        c,
        """
        SELECT count(*) known_pairs, sum(30-source_days) missing_source_pair_days,
               count(*) FILTER (WHERE latest_served<?) stale_served_pairs,
               count(*) FILTER (WHERE latest_served<? AND fresh_source_days=0)
                   stale_pairs_without_fresh_source
        FROM series
    """,
        [cutoff, cutoff],
    )[0]
    ingest.write_json(output / "summary.json", {**metadata, **summary})
    for file, groups in {
        "by_state": "state",
        "by_item": "item_code,item,unit",
        "by_state_item": "state,item_code,item,unit",
    }.items():
        audit.export(
            c,
            f"SELECT {groups},{METRICS} FROM ledger GROUP BY ALL ORDER BY {groups}",
            output / (file + ".csv"),
        )
    audit.export(
        c,
        f"""
        WITH daily AS (SELECT date, {METRICS} FROM ledger GROUP BY date)
        SELECT d::DATE date, coalesce(source_rows,0) source_rows,
               coalesce(clean_keys,0) clean_keys, coalesce(served_keys,0) served_keys,
               coalesce(source_changed_keys,0) source_changed_keys
        FROM audit_dates, generate_series(start_on,end_on,INTERVAL 1 DAY) t(d)
        LEFT JOIN daily ON daily.date=d::DATE ORDER BY date
        """,
        output / "by_date.csv",
    )
    audit.export(
        c,
        """
        SELECT state,item_code,disposition,count(*) keys,sum(source_rows) source_rows,
               max(date) latest_key
        FROM ledger WHERE disposition<>'served'
        GROUP BY ALL ORDER BY state,item_code,disposition
        """,
        output / "excluded_by_state_item.csv",
    )
    audit.export(
        c,
        """
        SELECT state,item_code,count(*) known_pairs,
               sum(30-source_days) missing_source_pair_days
        FROM series GROUP BY ALL ORDER BY state,item_code
        """,
        output / "source_gaps_by_state_item.csv",
    )
    audit.export(
        c,
        """
        SELECT * FROM ledger WHERE disposition<>'served' OR artifact_diff OR serving_diff
            OR pinned_prices IS DISTINCT FROM source_prices
        QUALIFY row_number() OVER (PARTITION BY disposition,artifact_diff,serving_diff
            ORDER BY date DESC,premise_code,item_code)<=5
        ORDER BY disposition,date DESC,premise_code,item_code
    """,
        output / "gap_samples.csv",
    )
    samples = audit.rows(
        c,
        """
        SELECT * FROM series WHERE latest_served<?
        QUALIFY row_number() OVER (
            PARTITION BY state ORDER BY latest_served,premise_code,item_code)<=2
        ORDER BY state,latest_served,premise_code,item_code
    """,
        [cutoff],
    )
    if focus:
        samples.extend(
            audit.rows(
                c,
                """
            SELECT * FROM series WHERE item_code IN (SELECT unnest(?))
            ORDER BY state,district,premise_code,item_code
        """,
                [focus],
            )
        )
    with (output / "series_samples.csv").open("w", encoding="utf-8", newline="") as stream:
        fields = [column[0] for column in c.execute("DESCRIBE series").fetchall()]
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        writer.writerows(samples)
    if summary["transform_artifact_diff_keys"] or summary["artifact_serving_diff_keys"]:
        raise ValueError("Publication differences found. Inspect the exported evidence.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", required=True, type=date.fromisoformat)
    parser.add_argument("--release", required=True, type=Path)
    parser.add_argument("--manifest", required=True, type=Path, action="append")
    parser.add_argument("--focus-item", type=int, action="append")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    settings = Settings()
    release = ingest.verify_release(args.release)
    if release["rules_version"] != NATIONWIDE_STAGING_RULE:
        raise ValueError("Supply a nationwide staging release")
    start, end = args.as_of - timedelta(days=30), args.as_of - timedelta(days=1)
    cutoff = args.as_of - timedelta(days=settings.freshness_days)
    args.output.mkdir(parents=True, exist_ok=True)
    with (
        TemporaryDirectory(prefix=".audit-", dir=args.output) as folder,
        duckdb.connect(config={"threads": 1}) as c,
    ):
        folder = Path(folder)
        serving_path = folder / "serving.csv"
        active_id = read_serving(settings, release, start, end, serving_path)
        official = replay(c, release, args.manifest, args.as_of, folder)
        reconcile(c, start, end, args.release, serving_path)
        write_report(
            c,
            args.output,
            args.focus_item,
            cutoff,
            {
                "release_id": release["release_id"],
                "active_release_id_at_query": active_id,
                "as_of": args.as_of,
                "start": start,
                "end": end,
                "fresh_since": cutoff,
                "release_sources": release["sources"],
                "official_sources": official,
            },
        )


if __name__ == "__main__":
    main()
