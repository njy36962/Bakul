"""Prepare, train and load seven pooled LightGBM models for offline price predictions."""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import time
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import duckdb
import lightgbm as lgb
import numpy as np

from pipelines import baselines, forecast_features, forecast_io, forecast_profiles
from pipelines.audit import rows
from pipelines.baselines import metrics, origins, write_csv
from pipelines.download import digest
from pipelines.forecast_io import Resources, complete, verify_artifacts, write_json, writer
from pipelines.ingest import canonical


def load_dataset(root):
    manifest = verify_artifacts(root)
    schema = json.loads((root / "schema.json").read_text(encoding="utf-8"))
    metadata = json.loads((root / "metadata.json").read_text(encoding="utf-8"))
    with duckdb.connect(config={"threads": 2}) as c:
        records = rows(
            c,
            "SELECT * FROM read_parquet(?) ORDER BY origin,district_id,item_code,horizon",
            [str(root / "features.parquet")],
        )
    return records, schema, metadata, manifest


def matrix(records, schema):
    values = [
        [float(r[f]) if r[f] is not None else np.nan for f in schema["features"]] for r in records
    ]
    result = np.asarray(values, dtype=np.float64).reshape(len(records), len(schema["features"]))
    for feature in schema["categorical"]:
        column = result[:, schema["features"].index(feature)]
        if not np.all(np.isfinite(column) & (column >= 0) & (column == np.floor(column))):
            raise ValueError(f"Invalid categorical encoding: {feature}")
    return result


def eligible(record):
    return record["status"] == "available" and record["persistence"] is not None


def split_training(records, cutoff, early_days):
    early_start = cutoff - timedelta(days=early_days - 1)
    fit_cutoff = early_start - timedelta(days=1)
    early_origins = set(origins(early_start, cutoff))
    labelled = [r for r in records if eligible(r) and r["actual"] is not None]
    fit = [r for r in labelled if r["target_date"] <= fit_cutoff]
    early = [
        r
        for r in labelled
        if r["origin"] in early_origins and early_start <= r["target_date"] <= cutoff
    ]
    return fit, early


def dataset(records, schema):
    labels = np.asarray([r["actual"] - r["persistence"] for r in records], dtype=float)
    return lgb.Dataset(
        matrix(records, schema),
        label=labels,
        feature_name=schema["features"],
        categorical_feature=schema["categorical"],
        free_raw_data=True,
    )


def fit_model(records, schema, settings, rounds, validation=None):
    if len(records) < 2 or (validation is not None and not validation):
        raise ValueError("Insufficient eligible labelled rows for chronological model fitting")
    train_set = dataset(records, schema)
    callbacks = [lgb.log_evaluation(period=0)]
    valid_sets = None
    if validation is not None:
        valid_sets = [dataset(validation, schema)]
        callbacks.append(lgb.early_stopping(settings["early_stopping_rounds"], verbose=False))
    started = time.perf_counter()
    model = lgb.train(
        settings["params"],
        train_set,
        num_boost_round=rounds,
        valid_sets=valid_sets,
        callbacks=callbacks,
    )
    return model, time.perf_counter() - started


def model_values(model, records, schema, floor, threads):
    available = [r for r in records if eligible(r)]
    started = time.perf_counter()
    changes = model.predict(matrix(available, schema), num_threads=threads) if available else []
    predictions = iter(changes)
    values = []
    for r in records:
        if not eligible(r):
            values.append(None)
            continue
        value = r["persistence"] + float(next(predictions))
        if not np.isfinite(value):
            raise ValueError("Model produced a nonfinite prediction")
        values.append(
            float(Decimal(str(max(floor, value))).quantize(Decimal(".001"), rounding=ROUND_HALF_UP))
        )
    return values, time.perf_counter() - started


def scored_records(records, values, phase, fold):
    result = []
    for r, value in zip(records, values, strict=True):
        common = value is not None and r["persistence"] is not None and r["actual"] is not None
        for method, estimate in [("lightgbm", value), ("persistence", r["persistence"])]:
            error = (
                abs(estimate - r["actual"])
                if estimate is not None and r["actual"] is not None
                else None
            )
            denominator = r["denominator"]
            result.append(
                {
                    "phase": phase,
                    "fold": fold,
                    "origin": r["origin"],
                    "target_date": r["target_date"],
                    "district_id": r["district_id"],
                    "item_code": r["item_code"],
                    "unit": r["unit"],
                    "horizon": r["horizon"],
                    "panel_id": r["panel_id"],
                    "method": method,
                    "prediction": estimate,
                    "actual": r["actual"],
                    "abs_error": error,
                    "common_scored": common,
                    "mase": error / denominator
                    if error is not None and denominator is not None and denominator > 0
                    else None,
                    "status": r["status"],
                }
            )
    return result


