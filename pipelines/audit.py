"""Audit a pinned PriceCatcher month with DuckDB; export reproducible evidence."""

from __future__ import annotations

import argparse
import calendar
import csv
import hashlib
import json
import platform
import shutil
from datetime import date
from pathlib import Path

import duckdb
import yaml

from pipelines.download import digest

SCHEMAS = {
    "pricecatcher": {"date", "premise_code", "item_code", "price"},
    "lookup_item": {"item_code", "item", "unit", "item_group", "item_category"},
    "lookup_premise": {"premise_code", "premise", "address", "premise_type", "state", "district"},
}


def rows(connection: duckdb.DuckDBPyConnection, query: str, params=None) -> list[dict]:
    result = connection.execute(query, params or [])
    columns = [column[0] for column in result.description]
    return [dict(zip(columns, row, strict=True)) for row in result.fetchall()]


def export(connection: duckdb.DuckDBPyConnection, query: str, path: Path) -> None:
    result = connection.execute(query)
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow([column[0] for column in result.description])
        writer.writerows(result.fetchall())


def prepare(connection: duckdb.DuckDBPyConnection, start: date, end: date) -> dict:
    """Validate identities/values and quarantine entire conflicting observation keys."""
    for table, key in [("lookup_item", "item_code"), ("lookup_premise", "premise_code")]:
        duplicates = connection.execute(
            f"SELECT count(*) - count(DISTINCT {key}) FROM {table}"
        ).fetchone()[0]
        if duplicates:
            raise ValueError(f"{table}: null or duplicate lookup keys would multiply joins")
    connection.execute(
        "CREATE TABLE bounds AS SELECT ?::DATE start_date, ?::DATE end_date", [start, end]
    )
    connection.execute("""
        CREATE TABLE calendar AS
        SELECT d::DATE date FROM bounds,
        generate_series(start_date, end_date, INTERVAL 1 DAY) t(d);
        CREATE TABLE source_dates AS SELECT DISTINCT date FROM pricecatcher
        WHERE date BETWEEN (SELECT start_date FROM bounds) AND (SELECT end_date FROM bounds);
        CREATE TABLE key_health AS
        SELECT date, premise_code, item_code, count(*) n,
               count(DISTINCT price) + max((price IS NULL)::INT) price_variants
        FROM pricecatcher GROUP BY ALL;
        CREATE TABLE classified AS
        SELECT p.*,
            p.date IS NULL OR p.date NOT BETWEEN b.start_date AND b.end_date AS invalid_date,
            p.item_code IS NULL OR p.premise_code IS NULL OR
                p.item_code <= 0 OR p.premise_code <= 0 AS invalid_key,
            p.price IS NULL OR NOT isfinite(p.price) OR p.price <= 0 AS invalid_price,
            i.item_code IS NULL OR coalesce(trim(i.item), '') = '' OR
                coalesce(trim(i.unit), '') = '' AS unresolved_item,
            l.premise_code IS NULL OR coalesce(trim(l.premise), '') = '' OR
                coalesce(trim(l.state), '') = '' OR coalesce(trim(l.district), '') = ''
                AS unresolved_premise,
            coalesce(k.price_variants > 1, false) AS conflicting_key
        FROM pricecatcher p CROSS JOIN bounds b
        LEFT JOIN lookup_item i USING(item_code)
        LEFT JOIN lookup_premise l USING(premise_code)
        LEFT JOIN key_health k USING(date, premise_code, item_code);
        CREATE TABLE rejected AS SELECT * FROM classified
        WHERE invalid_date OR invalid_key OR invalid_price OR unresolved_item OR
              unresolved_premise OR conflicting_key;
        CREATE TABLE clean AS
        SELECT DISTINCT date, premise_code, item_code, price FROM classified
        WHERE NOT (invalid_date OR invalid_key OR invalid_price OR unresolved_item OR
                   unresolved_premise OR conflicting_key);
        CREATE VIEW observations AS
        SELECT c.*, i.item, i.unit, i.item_group, i.item_category,
               l.premise, l.premise_type, l.state, l.district
        FROM clean c JOIN lookup_item i USING(item_code)
        JOIN lookup_premise l USING(premise_code);
    """)
    return rows(
        connection,
        """
        SELECT count(*) raw_rows, min(date) first_date, max(date) last_date,
               count(DISTINCT date) source_days,
               count(DISTINCT premise_code) raw_premises,
               count(DISTINCT item_code) raw_items,
               count(*) FILTER (WHERE invalid_date) invalid_date_rows,
               count(*) FILTER (WHERE invalid_key) invalid_key_rows,
               count(*) FILTER (WHERE invalid_price) invalid_price_rows,
               count(*) FILTER (WHERE unresolved_item) unresolved_item_rows,
               count(*) FILTER (WHERE unresolved_premise) unresolved_premise_rows,
               count(*) FILTER (WHERE conflicting_key) conflicting_rows,
               (SELECT count(*) FROM key_health WHERE price_variants > 1) conflicting_keys,
               count(*) - (SELECT count(*) FROM (SELECT DISTINCT * FROM pricecatcher))
                   exact_duplicate_excess,
               (SELECT count(*) FROM rejected) rejected_rows,
               (SELECT count(*) FROM clean) clean_rows,
               (SELECT count(DISTINCT item_code) FROM clean) clean_items,
               (SELECT count(DISTINCT premise_code) FROM clean) clean_premises,
               min(price) min_raw_price, max(price) max_raw_price
        FROM classified
    """,
    )[0]


