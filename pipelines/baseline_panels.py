"""Frozen-origin panels and price screening for offline baseline experiments."""

from __future__ import annotations

import calendar
import hashlib
from datetime import date, timedelta
from decimal import Decimal

import duckdb

from pipelines.audit import prepare, rows
from pipelines.forecast_readiness import inspect_lookups, load_lookup, verify_source
from pipelines.ingest import canonical


def load_history(connection, inputs, reference, pilot, reviews, directory, cutoff):
    current = {s["dataset"]: s for s in inputs["sources"] if s["dataset"] != "pricecatcher"}
    quality, changes, identities = inspect_lookups(connection, current, reference, pilot)
    if not all(i["matches"] for i in identities):
        raise ValueError("Pilot item description/unit does not match the pinned lookup")
    blocked = [
        c["code"]
        for c in changes
        if c["dataset"] == "lookup_premise" and c["change_kind"] == "changed"
    ]
    connection.execute("CREATE TABLE allowed(item_code BIGINT,item VARCHAR,unit VARCHAR)")
    connection.executemany(
        "INSERT INTO allowed VALUES (?,?,?)", [(i.item_code, i.item, i.unit) for i in pilot.items]
    )
    connection.execute("CREATE TABLE districts(district_id VARCHAR,state VARCHAR,district VARCHAR)")
    connection.executemany(
        "INSERT INTO districts VALUES (?,?,?)",
        [(d.id, d.state, d.district) for d in pilot.districts],
    )
    connection.execute("CREATE TABLE pairs AS SELECT * FROM districts CROSS JOIN allowed")
    connection.execute("CREATE TABLE blocked(premise_code BIGINT)")
    if blocked:
        connection.executemany("INSERT INTO blocked VALUES (?)", [(x,) for x in blocked])
    paths, monthly = [], []
    for source in sorted(inputs["sources"], key=lambda s: s["month"]):
        if source["dataset"] != "pricecatcher":
            continue
        year, month = map(int, source["month"].split("-"))
        start = date(year, month, 1)
        end = min(date(year, month, calendar.monthrange(year, month)[1]), cutoff)
        path = directory / f"{source['month']}.parquet"
        with duckdb.connect(config={"threads": 2, "memory_limit": "1GB"}) as part:
            for name, lookup in current.items():
                load_lookup(part, lookup, name)
            verify_source(part, source, "pricecatcher")
            result = prepare(part, start, end)
            monthly.append({"month": source["month"], **result})
            part.execute(
                """
                CREATE TABLE selected AS SELECT *,?::VARCHAR snapshot_sha256 FROM clean
                WHERE item_code IN (SELECT unnest(?::BIGINT[]))
            """,
                [source["sha256"], [i.item_code for i in pilot.items]],
            )
            part.execute("COPY selected TO ? (FORMAT PARQUET)", [str(path)])
        paths.append(str(path))
        print(f"Validated baseline input {source['month']}", flush=True)
    connection.execute("CREATE TABLE history AS SELECT * FROM read_parquet(?)", [paths])
    connection.execute("""
        CREATE TABLE national_history AS SELECT h.* FROM history h
        JOIN lookup_item i USING(item_code) JOIN allowed a USING(item_code)
        ANTI JOIN blocked USING(premise_code) WHERE i.item=a.item AND i.unit=a.unit;
        CREATE TABLE pilot_history AS SELECT h.*,d.district_id FROM national_history h
        JOIN lookup_premise p USING(premise_code) JOIN districts d USING(state,district);
    """)
    index_history(connection, reviews)
    return {
        "monthly_quality": monthly,
        "lookup_quality": quality,
        "lookup_changes": changes,
        "item_identities": identities,
    }