def validation_choice(scores, settings, training_seconds):
    overall = {r["method"]: r for r in scores["overall"]}
    p, learned = overall["persistence"], overall["lightgbm"]
    improvement = (
        1 - learned["macro_mae_common"] / p["macro_mae_common"]
        if p["macro_mae_common"] is not None
        and p["macro_mae_common"] > 0
        and learned["macro_mae_common"] is not None
        else None
    )
    coverage = learned["predicted"] / p["predicted"] if p["predicted"] else 0
    district_ok = True
    for p in [r for r in scores["by_district"] if r["method"] == "persistence"]:
        other = next(
            r
            for r in scores["by_district"]
            if r["method"] == "lightgbm" and r["district_id"] == p["district_id"]
        )
        a, b = p["macro_mae_common"], other["macro_mae_common"]
        district_ok &= (
            a is not None and b is not None and b <= a * settings["maximum_district_mae_ratio"]
        )
    support = all(
        r["common_n"] >= settings["minimum_shared_tasks_per_series_horizon"]
        for r in scores["by_series_horizon"]
    )
    gates = {
        "error": improvement is not None
        and improvement >= settings["minimum_relative_macro_mae_improvement"],
        "coverage": coverage >= settings["minimum_prediction_coverage_ratio"],
        "districts": district_ok,
        "support": support,
        "training_cost": training_seconds <= settings["maximum_training_seconds"],
    }
    return {
        "recommended_method": "lightgbm" if all(gates.values()) else "persistence",
        "relative_macro_mae_improvement": improvement,
        "prediction_coverage_ratio": coverage,
        "gates": gates,
        "public_forecast": False,
        "promotion_status": "awaiting_fresh_final_test_and_calibration",
    }


def check_protocol(settings, metadata):
    cutoff = date.fromisoformat(settings["training_cutoff"])
    if (
        settings["version"] != 1
        or settings["origin_step_days"] != 1
        or settings["target"] != "change_from_persistence"
        or settings["public_forecasting_enabled"]
        or settings["params"]["num_threads"] < 1
        or settings["num_boost_round"] < 1
        or settings["minimum_prediction"] <= 0
        or settings["early_stopping_target_days"] < 7
        or settings.get("feature_profile", "base") not in forecast_profiles.PROFILES
    ):
        raise ValueError("Unsupported model protocol")
    if cutoff > date.fromisoformat(metadata["cutoff"]):
        raise ValueError("Prepared history does not reach the training cutoff")
    if settings["history_start"] != metadata["history_start"]:
        raise ValueError("Protocol and prepared history start differ")
    final_start, final_end = [
        date.fromisoformat(settings["final_test"][k]) for k in ["target_start", "target_end"]
    ]
    if final_start <= cutoff or final_end < final_start:
        raise ValueError("Fresh final targets must follow all model training labels")
    previous_end = None
    for fold in settings["folds"]:
        start, end = [date.fromisoformat(fold[k]) for k in ["validation_start", "validation_end"]]
        origins(start, end)
        if end > cutoff or (previous_end is not None and start <= previous_end):
            raise ValueError("Invalid chronological validation blocks")
        previous_end = end
    if not settings["folds"]:
        raise ValueError("At least one chronological development fold is required")