def measure(connection: duckdb.DuckDBPyConnection) -> None:
    connection.execute("""
        CREATE TABLE series AS
        WITH gaps AS (
            SELECT *, date - lag(date) OVER (
                PARTITION BY premise_code, item_code ORDER BY date) - 1 AS internal_gap
            FROM observations
        )
        SELECT state, district, item_code, premise_code, count(*) observed_days,
               min(date) first_date, max(date) last_date,
               count(DISTINCT price) distinct_prices,
               coalesce(max(internal_gap), 0) max_internal_gap_days,
               count(*)::DOUBLE / (SELECT count(*) FROM calendar) calendar_coverage,
               count(*)::DOUBLE / (SELECT count(*) FROM source_dates) source_day_coverage
        FROM gaps GROUP BY ALL;
        CREATE TABLE transitions AS
        SELECT * FROM (
            SELECT *, lag(price) OVER w previous_price, lag(date) OVER w previous_date
            FROM observations
            WINDOW w AS (PARTITION BY premise_code, item_code ORDER BY date)
        ) WHERE previous_price IS NOT NULL;
        CREATE TABLE item_reference AS
        SELECT item_code, median(price) national_median FROM clean GROUP BY ALL;
        CREATE TABLE positive_flags AS
        SELECT o.*, r.national_median,
            o.price < r.national_median / 5 OR o.price > r.national_median * 5
                AS extreme_vs_item_median,
            coalesce(t.price / t.previous_price > 2 OR t.price / t.previous_price < 0.5,
                     false) AS large_store_jump
        FROM observations o JOIN item_reference r USING(item_code)
        LEFT JOIN transitions t USING(date, premise_code, item_code);
        CREATE TABLE daily AS
        SELECT state, district, item_code, date, count(*) stores, median(price) median_price
        FROM observations GROUP BY ALL;
        CREATE TABLE fresh_daily AS
        SELECT state, district, item_code, cal.date, count(DISTINCT premise_code) stores
        FROM observations o JOIN calendar cal ON cal.date BETWEEN o.date AND o.date + 3
        GROUP BY ALL;
        CREATE TABLE item_district AS
        WITH identities AS (
            SELECT DISTINCT state, district, item_code FROM observations
        ), day_metrics AS (
            SELECT i.*, count(*) FILTER (WHERE coalesce(d.stores, 0) >= 3) same_day_3_days,
                min(coalesce(d.stores, 0)) min_same_day_stores,
                median(coalesce(d.stores, 0)) median_same_day_stores,
                count(*) FILTER (WHERE coalesce(f.stores, 0) >= 3) fresh_3_days,
                min(coalesce(f.stores, 0)) min_fresh_stores
            FROM identities i CROSS JOIN source_dates cal
            LEFT JOIN daily d ON d.state=i.state AND d.district=i.district AND
                d.item_code=i.item_code AND d.date=cal.date
            LEFT JOIN fresh_daily f ON f.state=i.state AND f.district=i.district AND
                f.item_code=i.item_code AND f.date=cal.date
            GROUP BY ALL
        ), continuity AS (
            SELECT state, district, item_code, count(*) premises,
                sum(observed_days) observations,
                count(*) FILTER (WHERE source_day_coverage >= 0.8) stable_premises,
                count(*) FILTER (WHERE calendar_coverage >= 0.8) calendar_stable_premises
            FROM series GROUP BY ALL
        )
        SELECT *, stable_premises >= 3 AND same_day_3_days >=
            ceil(0.8 * (SELECT count(*) FROM source_dates)) AS comparison_candidate
        FROM day_metrics JOIN continuity USING(state, district, item_code);
        CREATE TABLE districts AS
        SELECT state, district, sum(observations) observations,
               count(*) exact_items,
               count(*) FILTER (WHERE comparison_candidate) candidate_items,
               sum(stable_premises) stable_store_item_pairs,
               sum(calendar_stable_premises) calendar_stable_store_item_pairs,
               (SELECT count(DISTINCT o.premise_code) FROM observations o
                WHERE o.state=x.state AND o.district=x.district) premises
        FROM item_district x GROUP BY ALL;
        CREATE TABLE overlap AS
        WITH membership AS (
            SELECT o.*, lag(date) OVER w previous_date FROM observations o
            WINDOW w AS (PARTITION BY state, district, item_code, premise_code ORDER BY date)
        )
        SELECT d.*,
            (SELECT count(*) FROM membership m WHERE m.state=d.state AND
             m.district=d.district AND m.item_code=d.item_code AND m.date=d.date AND
             m.previous_date=d.date-1) retained_previous_day_stores
        FROM daily d;
    """)


