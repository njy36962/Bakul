"""Audit frozen history and current 90-day panels; never publish or enable forecasts."""

from __future__ import annotations

import argparse
import calendar
import hashlib
import json
import math
import platform
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb

from bakul_core import config as core_config
from bakul_core.config import load_pilot
from pipelines import audit, ingest
from pipelines.audit import export, prepare, rows
from pipelines.download import digest
from pipelines.history_download import month_range
from pipelines.ingest import EXPECTED_TYPES, canonical, read_reviews

VERSION = "forecast-readiness-v1"


def write_json(path, value):
    def safe(v):
        if isinstance(v, dict):
            return {k: safe(x) for k, x in v.items()}
        if isinstance(v, list):
            return [safe(x) for x in v]
        if isinstance(v, float) and not math.isfinite(v):
            return str(v)
        return v

    path.write_text(
        json.dumps(safe(value), indent=2, default=str, allow_nan=False) + "\n", encoding="utf-8"
    )


def verify_source(connection, source, table):
    path = Path(source["path"])
    if digest(path) != source["sha256"] or path.stat().st_size != source["bytes"]:
        raise ValueError(f"Snapshot integrity check failed: {path}")
    connection.execute(f"CREATE TABLE {table} AS SELECT * FROM read_parquet(?)", [str(path)])
    actual = {r[0]: r[1] for r in connection.execute(f"DESCRIBE {table}").fetchall()}
    if actual != EXPECTED_TYPES[source["dataset"]]:
        raise ValueError(f"Unknown source schema: {source['dataset']}: {actual}")


def load_lookup(connection, source, name):
    verify_source(connection, source, "raw_" + name)
    key = "item_code" if name == "lookup_item" else "premise_code"
    # Quarantine every duplicated/null lookup key, rather than multiplying joins.
    connection.execute(f"""
        CREATE TABLE {name} AS SELECT * FROM raw_{name}
        WHERE {key}>0 AND {key} IN (
            SELECT {key} FROM raw_{name} GROUP BY {key} HAVING count(*)=1);
    """)
    return rows(
        connection,
        f"""
        SELECT '{name}' dataset,count(*) raw_rows,
            count(*)-(SELECT count(*) FROM {name}) quarantined_lookup_rows
        FROM raw_{name}
    """,
    )[0]


def inspect_lookups(connection, current, reference, pilot):
    quality = [load_lookup(connection, current[name], name) for name in current]
    changes = []
    for name, source in reference.items():
        verify_source(connection, source, "raw_reference_" + name)
        key = "item_code" if name == "lookup_item" else "premise_code"
        connection.execute(f"""
            CREATE TABLE reference_{name} AS SELECT * FROM raw_reference_{name}
            WHERE {key}>0 AND {key} IN (
                SELECT {key} FROM raw_reference_{name} GROUP BY {key} HAVING count(*)=1)
        """)
        fields = (
            ["item", "unit", "item_group", "item_category"]
            if name == "lookup_item"
            else ["premise", "address", "premise_type", "state", "district"]
        )
        changed = " OR ".join(f"a.{f} IS DISTINCT FROM b.{f}" for f in fields)
        values = ",".join(f"a.{f} old_{f},b.{f} new_{f}" for f in fields)
        changes.extend(
            rows(
                connection,
                f"""
            SELECT '{name}' dataset,coalesce(a.{key},b.{key}) code,
                CASE WHEN a.{key} IS NULL THEN 'added'
                     WHEN b.{key} IS NULL THEN 'removed' ELSE 'changed' END change_kind,
                {values}
            FROM reference_{name} a FULL JOIN {name} b USING({key})
            WHERE a.{key} IS NULL OR b.{key} IS NULL OR {changed}
            ORDER BY code
        """,
            )
        )
    identities = []
    for item in pilot.items:
        found = connection.execute(
            "SELECT item,unit FROM lookup_item WHERE item_code=?", [item.item_code]
        ).fetchone()
        identities.append(
            {
                "item_code": item.item_code,
                "expected_item": item.item,
                "expected_unit": item.unit,
                "actual_item": found[0] if found else None,
                "actual_unit": found[1] if found else None,
                "matches": bool(found and tuple(found) == (item.item, item.unit)),
            }
        )
    return quality, changes, identities