def track_run(output, summary, settings, tracking_dir):
    # Import only for training; prediction needs no tracking service or database.
    from mlflow import MlflowClient

    tracking_dir = tracking_dir.resolve()
    tracking_dir.mkdir(parents=True, exist_ok=True)
    uri = "sqlite:///" + (tracking_dir / "tracking.db").as_posix()
    client = MlflowClient(tracking_uri=uri)
    name = "bakul-lightgbm"
    experiment = client.get_experiment_by_name(name)
    exp_id = (
        experiment.experiment_id
        if experiment
        else client.create_experiment(name, artifact_location=(tracking_dir / "artifacts").as_uri())
    )
    run = client.create_run(
        exp_id,
        tags={
            "bakul.run_id": summary["run_id"],
            "evaluation_kind": "retrospective_development_validation",
            "public_forecast": "false",
        },
    )
    rid = run.info.run_id
    try:
        for key, value in settings["params"].items():
            client.log_param(rid, key, value)
        client.log_param(rid, "training_cutoff", settings["training_cutoff"])
        for metric in summary["metrics"]:
            for field in ["macro_mae_common", "prediction_coverage", "common_coverage"]:
                if metric[field] is not None:
                    client.log_metric(rid, f"validation.{metric['method']}.{field}", metric[field])
        client.log_metric(rid, "training_seconds", summary["training_seconds"])
        resource_sets = {
            "preparation": summary["preparation_resources"],
            "model_job": json.loads((output / "resources.json").read_text(encoding="utf-8")),
        }
        for stage, values in resource_sets.items():
            for field in ["seconds", "sampled_peak_process_rss_mb"]:
                client.log_metric(rid, f"{stage}.{field}", values[field])
        for name in [
            "provenance.json",
            "schema.json",
            "summary.json",
            "folds.json",
            "validation_predictions.csv",
            "resources.json",
            "metrics_by_horizon.csv",
            "metrics_by_district.csv",
            "feature_importance.csv",
        ]:
            client.log_artifact(rid, str(output / name))
        client.log_artifacts(rid, str(output / "models"), artifact_path="models")
        client.set_terminated(rid, "FINISHED")
    except Exception:
        client.set_terminated(rid, "FAILED")
        raise
    return {"tracking_uri": uri, "experiment_id": exp_id, "run_id": rid}


def train(prepared, config_path, output_root, tracking_dir):
    records, prepared_schema, metadata, prepared_manifest = load_dataset(prepared)
    settings = json.loads(config_path.read_text(encoding="utf-8"))
    check_protocol(settings, metadata)
    records, schema = forecast_profiles.apply_profile(
        records, prepared_schema, settings.get("feature_profile", "base")
    )
    provenance = {
        "dataset_manifest": prepared_manifest,
        "metadata": metadata,
        "schema": schema,
        "prepared_schema": prepared_schema,
        "feature_implementation": json.loads(
            (prepared / "provenance.json").read_text(encoding="utf-8")
        )["implementation"],
        "preparation_resources": json.loads(
            (prepared / "resources.json").read_text(encoding="utf-8")
        ),
        "protocol": settings,
        "lightgbm_version": lgb.__version__,
        "numpy_version": np.__version__,
        "dependency_lock_sha256": digest(Path("uv.lock")),
        "implementation": {
            Path(x).name: digest(Path(x))
            for x in [
                __file__,
                forecast_features.__file__,
                forecast_io.__file__,
                baselines.__file__,
                forecast_profiles.__file__,
            ]
        },
    }
    identity = hashlib.sha256(canonical(provenance)).hexdigest()
    output = output_root / identity[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output):
        return _train_new(
            output, records, schema, metadata, settings, provenance, identity, tracking_dir
        )