def evaluate_pilot(connection: duckdb.DuckDBPyConnection, config: dict) -> dict:
    supported_rules = {
        "freshness_max_age_calendar_days_inclusive": 3,
        "minimum_comparable_premises": 3,
        "minimum_source_day_store_coverage": 0.8,
        "minimum_source_days_with_three_same_day_premises": 0.8,
    }
    if any(config["rules"].get(k) != v for k, v in supported_rules.items()):
        raise ValueError("Pilot rules differ from the audit SQL; update methodology together")
    connection.execute("CREATE TABLE pilot_districts (id VARCHAR, state VARCHAR, district VARCHAR)")
    connection.executemany(
        "INSERT INTO pilot_districts VALUES (?, ?, ?)",
        [(d["id"], d["state"], d["district"]) for d in config["districts"]],
    )
    connection.execute("CREATE TABLE pilot_items (item_code BIGINT, expected_unit VARCHAR)")
    connection.executemany(
        "INSERT INTO pilot_items VALUES (?, ?)",
        [(i["item_code"], i["unit"]) for i in config["items"]],
    )
    mismatches = connection.execute("""
        SELECT count(*) FROM pilot_items p LEFT JOIN lookup_item i USING(item_code)
        WHERE i.item_code IS NULL OR p.expected_unit <> i.unit
    """).fetchone()[0]
    if mismatches:
        raise ValueError("Pilot exact item/unit does not match pinned lookup")
    district_mismatches = connection.execute("""
        SELECT count(*) FROM pilot_districts p WHERE NOT EXISTS (
            SELECT 1 FROM districts d WHERE d.state=p.state AND d.district=p.district)
    """).fetchone()[0]
    if district_mismatches:
        raise ValueError("Pilot district labels do not match the audited lookup")
    connection.execute("""
        CREATE VIEW pilot_observations AS
        SELECT o.* FROM observations o JOIN pilot_districts USING(state, district)
        JOIN pilot_items USING(item_code);
        CREATE TABLE pilot_coverage AS
        SELECT id, x.* FROM item_district x JOIN pilot_districts USING(state, district)
        JOIN pilot_items USING(item_code);
        CREATE TABLE basket_coverage AS
        WITH eligible AS (
            SELECT id, cal.date, premise_code, count(DISTINCT item_code) basket_items
            FROM pilot_observations o JOIN pilot_districts USING(state, district)
            JOIN calendar cal ON cal.date BETWEEN o.date AND o.date + 3
            GROUP BY ALL
        )
        SELECT d.id, d.state, d.district, c.date,
            count(*) FILTER (WHERE e.basket_items = (SELECT count(*) FROM pilot_items))
                complete_stores,
            coalesce(max(e.basket_items), 0) best_store_item_count
        FROM pilot_districts d CROSS JOIN calendar c
        LEFT JOIN eligible e ON e.id=d.id AND e.date=c.date GROUP BY ALL;
        CREATE TABLE panel_days AS
        WITH stable AS (
            SELECT s.* FROM series s JOIN pilot_districts USING(state, district)
            JOIN pilot_items USING(item_code) WHERE s.source_day_coverage >= 0.8
        ), sizes AS (
            SELECT state, district, item_code, count(*) members FROM stable GROUP BY ALL
        ), targets AS (
            SELECT o.state, o.district, o.item_code, o.date, count(*) contributors,
                median(o.price) panel_median
            FROM pilot_observations o JOIN stable USING(state,district,item_code,premise_code)
            GROUP BY ALL
        )
        SELECT z.*, c.date, coalesce(t.contributors,0) contributors, t.panel_median,
               coalesce(d.median_price, NULL) observed_median,
               coalesce(t.contributors,0) >= ceil(0.8*z.members) AS supported
        FROM sizes z CROSS JOIN source_dates c
        LEFT JOIN targets t USING(state,district,item_code,date)
        LEFT JOIN daily d USING(state,district,item_code,date);
        CREATE VIEW sensitivity_observations AS
        SELECT o.* FROM pilot_observations o JOIN positive_flags f
            USING(date,premise_code,item_code)
        WHERE NOT (f.extreme_vs_item_median OR f.large_store_jump);
    """)
    return {
        "districts": rows(
            connection,
            """
            SELECT d.id, count(*) observations, count(DISTINCT premise_code) premises,
                count(DISTINCT item_code) items, min(price) min_price, max(price) max_price
            FROM pilot_observations JOIN pilot_districts d USING(state,district) GROUP BY ALL
            ORDER BY d.id
        """,
        ),
        "comparison": rows(
            connection,
            """
            SELECT id, count(*) items, min(stable_premises) min_stable_premises,
                min(same_day_3_days) min_same_day_3_days,
                min(min_same_day_stores) min_same_day_stores,
                min(fresh_3_days) min_fresh_3_days, min(min_fresh_stores) min_fresh_stores
            FROM pilot_coverage GROUP BY ALL ORDER BY id
        """,
        ),
        "baskets": rows(
            connection,
            """
            SELECT id, min(complete_stores) min_complete_stores,
                max(complete_stores) max_complete_stores,
                count(*) FILTER (WHERE complete_stores>=2) days_with_two_complete_stores,
                min(complete_stores) FILTER (WHERE date IN (SELECT date FROM source_dates))
                    min_complete_stores_on_source_days
            FROM basket_coverage GROUP BY ALL ORDER BY id
        """,
        ),
        "panels": rows(
            connection,
            """
            SELECT state,district,count(*) item_days,
                count(*) FILTER (WHERE supported) supported_item_days,
                median(abs(panel_median-observed_median)) median_abs_composition_difference,
                max(abs(panel_median-observed_median)) max_abs_composition_difference
            FROM panel_days GROUP BY ALL ORDER BY state,district
        """,
        ),
        "flags": rows(
            connection,
            """
            SELECT state,district,count(*) FILTER (WHERE extreme_vs_item_median) extreme_rows,
                count(*) FILTER (WHERE large_store_jump) large_jump_rows,
                count(*) FILTER (WHERE extreme_vs_item_median OR large_store_jump) flagged_rows
            FROM positive_flags JOIN pilot_districts USING(state,district)
            JOIN pilot_items USING(item_code) GROUP BY ALL ORDER BY state,district
        """,
        ),
        "transitions": rows(
            connection,
            """
            SELECT state,district,count(*) adjacent_day_pairs,
                count(*) FILTER (WHERE price<>previous_price) changed_pairs,
                count(*) FILTER (WHERE price/previous_price>2 OR price/previous_price<0.5)
                    large_jump_pairs
            FROM transitions JOIN pilot_districts USING(state,district)
            JOIN pilot_items USING(item_code) WHERE date-previous_date=1
            GROUP BY ALL ORDER BY state,district
        """,
        ),
        "store_composition": rows(
            connection,
            """
            SELECT d.state,d.district,count(*) adjacent_item_days,
                avg(d.retained_previous_day_stores::DOUBLE /
                    (d.stores + prev.stores - d.retained_previous_day_stores))
                    mean_adjacent_day_jaccard,
                min(d.retained_previous_day_stores::DOUBLE /
                    (d.stores + prev.stores - d.retained_previous_day_stores))
                    min_adjacent_day_jaccard
            FROM overlap d JOIN pilot_districts USING(state,district)
            JOIN pilot_items USING(item_code)
            JOIN daily prev ON prev.state=d.state AND prev.district=d.district AND
                prev.item_code=d.item_code AND prev.date=d.date-1
            GROUP BY ALL ORDER BY d.state,d.district
        """,
        ),
        "sensitivity_excluding_all_flags": rows(
            connection,
            """
            WITH same_day AS (
                SELECT state,district,item_code,date,count(*) stores
                FROM sensitivity_observations GROUP BY ALL
            ), fresh AS (
                SELECT state,district,item_code,c.date,count(DISTINCT premise_code) stores
                FROM sensitivity_observations o JOIN calendar c
                    ON c.date BETWEEN o.date AND o.date+3 GROUP BY ALL
            )
            SELECT d.id,min(coalesce(s.stores,0)) min_same_day_stores,
                min(coalesce(f.stores,0)) min_fresh_stores
            FROM pilot_districts d CROSS JOIN pilot_items i CROSS JOIN source_dates c
            LEFT JOIN same_day s ON s.state=d.state AND s.district=d.district AND
                s.item_code=i.item_code AND s.date=c.date
            LEFT JOIN fresh f ON f.state=d.state AND f.district=d.district AND
                f.item_code=i.item_code AND f.date=c.date
            GROUP BY ALL ORDER BY d.id
        """,
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=Path("data/raw/2026-10/manifest.json"))
    parser.add_argument("--output", type=Path, default=Path("data/audit/2026-10"))
    parser.add_argument("--pilot", type=Path)
    parser.add_argument(
        "--evidence", type=Path, help="Copy small derived summaries here for version control"
    )
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    year, month = map(int, manifest["month"].split("-"))
    start, end = date(year, month, 1), date(year, month, calendar.monthrange(year, month)[1])
    args.output.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(config={"threads": 1})
    schemas = {}
    if sorted(s["dataset"] for s in manifest["sources"]) != sorted(SCHEMAS):
        raise ValueError("Manifest must contain exactly one of each required dataset")
    for source in manifest["sources"]:
        name = source["dataset"]
        if name not in SCHEMAS:
            raise ValueError(f"Unexpected dataset {name}")
        path = Path(source["path"])
        if digest(path) != source["sha256"]:
            raise ValueError(f"Snapshot hash mismatch: {path}")
        connection.execute(f"CREATE TABLE {name} AS SELECT * FROM read_parquet(?)", [str(path)])
        schema = rows(connection, f"DESCRIBE {name}")
        if not SCHEMAS[name].issubset({r["column_name"] for r in schema}):
            raise ValueError(f"Unexpected schema: {name}")
        schemas[name] = schema
    quality = prepare(connection, start, end)
    if not quality["source_days"] or not quality["clean_rows"]:
        raise ValueError("Empty source or entirely quarantined month; no usable audit release")
    measure(connection)
    outputs = {
        "daily_coverage": """
            SELECT c.date, count(p.date) raw_rows,
                count(DISTINCT p.premise_code) premises, count(DISTINCT p.item_code) items
            FROM calendar c LEFT JOIN pricecatcher p USING(date) GROUP BY ALL ORDER BY c.date
        """,
        "district_coverage": "SELECT * FROM districts ORDER BY candidate_items DESC, "
        "stable_store_item_pairs DESC, state, district",
        "item_district_coverage": "SELECT * FROM item_district ORDER BY state,district,item_code",
        "store_item_continuity": (
            "SELECT * FROM series ORDER BY state,district,item_code,premise_code"
        ),
        "unresolved_items": """
            SELECT item_code,count(*) observations,min(date) first_date,max(date) last_date
            FROM classified WHERE unresolved_item GROUP BY ALL ORDER BY item_code
        """,
        "quarantine": "SELECT * FROM rejected ORDER BY date,premise_code,item_code,price",
        "positive_price_flags": """
            SELECT * FROM positive_flags WHERE extreme_vs_item_median OR large_store_jump
            ORDER BY state,district,item_code,premise_code,date
        """,
        "lookup_item": "SELECT * FROM lookup_item ORDER BY item_code",
    }
    for name, query in outputs.items():
        export(connection, query, args.output / f"{name}.csv")
    summary = {
        "month": manifest["month"],
        "calendar_days": (end - start).days + 1,
        "python_version": platform.python_version(),
        "duckdb_version": duckdb.__version__,
        "script_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "source_manifest": manifest,
        "schemas": schemas,
        "quality": quality,
        "missing_dates": [
            r["date"]
            for r in rows(
                connection,
                "SELECT date FROM calendar ANTI JOIN source_dates USING(date) ORDER BY date",
            )
        ],
        "continuity": rows(
            connection,
            """
            SELECT count(*) store_item_pairs,
                count(*) FILTER (WHERE source_day_coverage>=0.8) stable_source_day_pairs,
                count(*) FILTER (WHERE calendar_coverage>=0.8) stable_calendar_pairs,
                median(observed_days) median_days,
                median(max_internal_gap_days) median_internal_gap,
                count(*) FILTER (WHERE distinct_prices=1) constant_pairs FROM series
        """,
        )[0],
        "national": rows(
            connection,
            """
            SELECT count(*) districts, sum(candidate_items) candidate_item_districts,
                count(*) FILTER (WHERE candidate_items>=25) districts_with_25_candidates
            FROM districts
        """,
        )[0],
        "price_checks": rows(
            connection,
            """
            SELECT count(*) FILTER (WHERE extreme_vs_item_median) extreme_rows,
                count(*) FILTER (WHERE large_store_jump) large_jump_rows,
                count(*) FILTER (WHERE extreme_vs_item_median OR large_store_jump) flagged_rows
            FROM positive_flags
        """,
        )[0],
        "transitions": rows(
            connection,
            """
            SELECT count(*) observed_pairs,
                count(*) FILTER (WHERE price<>previous_price) changed_pairs,
                count(*) FILTER (WHERE date-previous_date=1) adjacent_day_pairs,
                count(*) FILTER (WHERE date-previous_date=1 AND price<>previous_price)
                    changed_adjacent_day_pairs
            FROM transitions
        """,
        )[0],
    }
    if args.pilot:
        config = yaml.safe_load(args.pilot.read_text(encoding="utf-8"))
        if config["sources"] != {s["dataset"]: s["sha256"] for s in manifest["sources"]}:
            raise ValueError("Pilot was selected using different source snapshots")
        summary["pilot_config_sha256"] = digest(args.pilot)
        summary["pilot"] = evaluate_pilot(connection, config)
        for name in ["pilot_coverage", "basket_coverage", "panel_days"]:
            export(connection, f"SELECT * FROM {name} ORDER BY ALL", args.output / f"{name}.csv")
        export(
            connection,
            """
            SELECT f.* FROM positive_flags f JOIN pilot_districts USING(state,district)
            JOIN pilot_items USING(item_code)
            WHERE extreme_vs_item_median OR large_store_jump
            ORDER BY state,district,item_code,premise_code,date
        """,
            args.output / "pilot_price_flags.csv",
        )
    (args.output / "summary.json").write_text(
        json.dumps(summary, indent=2, default=str) + "\n", encoding="utf-8"
    )
    if args.evidence:
        args.evidence.mkdir(parents=True, exist_ok=True)
        names = [
            "summary.json",
            "district_coverage.csv",
            "daily_coverage.csv",
            "unresolved_items.csv",
        ]
        if args.pilot:
            names += ["pilot_coverage.csv", "basket_coverage.csv", "pilot_price_flags.csv"]
        for name in names:
            shutil.copyfile(args.output / name, args.evidence / name)
    print(
        json.dumps(
            {k: v for k, v in summary.items() if k not in {"source_manifest", "schemas"}},
            indent=2,
            default=str,
        )
    )
    print(f"Evidence: {args.output}")


if __name__ == "__main__":
    main()