def run_audit(inputs_path, pilot_path, output_root, *, reference_path=None, review_path=None):
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    pilot = load_pilot(pilot_path)
    as_of = date.fromisoformat(inputs["as_of"])
    cutoff = as_of - timedelta(days=1)  # Do not count an unfinished Malaysian day as complete.
    sources = inputs["sources"]
    months = month_range(inputs["start_month"], inputs["end_month"])
    observations = sorted(
        [s for s in sources if s["dataset"] == "pricecatcher"], key=lambda s: s["month"]
    )
    current = {s["dataset"]: s for s in sources if s["dataset"] != "pricecatcher"}
    if (
        [s["month"] for s in observations] != months
        or set(current) != {"lookup_item", "lookup_premise"}
        or len(sources) != len(months) + 2
    ):
        raise ValueError("History requires one snapshot per contiguous month and two lookups")
    if months[-1] > cutoff.strftime("%Y-%m"):
        raise ValueError("History includes a month beyond the completed-day cutoff")
    reference = {}
    if reference_path:
        reference = {
            s["dataset"]: s
            for s in json.loads(reference_path.read_text(encoding="utf-8"))["sources"]
            if s["dataset"] != "pricecatcher"
        }
    reviews = read_reviews(review_path) if review_path else []
    implementation = {
        Path(module).name: digest(Path(module))
        for module in (__file__, audit.__file__, ingest.__file__, core_config.__file__)
    }
    runtime = {"python": platform.python_version(), "duckdb": duckdb.__version__}
    fingerprint = hashlib.sha256(
        canonical(
            {
                "inputs": inputs,
                "pilot": digest(pilot_path),
                "reference": reference,
                "reviews": reviews,
                "version": VERSION,
                "implementation": implementation,
                "runtime": runtime,
            }
        )
    ).hexdigest()
    output = output_root / fingerprint[:20]
    output.mkdir(parents=True, exist_ok=True)
    (output / "months").mkdir(exist_ok=True)
    temp = output / "temp"
    temp.mkdir(exist_ok=True)
    config = {"threads": 2, "memory_limit": "1GB", "temp_directory": str(temp.resolve())}
    connection = duckdb.connect(config=config)
    lookup_quality, changes, identities = inspect_lookups(connection, current, reference, pilot)
    # A changed premise identity cannot safely become one continuous historical store.
    blocked = [
        int(c["code"])
        for c in changes
        if c["dataset"] == "lookup_premise" and c["change_kind"] == "changed"
    ]
    connection.execute("CREATE TABLE allow_items(item_code BIGINT,item VARCHAR,unit VARCHAR)")
    connection.executemany(
        "INSERT INTO allow_items VALUES (?,?,?)",
        [(i.item_code, i.item, i.unit) for i in pilot.items],
    )
    connection.execute("CREATE TABLE districts(district_id VARCHAR,state VARCHAR,district VARCHAR)")
    connection.executemany(
        "INSERT INTO districts VALUES (?,?,?)",
        [(d.id, d.state, d.district) for d in pilot.districts],
    )
    connection.execute("CREATE TABLE blocked_premises(premise_code BIGINT)")
    if blocked:
        connection.executemany("INSERT INTO blocked_premises VALUES (?)", [(p,) for p in blocked])
    monthly, paths, national_days = [], [], []
    for source in observations:
        year, month = map(int, source["month"].split("-"))
        start = date(year, month, 1)
        end = min(date(year, month, calendar.monthrange(year, month)[1]), cutoff)
        with duckdb.connect(config=config) as part:
            for name, lookup in current.items():
                load_lookup(part, lookup, name)
            verify_source(part, source, "pricecatcher")
            quality = prepare(part, start, end)
            quality.update(month=source["month"], calendar_days=(end - start).days + 1)
            monthly.append(quality)
            national_days.extend(
                [
                    x[0]
                    for x in part.execute("SELECT date FROM source_dates ORDER BY date").fetchall()
                ]
            )
            path = output / "months" / f"{source['month']}.parquet"
            # National pilot-item observations also supply the existing 5x reference check.
            part.execute(
                """
                CREATE TABLE selected AS
                SELECT date,premise_code,item_code,price,?::VARCHAR snapshot_sha256
                FROM clean WHERE item_code IN (SELECT unnest(?::BIGINT[]))
            """,
                [source["sha256"], [i.item_code for i in pilot.items]],
            )
            part.execute("COPY selected TO ? (FORMAT PARQUET)", [str(path)])
            paths.append(str(path))
        print(f"Audited {source['month']}: {quality['raw_rows']:,} raw rows", flush=True)
    connection.execute("CREATE TABLE history AS SELECT * FROM read_parquet(?)", [paths])
    connection.execute("""
        CREATE TABLE exact_history AS SELECT h.* FROM history h
        JOIN lookup_item i USING(item_code) JOIN allow_items a USING(item_code)
        ANTI JOIN blocked_premises b USING(premise_code)
        WHERE i.item=a.item AND i.unit=a.unit;
        CREATE TABLE candidates AS
        SELECT h.*,d.district_id,
            lag(price) OVER(PARTITION BY premise_code,item_code ORDER BY date) previous_price
        FROM exact_history h JOIN lookup_premise p USING(premise_code)
        JOIN districts d USING(state,district);
        CREATE TABLE national_reference AS
        SELECT item_code,median(price) national_median FROM exact_history GROUP BY item_code;
        CREATE TABLE reviews(snapshot_sha256 VARCHAR,date DATE,premise_code BIGINT,
            item_code BIGINT,price DECIMAL(18,6),decision VARCHAR,reviewed_on DATE);
    """)
    eligible_reviews = [r for r in reviews if date.fromisoformat(r["reviewed_on"]) <= cutoff]
    if eligible_reviews:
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
                for r in eligible_reviews
            ],
        )
    connection.execute("""
        CREATE TABLE flagged AS SELECT c.*,n.national_median,
            price<n.national_median/5 OR price>n.national_median*5 AS extreme,
            coalesce(price>previous_price*2 OR price<previous_price/2,false) AS large_jump
        FROM candidates c JOIN national_reference n USING(item_code);
        CREATE TABLE decisions AS SELECT f.*,
            CASE WHEN r.decision='quarantine' THEN 'reviewed_quarantine'
                 WHEN (extreme OR large_jump) AND coalesce(r.decision,'')<>'accept'
                    THEN 'positive_price_pending_review'
                 WHEN abs(f.price-round(f.price,2))>0.00000001 OR
                      try_cast(round(f.price,2) AS DECIMAL(12,2)) IS NULL
                    THEN 'unsupported_money_precision'
                 ELSE NULL END quarantine_reason
        FROM flagged f LEFT JOIN reviews r ON r.snapshot_sha256=f.snapshot_sha256 AND
            r.date=f.date AND r.premise_code=f.premise_code AND r.item_code=f.item_code AND
            r.price=try_cast(f.price AS DECIMAL(18,6));
        CREATE TABLE accepted AS
        SELECT date,premise_code,item_code,price::DECIMAL(12,2) price,district_id,snapshot_sha256
        FROM decisions WHERE quarantine_reason IS NULL;
    """)
    start = date.fromisoformat(months[0] + "-01")
    completed_end = min(cutoff, as_of.replace(day=1) - timedelta(days=1))
    history_days = int(pilot.rules["forecast_panel_history_days"])
    coverage = float(pilot.rules["calendar_coverage_required_for_forecast_panel"])
    recent_start = cutoff - timedelta(days=history_days - 1)
    minimum = int(pilot.rules["minimum_comparable_premises"])
    connection.execute(
        """
        CREATE TABLE bounds AS SELECT ?::DATE start_date,?::DATE completed_end,
            ?::DATE recent_start,?::DATE cutoff,?::INT history_days,?::DOUBLE coverage,
            ?::INT minimum_members,?::DATE as_of;
        """,
        [start, completed_end, recent_start, cutoff, history_days, coverage, minimum, as_of],
    )
    connection.execute(
        """
        CREATE TABLE calendar AS SELECT d::DATE date FROM bounds,
            generate_series(start_date,cutoff,INTERVAL 1 DAY) t(d);
        CREATE TABLE pairs AS SELECT district_id,item_code FROM districts CROSS JOIN allow_items;
        CREATE TABLE store_coverage AS
        SELECT district_id,item_code,premise_code,count(*) observations,
            min(date) first_observation,max(date) last_observation,
            count(*) FILTER(WHERE date<=b.completed_end) completed_days,
            count(*) FILTER(WHERE date>=b.recent_start) recent_days,
            count(*) FILTER(WHERE date>=b.recent_start)>=ceil(b.coverage*b.history_days)
                AND b.cutoff-b.start_date+1>=b.history_days AS eligible
        FROM accepted CROSS JOIN bounds b
        GROUP BY district_id,item_code,premise_code,b.completed_end,b.recent_start,
            b.coverage,b.history_days,b.cutoff,b.start_date;
        CREATE TABLE members AS SELECT * FROM store_coverage WHERE eligible;
        CREATE TABLE panel_sizes AS SELECT p.*,count(m.premise_code) members
        FROM pairs p LEFT JOIN members m USING(district_id,item_code) GROUP BY ALL;
        CREATE TABLE panel_daily AS
        SELECT a.district_id,a.item_code,a.date,count(*) contributors,
            median(a.price::DECIMAL(14,3)) median_price
        FROM accepted a JOIN members m USING(district_id,item_code,premise_code)
        GROUP BY ALL;
        CREATE TABLE panel_targets AS
        SELECT s.*,c.date,coalesce(d.contributors,0) contributors,
            CASE WHEN s.members>=b.minimum_members AND
                      coalesce(d.contributors,0)>=ceil(b.coverage*s.members)
                 THEN d.median_price ELSE NULL END panel_median
        FROM panel_sizes s CROSS JOIN calendar c CROSS JOIN bounds b
        LEFT JOIN panel_daily d USING(district_id,item_code,date)
        WHERE c.date>=b.recent_start;
        CREATE TABLE target_support AS
        SELECT district_id,item_code,
            count(t.panel_median) supported_target_days,
            max(t.date) FILTER(WHERE t.panel_median IS NOT NULL) latest_target
        FROM panel_targets t GROUP BY district_id,item_code;
        CREATE TABLE readiness AS
        SELECT p.district_id,p.item_code,p.members eligible_members,
            t.supported_target_days,t.latest_target,b.as_of-t.latest_target target_age_days,
            p.members>=b.minimum_members AS panel_eligible,
            CASE WHEN p.members<b.minimum_members THEN 'insufficient_consistent_stores'
                 WHEN b.as_of-t.latest_target<=? THEN 'candidate_for_baseline_evaluation'
                 ELSE 'eligible_panel_but_stale_or_missing_target' END readiness
        FROM panel_sizes p JOIN target_support t USING(district_id,item_code)
        CROSS JOIN bounds b;
    """,
        [int(pilot.rules["freshness_max_age_calendar_days_inclusive"])],
    )
    # Explicit identity failures must not disappear from the 25x2 report grid.
    bad_items = [i["item_code"] for i in identities if not i["matches"]]
    if bad_items:
        connection.execute(
            "UPDATE readiness SET readiness='item_identity_mismatch' WHERE "
            "item_code IN (SELECT unnest(?::BIGINT[]))",
            [bad_items],
        )
    connection.execute("""
        CREATE TABLE observed_daily AS
        SELECT district_id,item_code,date,count(*) reporting_stores,
            median(price::DECIMAL(14,3)) observed_median
        FROM accepted GROUP BY ALL;
        CREATE TABLE history_calendar AS
        SELECT p.*,c.date,coalesce(d.reporting_stores,0) reporting_stores
        FROM pairs p CROSS JOIN calendar c
        LEFT JOIN observed_daily d USING(district_id,item_code,date);
        CREATE TABLE missing_runs AS
        SELECT *,date-(row_number() OVER(
            PARTITION BY district_id,item_code ORDER BY date))::INTEGER run_id
        FROM history_calendar WHERE reporting_stores=0;
        CREATE TABLE gap_lengths AS
        SELECT district_id,item_code,run_id,count(*) gap_days FROM missing_runs GROUP BY ALL;
    """)
    export(
        connection,
        """
        SELECT h.district_id,h.item_code,min(h.date) window_start,max(h.date) window_end,
            count(*) calendar_days,count(*) FILTER(WHERE reporting_stores>0) observed_days,
            count(*) FILTER(WHERE reporting_stores>=3) three_store_days,
            count(*) FILTER(WHERE h.date<=b.completed_end AND reporting_stores>0)
                completed_month_observed_days,
            median(reporting_stores) median_daily_stores_including_missing,
            coalesce((SELECT max(gap_days) FROM gap_lengths g
                WHERE g.district_id=h.district_id AND g.item_code=h.item_code),0) longest_gap_days
        FROM history_calendar h CROSS JOIN bounds b GROUP BY h.district_id,h.item_code
        ORDER BY h.district_id,h.item_code
        """,
        output / "annual_coverage.csv",
    )
    export(
        connection,
        """
        SELECT d.district_id,c.date FROM districts d CROSS JOIN calendar c
        ANTI JOIN (SELECT DISTINCT district_id,date FROM accepted) a USING(district_id,date)
        ORDER BY district_id,date
        """,
        output / "district_missing_dates.csv",
    )
    export(
        connection,
        """
        SELECT district_id,strftime(date,'%Y-%m') AS month,count(*) accepted_rows,
            count(DISTINCT date) observed_days,count(DISTINCT premise_code) stores
        FROM accepted GROUP BY ALL ORDER BY district_id,month
        """,
        output / "monthly_pilot_coverage.csv",
    )
    export(
        connection,
        """
        SELECT r.*,d.state,d.district,a.item,a.unit,
            round(r.supported_target_days::DOUBLE/b.history_days,4) target_calendar_coverage
        FROM readiness r JOIN districts d USING(district_id)
        JOIN allow_items a USING(item_code) CROSS JOIN bounds b ORDER BY district_id,item_code
    """,
        output / "item_district_readiness.csv",
    )
    export(
        connection,
        "SELECT * FROM store_coverage ORDER BY district_id,item_code,premise_code",
        output / "store_coverage.csv",
    )
    export(
        connection,
        "SELECT district_id,item_code,premise_code,recent_days FROM members "
        "ORDER BY district_id,item_code,premise_code",
        output / "panel_members.csv",
    )
    export(
        connection,
        "SELECT * FROM decisions WHERE quarantine_reason IS NOT NULL "
        "ORDER BY date,premise_code,item_code",
        output / "pilot_quarantine.csv",
    )
    export(
        connection,
        "SELECT * FROM panel_targets ORDER BY district_id,item_code,date",
        output / "panel_targets.csv",
    )
    connection.execute(
        "COPY accepted TO ? (FORMAT PARQUET)", [str(output / "pilot_observations.parquet")]
    )
    source_days = set(national_days)
    missing = [
        str(r[0])
        for r in connection.execute("SELECT date FROM calendar ORDER BY date").fetchall()
        if r[0] not in source_days
    ]
    summary = {
        "audit_id": fingerprint,
        "version": VERSION,
        "implementation": implementation,
        "runtime": runtime,
        "audit_as_of": as_of,
        "history_start": start,
        "completed_history_end": completed_end,
        "cutoff": cutoff,
        "recent_start": recent_start,
        "history_days": history_days,
        "coverage_required": coverage,
        "minimum_panel_members": minimum,
        "monthly_quality": monthly,
        "lookup_quality": lookup_quality,
        "lookup_change_counts": {
            name: sum(x["dataset"] == name for x in changes) for name in current
        },
        "blocked_changed_premises": blocked,
        "item_identities": identities,
        "missing_national_dates": missing,
        "counts": rows(
            connection,
            """
            SELECT (SELECT count(*) FROM candidates) pilot_candidates,
                (SELECT count(*) FROM accepted) accepted_pilot_rows,
                (SELECT count(*) FROM decisions WHERE quarantine_reason IS NOT NULL) quarantined,
                (SELECT count(*) FROM readiness WHERE panel_eligible) eligible_panels,
                (SELECT count(*) FROM readiness
                 WHERE readiness='candidate_for_baseline_evaluation') evaluation_candidates
        """,
        )[0],
        "status_counts": rows(
            connection,
            "SELECT district_id,readiness,count(*) items "
            "FROM readiness GROUP BY ALL ORDER BY district_id,readiness",
        ),
        "forecast_enabled": False,
        "limitations": [
            "Current lookups plus retained references do not prove year-long identity stability.",
            "Panels are selected at this cutoff only; these are not historical backtest panels.",
            "Positive-price screening uses the existing thresholds on this frozen audit history.",
            "Readiness is for baseline evaluation, not approval to publish forecasts.",
        ],
    }
    write_json(output / "lookup_changes.json", changes)
    write_json(
        output / "source_manifest.json",
        {"inputs": inputs, "reference": reference, "pilot_sha256": digest(pilot_path)},
    )
    write_json(output / "summary.json", summary)
    connection.close()
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--pilot", type=Path, default=Path("configs/pilot.yaml"))
    parser.add_argument("--reference-bundle", type=Path)
    parser.add_argument("--reviews", type=Path, default=Path("configs/price_reviews.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/forecasting/audits"))
    args = parser.parse_args()
    output = run_audit(
        args.inputs,
        args.pilot,
        args.output,
        reference_path=args.reference_bundle,
        review_path=args.reviews,
    )
    print(f"Audit artifacts: {output}")


if __name__ == "__main__":
    main()