def _train_new(output, records, schema, metadata, settings, provenance, identity, tracking_dir):
    with Resources() as measured:
        (output / "models").mkdir(exist_ok=True)
        all_predictions, fold_info, rounds_by_h = [], [], {h: [] for h in range(1, 8)}
        training_seconds, prediction_seconds = 0.0, 0.0
        for fold_number, fold in enumerate(settings["folds"], 1):
            start, end = [
                date.fromisoformat(fold[k]) for k in ["validation_start", "validation_end"]
            ]
            cutoff = start - timedelta(days=1)
            fold_origins = set(origins(start, end))
            for h in range(1, 8):
                horizon_rows = [r for r in records if r["horizon"] == h]
                fit, early = split_training(
                    horizon_rows, cutoff, settings["early_stopping_target_days"]
                )
                provisional, seconds = fit_model(
                    fit, schema, settings, settings["num_boost_round"], early
                )
                training_seconds += seconds
                best = max(1, provisional.best_iteration)
                rounds_by_h[h].append(best)
                training = [
                    r
                    for r in horizon_rows
                    if eligible(r) and r["actual"] is not None and r["target_date"] <= cutoff
                ]
                model, seconds = fit_model(training, schema, settings, best)
                training_seconds += seconds
                validation = [r for r in horizon_rows if r["origin"] in fold_origins]
                values, seconds = model_values(
                    model,
                    validation,
                    schema,
                    settings["minimum_prediction"],
                    settings["params"]["num_threads"],
                )
                prediction_seconds += seconds
                all_predictions.extend(
                    scored_records(validation, values, "validation", fold_number)
                )
                fold_info.append(
                    {
                        "fold": fold_number,
                        "horizon": h,
                        "best_iteration": best,
                        "fit_rows": len(fit),
                        "inner_rows": len(early),
                        "refit_rows": len(training),
                        "fit_max_label": max(r["target_date"] for r in fit),
                        "inner_max_label": max(r["target_date"] for r in early),
                        "refit_max_label": max(r["target_date"] for r in training),
                        "validation_start": start,
                        "validation_end": end,
                    }
                )
            print(f"Trained validation fold {fold_number}/{len(settings['folds'])}", flush=True)
        write_csv(output / "validation_predictions.csv", all_predictions)
        with duckdb.connect(config={"threads": 2}) as connection:
            scores = metrics(connection, output / "validation_predictions.csv")
            by_fold = rows(
                connection,
                """
                SELECT fold,method,count(*) planned,count(prediction) predicted,
                    count(abs_error) FILTER(WHERE common_scored) common_n,
                    avg(abs_error) FILTER(WHERE common_scored) micro_mae_common
                FROM predictions GROUP BY ALL ORDER BY fold,method
            """,
            )
        final_rounds = {}
        importance = []
        final_cutoff = date.fromisoformat(settings["training_cutoff"])
        for h in range(1, 8):
            training = [
                r
                for r in records
                if r["horizon"] == h
                and eligible(r)
                and r["actual"] is not None
                and r["target_date"] <= final_cutoff
            ]
            best = max(1, int(statistics.median(rounds_by_h[h])))
            model, seconds = fit_model(training, schema, settings, best)
            training_seconds += seconds
            model.save_model(str(output / "models" / f"h{h}.txt"))
            final_rounds[str(h)] = {
                "rounds": best,
                "training_rows": len(training),
                "max_label": max(r["target_date"] for r in training),
            }
            importance.extend(
                {"horizon": h, "feature": name, "gain": float(gain)}
                for name, gain in zip(
                    schema["features"], model.feature_importance("gain"), strict=True
                )
            )
        choice = validation_choice(scores, settings["validation_gate"], training_seconds)
        summary = {
            "run_id": identity,
            "dataset_id": metadata["dataset_id"],
            "feature_profile": settings.get("feature_profile", "base"),
            "feature_count": len(schema["features"]),
            "training_cutoff": settings["training_cutoff"],
            "final_rounds": final_rounds,
            "metrics": scores["overall"],
            "selection": choice,
            "training_seconds": training_seconds,
            "preparation_resources": provenance["preparation_resources"],
            "validation_prediction_seconds": prediction_seconds,
            "final_test": settings["final_test"],
            "final_test_status": "pending_unseen_outcomes",
            "forecast_enabled": False,
            "interval_status": "not_calibrated",
        }
        write_json(output / "schema.json", schema)
        write_json(output / "provenance.json", provenance)
        write_json(output / "folds.json", fold_info)
        write_json(output / "summary.json", summary)
        for name, records_out in scores.items():
            write_csv(output / f"metrics_{name}.csv", records_out)
        write_csv(output / "metrics_by_fold.csv", by_fold)
        write_csv(output / "feature_importance.csv", importance)
    write_json(output / "resources.json", measured.result)
    tracking = track_run(output, summary, settings, tracking_dir)
    write_json(output / "tracking.json", tracking)
    complete(
        output,
        identity,
        [
            p.relative_to(output).as_posix()
            for p in output.rglob("*")
            if p.is_file() and p.name not in {"manifest.json", ".writer.lock"}
        ],
    )
    return output


