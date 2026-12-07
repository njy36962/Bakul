"""Backtest and generate private state and Malaysia forecasts from pinned history."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

import duckdb

from bakul_bijak import config as core_config
from bakul_bijak.config import District, load_pilot, malaysia_today
from pipelines import audit, baseline_panels, baselines, forecast_readiness, ingest
from pipelines.download import digest
from pipelines.forecast_io import Resources, complete, verify_artifacts, write_json, writer
from pipelines.history_download import month_range
from pipelines.nationwide_stage import RETAIL_TYPES

COUNTRY_ID = "country-malaysia"


def through_month(inputs, month):
    return {
        **inputs,
        "end_month": month,
        "sources": [
            s for s in inputs["sources"] if s["dataset"] != "pricecatcher" or s["month"] <= month
        ],
    }


def set_nationwide_areas(connection, pilot):
    """Replace the pilot geography while reusing its cleaned exact-item history."""
    connection.execute(
        """CREATE TABLE retail_premises AS SELECT premise_code,state FROM lookup_premise
        WHERE trim(premise_type) IN (SELECT unnest(?::VARCHAR[]))
          AND trim(state) <> '' AND trim(district) <> ''""",
        [list(RETAIL_TYPES)],
    )
    states = connection.execute("SELECT DISTINCT state FROM retail_premises ORDER BY state")
    areas = [District(id=COUNTRY_ID, state="Malaysia", district="Malaysia")]
    areas.extend(
        District(
            id="state-" + hashlib.sha256(state.encode()).hexdigest()[:20],
            state=state,
            district=state,
        )
        for (state,) in states.fetchall()
    )
    if len(areas) == 1:
        raise ValueError("No state geography with eligible retail premises")
    connection.execute("DELETE FROM districts")
    connection.executemany(
        "INSERT INTO districts VALUES (?, ?, ?)", [(d.id, d.state, d.district) for d in areas]
    )
    connection.execute(
        "CREATE OR REPLACE TABLE pairs AS SELECT * FROM districts CROSS JOIN allowed"
    )
    connection.execute(
        """CREATE OR REPLACE TABLE pilot_candidates AS
        WITH candidates AS MATERIALIZED (
            SELECT h.*, p.state, lag(price) OVER (
                PARTITION BY h.premise_code,h.item_code ORDER BY date
            ) previous_price
            FROM national_history h JOIN retail_premises p USING(premise_code)
        )
        SELECT c.* EXCLUDE(state), d.district_id FROM candidates c
        JOIN districts d USING(state) WHERE d.district_id <> ?
        UNION ALL
        SELECT c.* EXCLUDE(state), ? AS district_id FROM candidates c""",
        [COUNTRY_ID, COUNTRY_ID],
    )
    return pilot.model_copy(update={"districts": areas})


def run(inputs_path, protocol_path, pilot_path, reference_path, review_path, output_root):
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    pilot = load_pilot(pilot_path)
    step = protocol["origin_step_days"]
    if type(step) is not int or not 1 <= step <= 7:
        raise ValueError("Origin step must be one to seven calendar days")
    as_of = date.fromisoformat(inputs["as_of"])
    origin = as_of - timedelta(days=1)
    months = month_range(inputs["start_month"], inputs["end_month"])
    observations = [s for s in inputs["sources"] if s["dataset"] == "pricecatcher"]
    if (
        sorted(s["month"] for s in observations) != months
        or origin.strftime("%Y-%m") not in months
        or months[-1] > as_of.strftime("%Y-%m")
        or as_of > malaysia_today()
    ):
        raise ValueError("Need contiguous monthly history through the last completed Malaysian day")
    dates = baselines.validate_protocol(
        {**protocol, "origin_step_days": 1}, through_month(inputs, protocol["cutoff"][:7]), pilot
    )
    dates = {phase: values[::step] for phase, values in dates.items()}
    reference_sources = [
        s
        for s in json.loads(reference_path.read_text(encoding="utf-8"))["sources"]
        if s["dataset"] != "pricecatcher"
    ]
    reference = {s["dataset"]: s for s in reference_sources}
    if len(reference_sources) != 2 or set(reference) != {"lookup_item", "lookup_premise"}:
        raise ValueError("Need both retained reference lookups")
    for source in [*inputs["sources"], *reference_sources]:
        path = Path(source["path"])
        if path.stat().st_size != source["bytes"] or digest(path) != source["sha256"]:
            raise ValueError(f"Snapshot integrity check failed: {path}")
    reviews = ingest.read_reviews(review_path)
    provenance = {
        "version": 1,
        "inputs": inputs,
        "reference": reference,
        "protocol": protocol,
        "item_cohort_sha256": digest(pilot_path),
        "reviews": reviews,
        "retail_types": RETAIL_TYPES,
        "implementation": {
            Path(path).name: digest(Path(path))
            for path in (
                __file__,
                baseline_panels.__file__,
                baselines.__file__,
                audit.__file__,
                forecast_readiness.__file__,
                ingest.__file__,
                core_config.__file__,
            )
        },
        "runtime": {"python": platform.python_version(), "duckdb": duckdb.__version__},
        "dependency_lock_sha256": digest(Path("uv.lock")),
    }
    identity = hashlib.sha256(ingest.canonical(provenance)).hexdigest()
    output = output_root / identity[:20]
    with writer(output_root):
        if output.exists():
            if verify_artifacts(output)["identity"] != identity:
                raise ValueError("Nationwide forecast run identity mismatch")
            return output
        with TemporaryDirectory(prefix=".building-", dir=output_root) as temporary:
            work = Path(temporary)
            stage = work / "result"
            months_dir = work / "months"
            stage.mkdir()
            months_dir.mkdir()
            with Resources() as resources:
                evaluate(
                    through_month(inputs, origin.strftime("%Y-%m")),
                    reference,
                    pilot,
                    reviews,
                    dates,
                    protocol,
                    as_of,
                    stage,
                    months_dir,
                    work / "spill",
                )
            write_json(stage / "input_provenance.json", provenance)
            write_json(stage / "resources.json", resources.result)
            complete(stage, identity, [p.name for p in stage.iterdir() if p.is_file()])
            stage.rename(output)
    return output


def evaluate(inputs, reference, pilot, reviews, dates, protocol, as_of, stage, months, spill):
    origin = as_of - timedelta(days=1)
    config = {"threads": 2, "memory_limit": "768MB", "temp_directory": str(spill.resolve())}
    with duckdb.connect(config=config) as connection:
        quality = baseline_panels.load_history(
            connection, inputs, reference, pilot, reviews, months, origin
        )
        pilot = set_nationwide_areas(connection, pilot)
        validation = baselines.evaluate_origins(
            connection, dates["validation"], pilot, "validation", stage
        )
        selection = {
            area.id: baselines.select_method(
                [row for row in validation["by_district"] if row["district_id"] == area.id],
                protocol["selection"],
            )
            for area in pilot.districts
        }
        write_json(stage / "selection.json", selection)
        selection_sha = digest(stage / "selection.json")
        test = baselines.evaluate_origins(connection, dates["test"], pilot, "test", stage)
        points, members, _ = baseline_panels.build_origin(connection, origin, pilot)
        connection.close()

    projections = [
        {**row, "days_ahead_from_as_of": (row["target_date"] - as_of).days}
        for row in baseline_panels.predictions(points, pilot, "offline_projection")
        if row["target_date"] > as_of and row["method"] == selection[row["district_id"]]["method"]
    ]
    baselines.write_csv(stage / "offline_projections.csv", projections)
    if members:
        baselines.write_csv(stage / "projection_members.csv", members)
    baselines.write_csv(
        stage / "metrics_by_area.csv", validation["by_district"] + test["by_district"]
    )
    baselines.write_csv(
        stage / "metrics_by_series_horizon.csv",
        validation["by_series_horizon"] + test["by_series_horizon"],
    )
    write_json(stage / "input_quality.json", quality)
    write_json(
        stage / "summary.json",
        {
            "generated_at_utc": datetime.now(UTC).isoformat(),
            "snapshot_as_of": as_of,
            "projection_origin": origin,
            "evaluation_kind": "retrospective_frozen_snapshots",
            "evaluation_origins": dates,
            "selection_sha256_before_test": selection_sha,
            "forecast_enabled": False,
            "interval_status": "not_calibrated",
            "exact_items": len(pilot.items),
            "areas": [
                {
                    "area_id": area.id,
                    "scope": "country" if area.id == COUNTRY_ID else "state",
                    "label": area.district,
                    "method": selection[area.id]["method"],
                    "planned_projections": sum(
                        row["district_id"] == area.id for row in projections
                    ),
                    "available_projections": sum(
                        row["district_id"] == area.id and row["prediction"] is not None
                        for row in projections
                    ),
                }
                for area in pilot.districts
            ],
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--reference-bundle", type=Path, required=True)
    parser.add_argument(
        "--protocol", type=Path, default=Path("configs/nationwide_forecast_evaluation.json")
    )
    parser.add_argument("--output", type=Path, default=Path("data/forecasting/nationwide"))
    args = parser.parse_args()
    print(
        run(
            args.inputs,
            args.protocol,
            Path("configs/pilot.yaml"),
            args.reference_bundle,
            Path("configs/price_reviews.csv"),
            args.output,
        )
    )


if __name__ == "__main__":
    main()
