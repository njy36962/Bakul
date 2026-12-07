"""Evaluate predeclared baselines and save offline shadow predictions; never publish."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import platform
from datetime import date, timedelta
from pathlib import Path

import duckdb

from bakul_bijak import config as core_config
from bakul_bijak.config import load_pilot
from pipelines import audit, baseline_panels, forecast_readiness, ingest
from pipelines.audit import rows
from pipelines.download import digest
from pipelines.history_download import month_range
from pipelines.ingest import canonical, read_reviews


def write_json(path, value):
    path.write_text(
        json.dumps(value, indent=2, default=str, allow_nan=False) + "\n",
        encoding="utf-8",
        newline="\n",
    )


def write_csv(path, records):
    if not records:
        raise ValueError(f"Cannot write an empty evidence table: {path.name}")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=records[0].keys(), lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)


def origins(start, end, horizon=7):
    """Calendar origins whose entire horizon is inside one target-date segment."""
    if horizon != 7 or end - start < timedelta(days=horizon - 1):
        raise ValueError("A baseline segment needs at least seven target days")
    return [
        start - timedelta(days=1) + timedelta(days=n)
        for n in range((end - start).days + 2 - horizon)
    ]


def validate_protocol(protocol, inputs, pilot):
    if (
        protocol["version"] != 1
        or protocol["horizons"] != 7
        or protocol["origin_step_days"] != 1
        or protocol["public_forecasting_enabled"]
    ):
        raise ValueError("Unsupported baseline protocol or public forecasting enabled")
    start, cutoff = (date.fromisoformat(protocol[k]) for k in ("history_start", "cutoff"))
    v = {k: date.fromisoformat(x) for k, x in protocol["validation"].items()}
    t = {k: date.fromisoformat(x) for k, x in protocol["test"].items()}
    if (
        v["target_end"] + timedelta(days=1) != t["target_start"]
        or t["target_end"] != cutoff
        or v["target_start"] - start
        < timedelta(days=int(pilot.rules["forecast_panel_history_days"]))
        or cutoff >= date.fromisoformat(inputs["as_of"])
    ):
        raise ValueError("Invalid history, cutoff or chronological phase boundaries")
    selection = protocol["selection"]
    if (
        selection["default"] != "persistence"
        or selection["challenger"] != "seasonal_naive_7"
        or not 0 <= selection["minimum_relative_macro_mae_improvement"] < 1
        or not 0 < selection["minimum_prediction_coverage_ratio"] <= 1
    ):
        raise ValueError("Invalid baseline selection rule")
    months = month_range(inputs["start_month"], inputs["end_month"])
    observations = [s for s in inputs["sources"] if s["dataset"] == "pricecatcher"]
    if (
        sorted(s["month"] for s in observations) != months
        or sorted(s["dataset"] for s in inputs["sources"] if s["dataset"] != "pricecatcher")
        != ["lookup_item", "lookup_premise"]
        or start != date.fromisoformat(months[0] + "-01")
        or months[-1] != cutoff.strftime("%Y-%m")
    ):
        raise ValueError("Expected contiguous pinned history and exactly two lookups")
    return {
        "validation": origins(**{k.replace("target_", ""): x for k, x in v.items()}),
        "test": origins(**{k.replace("target_", ""): x for k, x in t.items()}),
    }


def metrics(connection, prediction_path):
    connection.execute(
        """CREATE OR REPLACE TABLE predictions AS SELECT * FROM read_csv_auto(?,
            types={'prediction':'DOUBLE','actual':'DOUBLE','abs_error':'DOUBLE',
                   'mase':'DOUBLE','common_scored':'BOOLEAN'})""",
        [str(prediction_path)],
    )
    connection.execute("""
        CREATE OR REPLACE TABLE series_metrics AS
        SELECT phase,method,district_id,item_code,horizon,count(*) planned,
            count(prediction) predicted,count(actual) observed,count(abs_error) scored,
            count(abs_error) FILTER(WHERE common_scored) common_n,
            avg(abs_error) mae_available,
            avg(abs_error) FILTER(WHERE common_scored) mae_common,
            count(mase) mase_n,avg(mase) mase_available,
            avg(mase) FILTER(WHERE common_scored) mase_common
        FROM predictions GROUP BY ALL;
    """)
    series = rows(
        connection,
        "SELECT * FROM series_metrics ORDER BY phase,method,district_id,item_code,horizon",
    )
    overall = rows(
        connection,
        """
        SELECT phase,method,sum(planned)::INT planned,sum(predicted)::INT predicted,
            sum(observed)::INT observed,sum(scored)::INT scored,sum(common_n)::INT common_n,
            avg(mae_common) macro_mae_common,
            sum(mae_common*common_n)/nullif(sum(common_n),0) micro_mae_common,
            sum(mae_available*scored)/nullif(sum(scored),0) micro_mae_available,
            sum(predicted)::DOUBLE/sum(planned) prediction_coverage,
            sum(observed)::DOUBLE/sum(planned) target_coverage,
            sum(scored)::DOUBLE/sum(planned) scored_coverage,
            sum(common_n)::DOUBLE/sum(planned) common_coverage,
            count(*) FILTER(WHERE common_n>0)::INT supported_series_horizon_groups,
            sum(mase_n)::INT mase_n,avg(mase_common) macro_mase_common
        FROM series_metrics GROUP BY phase,method ORDER BY phase,method
    """,
    )
    by_horizon = rows(
        connection,
        """
        SELECT phase,method,horizon,sum(planned)::INT planned,sum(predicted)::INT predicted,
            sum(observed)::INT observed,sum(scored)::INT scored,sum(common_n)::INT common_n,
            avg(mae_common) macro_mae_common,
            sum(mae_common*common_n)/nullif(sum(common_n),0) micro_mae_common,
            avg(mase_common) macro_mase_common
        FROM series_metrics GROUP BY phase,method,horizon ORDER BY phase,method,horizon
    """,
    )
    districts = rows(
        connection,
        """
        SELECT phase,method,district_id,sum(planned)::INT planned,sum(predicted)::INT predicted,
            sum(scored)::INT scored,sum(common_n)::INT common_n,avg(mae_common) macro_mae_common
        FROM series_metrics GROUP BY phase,method,district_id ORDER BY phase,method,district_id
    """,
    )
    return {
        "overall": overall,
        "by_series_horizon": series,
        "by_horizon": by_horizon,
        "by_district": districts,
    }


def select_method(validation_metrics, settings):
    by_method = {r["method"]: r for r in validation_metrics}
    p, s = (by_method[x] for x in ("persistence", "seasonal_naive_7"))
    error = p["macro_mae_common"]
    improvement = (
        1 - s["macro_mae_common"] / error
        if error is not None and error > 0 and s["macro_mae_common"] is not None
        else None
    )
    coverage_ratio = s["predicted"] / p["predicted"] if p["predicted"] else None
    chosen = "persistence"
    if (
        improvement is not None
        and improvement >= settings["minimum_relative_macro_mae_improvement"]
        and coverage_ratio is not None
        and coverage_ratio >= settings["minimum_prediction_coverage_ratio"]
    ):
        chosen = "seasonal_naive_7"
    return {
        "method": chosen,
        "relative_macro_mae_improvement": improvement,
        "prediction_coverage_ratio": coverage_ratio,
        "rule": settings,
        "based_on": "validation_only",
        "validation_metrics": validation_metrics,
    }


def evaluate_origins(connection, dates, pilot, phase, output):
    all_predictions, all_members, all_screening = [], [], []
    for n, origin in enumerate(dates):
        points, members, screening = baseline_panels.build_origin(connection, origin, pilot)
        records = baseline_panels.predictions(points, pilot, phase)
        all_predictions.extend(records)
        all_members.extend({"phase": phase, "origin": origin, **r} for r in members)
        all_screening.extend({"phase": phase, "origin": origin, **r} for r in screening)
        if (n + 1) % 10 == 0 or n == len(dates) - 1:
            print(f"Evaluated {phase}: {n + 1}/{len(dates)} daily origins", flush=True)
    path = output / f"{phase}_predictions.csv"
    write_csv(path, all_predictions)
    if all_members:
        write_csv(output / f"{phase}_members.csv", all_members)
    if all_screening:
        write_csv(output / f"{phase}_screening.csv", all_screening)
    return metrics(connection, path)


def run(inputs_path, protocol_path, pilot_path, reference_path, review_path, output_root):
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    pilot = load_pilot(pilot_path)
    dates = validate_protocol(protocol, inputs, pilot)
    reference = {
        s["dataset"]: s
        for s in json.loads(reference_path.read_text(encoding="utf-8"))["sources"]
        if s["dataset"] != "pricecatcher"
    }
    if set(reference) != {"lookup_item", "lookup_premise"}:
        raise ValueError("Need both retained reference lookups")
    for source in [*inputs["sources"], *reference.values()]:
        p = Path(source["path"])
        if digest(p) != source["sha256"] or p.stat().st_size != source["bytes"]:
            raise ValueError(f"Snapshot integrity check failed: {p}")
    reviews = read_reviews(review_path)
    implementation = {
        Path(x).name: digest(Path(x))
        for x in (
            __file__,
            baseline_panels.__file__,
            audit.__file__,
            ingest.__file__,
            forecast_readiness.__file__,
            core_config.__file__,
        )
    }
    provenance = {
        "version": "baselines-v1",
        "inputs": inputs,
        "reference": reference,
        "protocol": protocol,
        "pilot_sha256": digest(pilot_path),
        "reviews": reviews,
        "implementation": implementation,
        "runtime": {"python": platform.python_version(), "duckdb": duckdb.__version__},
        "dependency_lock_sha256": digest(Path("uv.lock")),
    }
    run_id = hashlib.sha256(canonical(provenance)).hexdigest()
    output = output_root / run_id[:20]
    output.mkdir(parents=True, exist_ok=True)
    completion = output / "run_manifest.json"
    if completion.exists():
        saved = json.loads(completion.read_text())
        for name, sha in saved["artifact_sha256"].items():
            if digest(output / name) != sha:
                raise ValueError(f"Completed baseline artifact was modified: {name}")
        return output
    for name in ("months", "temp"):
        (output / name).mkdir(exist_ok=True)
    cutoff = date.fromisoformat(protocol["cutoff"])
    with duckdb.connect(
        config={
            "threads": 2,
            "memory_limit": "1GB",
            "temp_directory": str((output / "temp").resolve()),
        }
    ) as connection:
        quality = baseline_panels.load_history(
            connection, inputs, reference, pilot, reviews, output / "months", cutoff
        )
        validation = evaluate_origins(connection, dates["validation"], pilot, "validation", output)
        selection = select_method(validation["overall"], protocol["selection"])
        # Persist the choice BEFORE any final-test origin or error is calculated.
        write_json(output / "selection.json", selection)
        selection_sha = digest(output / "selection.json")
        test = evaluate_origins(connection, dates["test"], pilot, "test", output)
        points, _, _ = baseline_panels.build_origin(connection, cutoff, pilot)
        shadow = [
            r
            for r in baseline_panels.predictions(points, pilot, "shadow")
            if r["method"] == selection["method"]
        ]
        for record in shadow:
            record["input_run_id"] = run_id
            record["public_forecast"] = False
        write_csv(output / "shadow_predictions.csv", shadow)
        combined = {key: validation[key] + test[key] for key in validation}
        for key, records in combined.items():
            write_csv(output / f"metrics_{key}.csv", records)
        statuses = []
        for phase in ("validation", "test"):
            connection.execute(
                "CREATE OR REPLACE TABLE statuses AS SELECT * FROM read_csv_auto(?)",
                [str(output / f"{phase}_predictions.csv")],
            )
            statuses.extend(
                rows(
                    connection,
                    "SELECT phase,method,status,count(*) tasks "
                    "FROM statuses GROUP BY ALL ORDER BY phase,method,status",
                )
            )
        write_csv(output / "status_counts.csv", statuses)
        summary = {
            "run_id": run_id,
            "selection": selection,
            "metrics": combined["overall"],
            "origin_counts": {k: len(v) for k, v in dates.items()},
            "shadow_cutoff": cutoff,
            "shadow_method": selection["method"],
            "shadow_tasks": len(shadow),
            "shadow_available": sum(r["prediction"] is not None for r in shadow),
            "forecast_enabled": False,
            "interval_status": "not_calibrated",
            "evaluation_kind": "retrospective_frozen_snapshots",
            "selection_sha256_before_test": selection_sha,
        }
        write_json(output / "summary.json", summary)
        write_json(output / "input_provenance.json", provenance)
        write_json(output / "input_quality.json", quality)
    names = sorted(p.name for p in output.iterdir() if p.is_file())
    write_json(
        completion, {"run_id": run_id, "artifact_sha256": {n: digest(output / n) for n in names}}
    )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--protocol", type=Path, default=Path("configs/baseline_evaluation.json"))
    parser.add_argument("--pilot", type=Path, default=Path("configs/pilot.yaml"))
    parser.add_argument("--reference-bundle", type=Path, required=True)
    parser.add_argument("--reviews", type=Path, default=Path("configs/price_reviews.csv"))
    parser.add_argument("--output", type=Path, default=Path("data/forecasting/baselines"))
    args = parser.parse_args()
    output = run(
        args.inputs, args.protocol, args.pilot, args.reference_bundle, args.reviews, args.output
    )
    print(f"Baseline artifacts: {output}")


if __name__ == "__main__":
    main()