def predict(model_dir, prepared, output_path, origin=None):
    verify_artifacts(model_dir)
    records, schema, metadata, _ = load_dataset(prepared)
    provenance = json.loads((model_dir / "provenance.json").read_text(encoding="utf-8"))
    summary = json.loads((model_dir / "summary.json").read_text(encoding="utf-8"))
    settings = provenance["protocol"]
    if schema != provenance.get("prepared_schema", provenance["schema"]):
        raise ValueError("Feature schema or exact item/unit identities differ from the model")
    profile = settings.get("feature_profile", "base")
    if profile != "base" and provenance["implementation"].get("forecast_profiles.py") != digest(
        Path(forecast_profiles.__file__)
    ):
        raise ValueError("Feature profile implementation differs; train a new model")
    records, schema = forecast_profiles.apply_profile(records, schema, profile)
    if schema != provenance["schema"]:
        raise ValueError("Transformed feature schema differs from the trained model")
    cutoff = date.fromisoformat(summary["training_cutoff"])
    feature_implementation = json.loads((prepared / "provenance.json").read_text(encoding="utf-8"))[
        "implementation"
    ]
    if feature_implementation != provenance["feature_implementation"]:
        raise ValueError("Feature implementation differs; prepare and train a new model")
    old = {
        day: sha
        for day, sha in provenance["metadata"]["history_day_hashes"].items()
        if day <= str(cutoff)
    }
    new = {day: sha for day, sha in metadata["history_day_hashes"].items() if day <= str(cutoff)}
    if old != new:
        raise ValueError("Historical inputs were revised; train a new model before prediction")
    when = date.fromisoformat(origin or metadata["cutoff"])
    if when < cutoff or when > date.fromisoformat(metadata["cutoff"]):
        raise ValueError("Prediction origin must follow training and have prepared observations")
    result = []
    with Resources() as measured:
        for h in range(1, 8):
            batch = [r for r in records if r["origin"] == when and r["horizon"] == h]
            if not batch:
                raise ValueError("No prepared rows for prediction origin")
            booster = lgb.Booster(model_file=str(model_dir / "models" / f"h{h}.txt"))
            values, _ = model_values(
                booster,
                batch,
                schema,
                settings["minimum_prediction"],
                settings["params"]["num_threads"],
            )
            for r, value in zip(batch, values, strict=True):
                method = summary["selection"]["recommended_method"]
                result.append(
                    {
                        k: r[k]
                        for k in [
                            "origin",
                            "issued_on",
                            "target_date",
                            "horizon",
                            "district_id",
                            "district",
                            "state",
                            "item_code",
                            "item",
                            "unit",
                            "panel_id",
                            "member_count",
                            "last_date",
                            "status",
                        ]
                    }
                    | {
                        "lightgbm_prediction": value,
                        "persistence_prediction": r["persistence"],
                        "recommended_method": method,
                        "recommended_prediction": value
                        if method == "lightgbm"
                        else r["persistence"],
                        "model_run_id": summary["run_id"],
                        "input_dataset_id": metadata["dataset_id"],
                        "public_forecast": False,
                        "interval_status": "not_calibrated",
                    }
                )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    write_csv(output_path, result)
    write_json(output_path.with_suffix(".resources.json"), measured.result)
    return output_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prep = sub.add_parser("prepare", help="Validate source files and prepare past-only features")
    prep.add_argument("--inputs", type=Path, required=True)
    prep.add_argument("--reference-bundle", type=Path, required=True)
    prep.add_argument("--pilot", type=Path, default=Path("configs/pilot.yaml"))
    prep.add_argument("--reviews", type=Path, default=Path("configs/price_reviews.csv"))
    prep.add_argument("--output", type=Path, default=Path("data/forecasting/features"))
    training = sub.add_parser(
        "train", help="Chronological validation and seven saved LightGBM models"
    )
    training.add_argument("--dataset", type=Path, required=True)
    training.add_argument("--config", type=Path, default=Path("configs/lightgbm_experiment.json"))
    training.add_argument("--output", type=Path, default=Path("data/forecasting/lightgbm"))
    training.add_argument("--tracking-dir", type=Path, default=Path("data/mlflow"))
    inference = sub.add_parser("predict", help="Load saved models without fitting")
    inference.add_argument("--model-run", type=Path, required=True)
    inference.add_argument("--dataset", type=Path, required=True)
    inference.add_argument(
        "--origin", help="Last completed Malaysian date; defaults to dataset cutoff"
    )
    inference.add_argument(
        "--output", type=Path, default=Path("data/forecasting/lightgbm_predictions.csv")
    )
    args = parser.parse_args()
    if args.command == "prepare":
        path = forecast_features.prepare(
            args.inputs, args.pilot, args.reference_bundle, args.reviews, args.output
        )
    elif args.command == "train":
        path = train(args.dataset, args.config, args.output, args.tracking_dir)
    else:
        path = predict(args.model_run, args.dataset, args.output, args.origin)
    print(f"{args.command} output: {path}")


if __name__ == "__main__":
    main()