def index_history(connection, reviews):
    # Weighted daily counts preserve the exact national median without repeatedly sorting raw rows.
    connection.execute("""
        CREATE TABLE national_counts AS
        SELECT date,item_code,price,count(*) n FROM national_history GROUP BY ALL;
        CREATE TABLE pilot_candidates AS SELECT *,lag(price) OVER(
            PARTITION BY premise_code,item_code ORDER BY date) previous_price FROM pilot_history;
        CREATE TABLE reviews(snapshot_sha256 VARCHAR,date DATE,premise_code BIGINT,
            item_code BIGINT,price DECIMAL(18,6),decision VARCHAR,reviewed_on DATE);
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
                    r["reviewed_on"],
                )
                for r in reviews
            ],
        )


def build_origin(connection, origin, pilot):
    """Use future observations only as labels; every predictor and member is past-only."""
    days = int(pilot.rules["forecast_panel_history_days"])
    coverage = float(pilot.rules["calendar_coverage_required_for_forecast_panel"])
    minimum = int(pilot.rules["minimum_comparable_premises"])
    recent = origin - timedelta(days=days - 1)
    connection.execute(
        """
        CREATE OR REPLACE TABLE origin_bounds AS SELECT ?::DATE origin,?::DATE recent,
            ?::INT AS history_days,?::DOUBLE coverage,?::INT minimum_members;
    """,
        [origin, recent, days, coverage, minimum],
    )
    connection.execute("""
        CREATE OR REPLACE TABLE reference AS
        WITH counts AS (
            SELECT item_code,price,sum(n) n FROM national_counts
            WHERE date<=(SELECT origin FROM origin_bounds) GROUP BY item_code,price
        ), ranked AS (
            SELECT *,sum(n) OVER(PARTITION BY item_code ORDER BY price) cumulative,
                sum(n) OVER(PARTITION BY item_code) total FROM counts
        ) SELECT item_code,
            (min(price) FILTER(WHERE cumulative>=ceil(total/2.0))+
             min(price) FILTER(WHERE cumulative>=floor(total/2.0)+1))/2 national_median
        FROM ranked GROUP BY item_code;
        CREATE OR REPLACE TABLE screened AS
        SELECT c.*,CASE
            WHEN r.decision='quarantine' THEN 'reviewed_quarantine'
            WHEN (c.price<n.national_median/5 OR c.price>n.national_median*5 OR
                coalesce(c.price>c.previous_price*2 OR c.price<c.previous_price/2,false))
                AND coalesce(r.decision,'')<>'accept' THEN 'positive_price_pending_review'
            WHEN abs(c.price-round(c.price,2))>0.00000001 OR
                try_cast(round(c.price,2) AS DECIMAL(12,2)) IS NULL
                THEN 'unsupported_money_precision'
            ELSE NULL END quarantine_reason
        FROM pilot_candidates c JOIN reference n USING(item_code) CROSS JOIN origin_bounds b
        LEFT JOIN reviews r ON r.snapshot_sha256=c.snapshot_sha256 AND r.date=c.date AND
            r.premise_code=c.premise_code AND r.item_code=c.item_code AND
            r.price=try_cast(c.price AS DECIMAL(18,6)) AND r.reviewed_on<=b.origin
        WHERE c.date BETWEEN b.recent AND b.origin+7;
        CREATE OR REPLACE TABLE accepted AS
        SELECT * EXCLUDE(price),price::DECIMAL(12,2) price FROM screened
        WHERE quarantine_reason IS NULL;
        CREATE OR REPLACE TABLE members AS
        SELECT district_id,item_code,premise_code,count(*) recent_days
        FROM accepted CROSS JOIN origin_bounds b WHERE date BETWEEN b.recent AND b.origin
        GROUP BY district_id,item_code,premise_code,b.coverage,b.history_days
        HAVING count(*)>=ceil(b.coverage*b.history_days);
        CREATE OR REPLACE TABLE panels AS
        SELECT p.*,count(m.premise_code) member_count,
            list(m.premise_code ORDER BY m.premise_code)
                FILTER(WHERE m.premise_code IS NOT NULL) member_codes
        FROM pairs p LEFT JOIN members m USING(district_id,item_code) GROUP BY ALL;
        CREATE OR REPLACE TABLE daily AS
        SELECT district_id,item_code,date,count(*) contributors,
            median(price::DECIMAL(14,3)) panel_median
        FROM accepted JOIN members USING(district_id,item_code,premise_code) GROUP BY ALL;
        CREATE OR REPLACE TABLE targets AS
        SELECT p.district_id,p.item_code,d::DATE date,coalesce(a.contributors,0) contributors,
            CASE WHEN p.member_count>=b.minimum_members AND
                      coalesce(a.contributors,0)>=ceil(b.coverage*p.member_count)
                 THEN a.panel_median ELSE NULL END panel_median
        FROM panels p CROSS JOIN origin_bounds b
        CROSS JOIN generate_series(b.recent,b.origin+7,INTERVAL 1 DAY) t(d)
        LEFT JOIN daily a ON a.district_id=p.district_id AND a.item_code=p.item_code AND a.date=d;
        CREATE OR REPLACE TABLE features AS
        SELECT district_id,item_code,
            arg_max(panel_median,date) FILTER(WHERE date<=b.origin) last_value,
            max(date) FILTER(WHERE date<=b.origin AND panel_median IS NOT NULL) last_date
        FROM targets CROSS JOIN origin_bounds b GROUP BY district_id,item_code;
        CREATE OR REPLACE TABLE scales AS
        SELECT a.district_id,a.item_code,avg(abs(a.panel_median-z.panel_median)) denominator,
            count(*) scale_pairs FROM targets a JOIN targets z ON a.district_id=z.district_id
            AND a.item_code=z.item_code AND a.date=z.date+7 CROSS JOIN origin_bounds b
        WHERE a.date<=b.origin AND a.panel_median IS NOT NULL AND z.panel_median IS NOT NULL
        GROUP BY a.district_id,a.item_code;
    """)
    points = rows(
        connection,
        """
        SELECT p.*,b.origin,b.origin+1 issued_on,b.origin+h::INT target_date,h::INT horizon,
            f.last_value,f.last_date,b.origin+1-f.last_date training_target_age_days,
            a.contributors target_contributors,a.panel_median actual,
            z.panel_median seasonal_value,b.origin+h::INT-7 seasonal_date,
            s.denominator,coalesce(s.scale_pairs,0) scale_pairs
        FROM panels p JOIN features f USING(district_id,item_code) CROSS JOIN origin_bounds b
        CROSS JOIN generate_series(1,7) g(h)
        LEFT JOIN targets a ON a.district_id=p.district_id AND a.item_code=p.item_code
            AND a.date=b.origin+h::INT
        LEFT JOIN targets z ON z.district_id=p.district_id AND z.item_code=p.item_code
            AND z.date=b.origin+h::INT-7
        LEFT JOIN scales s ON s.district_id=p.district_id AND s.item_code=p.item_code
        ORDER BY p.district_id,p.item_code,h
    """,
    )
    member_rows = rows(
        connection, "SELECT * FROM members ORDER BY district_id,item_code,premise_code"
    )
    screening = rows(
        connection,
        """
        SELECT CASE WHEN date<=b.origin THEN 'training' ELSE 'evaluation_label' END segment,
            coalesce(quarantine_reason,'accepted') status,count(*) observations
        FROM screened CROSS JOIN origin_bounds b GROUP BY ALL ORDER BY segment,status
    """,
    )
    return points, member_rows, screening


def predictions(points, pilot, phase):
    minimum = int(pilot.rules["minimum_comparable_premises"])
    freshness = int(pilot.rules["freshness_max_age_calendar_days_inclusive"])
    results = []
    for point in points:
        codes = point["member_codes"] or []
        panel_id = hashlib.sha256(
            canonical(
                {
                    "origin": point["origin"],
                    "district_id": point["district_id"],
                    "item_code": point["item_code"],
                    "members": codes,
                    "rules": pilot.rules,
                }
            )
        ).hexdigest()[:24]
        reason = None
        if point["member_count"] < minimum:
            reason = "insufficient_consistent_stores"
        elif point["last_date"] is None:
            reason = "missing_training_target"
        elif point["training_target_age_days"] > freshness:
            reason = "stale_training_target"
        common = (
            reason is None and point["seasonal_value"] is not None and point["actual"] is not None
        )
        for method in ("persistence", "seasonal_naive_7"):
            value = point["last_value"] if method == "persistence" else point["seasonal_value"]
            status = reason or ("available" if value is not None else "missing_seasonal_target")
            prediction = value if status == "available" else None
            error = (
                abs(prediction - point["actual"])
                if prediction is not None and point["actual"] is not None
                else None
            )
            denominator = point["denominator"]
            results.append(
                {
                    **{k: v for k, v in point.items() if k != "member_codes"},
                    "phase": phase,
                    "panel_id": panel_id,
                    "method": method,
                    "prediction": prediction,
                    "status": status,
                    "abs_error": error,
                    "common_scored": common,
                    "mase": float(error) / float(denominator)
                    if error is not None and denominator is not None and denominator > 0
                    else None,
                    "mase_status": "available"
                    if denominator is not None and denominator > 0
                    else "zero_or_missing_training_scale",
                    "interval_status": "not_calibrated",
                }
            )
    return results
