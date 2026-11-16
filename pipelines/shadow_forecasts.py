"""Archive truly future forecasts once per day, then score immutable frozen panels."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import duckdb

from bakul_core.config import load_pilot
from pipelines import history_download, shadow_context
from pipelines.baselines import metrics, write_csv
from pipelines.download import digest
from pipelines.forecast_io import complete, verify_artifacts, write_json, writer
from pipelines.history_download import month_range
from pipelines.ingest import canonical
from pipelines.lightgbm_model import load_dataset, predict

MYT = ZoneInfo("Asia/Kuala_Lumpur")


def _now():
    return datetime.now(UTC)


def _day():
    return _now().astimezone(MYT).date()


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def read_csv(path):
    with Path(path).open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def campaign(config_path, root):
    config = read_json(config_path)
    start, end, first = [
        date.fromisoformat(config[k]) for k in ["target_start", "target_end", "first_issuance_date"]
    ]
    if (
        config["version"] != 1
        or config["timezone"] != "Asia/Kuala_Lumpur"
        or config["public_forecasting_enabled"]
        or start != first + timedelta(days=1)
        or (end - start).days != 27
        or config["model_horizons"] != [2, 3, 4, 5, 6, 7]
        or not 0 <= config["scoring_grace_days"] <= 30
    ):
        raise ValueError("Unsupported prospective campaign boundaries or policy")
    for path, sha in [
        (config["pilot_path"], config["pilot_sha256"]),
        (config["review_path"], config["review_sha256"]),
        (config["reference_bundle"], config["reference_bundle_sha256"]),
        (str(Path(config["model_run"]) / "manifest.json"), config["model_manifest_sha256"]),
    ]:
        if digest(Path(path)) != sha:
            raise ValueError(f"Frozen campaign input changed: {path}")
    model = verify_artifacts(Path(config["model_run"]))
    if model["identity"] != config["model_run_id"]:
        raise ValueError("Frozen model identity differs")
    summary = read_json(Path(config["model_run"]) / "summary.json")
    if date.fromisoformat(summary["training_cutoff"]) >= first:
        raise ValueError("Model training labels must precede first issuance")
    identity = hashlib.sha256(canonical(config)).hexdigest()
    location = root / identity[:20]
    if (location / "manifest.json").exists():
        verify_artifacts(location)
    else:
        with writer(location):
            write_json(location / "campaign.json", config)
            write_json(
                location / "registration.json",
                {
                    "campaign_id": identity,
                    "registered_at_utc": _now(),
                    "implementation_sha256": digest(Path(__file__)),
                },
            )
            complete(location, identity, ["campaign.json", "registration.json"])
    return config, location, identity


def validate_inputs(path, config, today, issuance=False):
    inputs = read_json(path)
    as_of = date.fromisoformat(inputs["as_of"])
    if as_of > today or (issuance and as_of != today):
        raise ValueError("Issuance needs today's source manifest; future input dates are refused")
    months = month_range(inputs["start_month"], inputs["end_month"])
    if inputs["start_month"] != config["history_start_month"]:
        raise ValueError("History start differs from the frozen campaign")
    if sorted(s["month"] for s in inputs["sources"] if s["dataset"] == "pricecatcher") != months:
        raise ValueError("Expected one snapshot per contiguous observation month")
    if sorted(s["dataset"] for s in inputs["sources"] if s["dataset"] != "pricecatcher") != [
        "lookup_item",
        "lookup_premise",
    ]:
        raise ValueError("Expected exactly two lookup snapshots")
    if months[-1] != (as_of - timedelta(days=1)).strftime("%Y-%m"):
        raise ValueError("Source month does not match completed-day cutoff")
    for s in inputs["sources"]:
        p = Path(s["path"])
        if digest(p) != s["sha256"] or p.stat().st_size != s["bytes"]:
            raise ValueError("Source snapshot integrity failed")
    return inputs


def refresh(config_path, root):
    config, location, _ = campaign(config_path, root)
    today = _day()
    if today > date.fromisoformat(config["target_end"]) + timedelta(
        days=config["scoring_grace_days"]
    ):
        raise ValueError("Campaign and outcome collection are closed")
    started = _now()
    manifest = history_download.collect(
        config["history_start_month"],
        (today - timedelta(days=1)).strftime("%Y-%m"),
        root / "raw",
        today,
    )
    receipt = {
        "started_at_utc": started,
        "completed_at_utc": _now(),
        "inputs": str(manifest),
        "inputs_sha256": digest(manifest),
    }
    receipts = location / "refreshes"
    receipts.mkdir(exist_ok=True)
    write_json(receipts / f"{uuid4().hex}.json", receipt)
    return manifest


def planned(config, day, pilot):
    if (
        not date.fromisoformat(config["first_issuance_date"])
        <= day
        < date.fromisoformat(config["target_end"])
    ):
        return []
    origin = day - timedelta(days=1)
    return [
        {
            "issuance_date": str(day),
            "origin": str(origin),
            "target_date": str(origin + timedelta(days=h)),
            "horizon": h,
            "district_id": d.id,
            "item_code": i.item_code,
            "item": i.item,
            "unit": i.unit,
        }
        for d in pilot.districts
        for i in pilot.items
        for h in config["model_horizons"]
        if config["target_start"] <= str(origin + timedelta(days=h)) <= config["target_end"]
    ]


def _key(row):
    return row["district_id"], int(row["item_code"]), int(row["horizon"]), str(row["target_date"])


def issue(config_path, inputs_path, root):
    config, location, identity = campaign(config_path, root)
    today = _day()
    pilot = load_pilot(Path(config["pilot_path"]))
    tasks = planned(config, today, pilot)
    if not tasks:
        raise ValueError("Today is outside the campaign issuance dates")
    issued = location / "issued"
    issued.mkdir(exist_ok=True)
    destination = issued / str(today)
    if (destination / "manifest.json").exists():
        verify_archive(destination, config, identity, today, pilot)
        return destination
    with writer(location / "issuance-writer"):
        if destination.exists():
            verify_archive(destination, config, identity, today, pilot)
            return destination
        attempts = location / "attempts"
        attempts.mkdir(exist_ok=True)
        attempt_id = uuid4().hex
        stage = location / f".building-{attempt_id}"
        stage.mkdir()
        started = _now()
        try:
            validate_inputs(inputs_path, config, today, True)
            prepared = shadow_context.latest_inputs(
                inputs_path, config, location / "inputs", today - timedelta(days=1)
            )
            features, _, metadata, _ = load_dataset(prepared)
            candidate_error = None
            try:
                candidate = predict(Path(config["model_run"]), prepared, stage / "candidate.csv")
                candidate_rows = {_key(r): r for r in read_csv(candidate)}
                candidate.unlink()
            except ValueError as error:
                allowed = (
                    "Historical inputs were revised",
                    "Feature implementation differs",
                    "Feature schema or exact item/unit identities differ",
                    "Feature profile implementation differs",
                    "Transformed feature schema differs",
                )
                if not str(error).startswith(allowed):
                    raise
                candidate_error = str(error)
                candidate_rows = {}
            indexed = {_key(r): r for r in features}
            stamp = _now()
            if stamp.astimezone(MYT).date() != today:
                raise ValueError("Job crossed issuance date; no prospective archive was published")
            output = []
            for task in tasks:
                r = indexed[_key(task)]
                m = candidate_rows.get(_key(task), {})
                target_start = datetime.combine(
                    date.fromisoformat(task["target_date"]), time.min, MYT
                )
                if stamp >= target_start.astimezone(UTC):
                    raise ValueError("Target day already started")
                output.append(
                    task
                    | {
                        "generated_at_utc": stamp.isoformat(),
                        "target_starts_at_utc": target_start.astimezone(UTC).isoformat(),
                        "days_ahead_at_issue": (target_start.date() - today).days,
                        "panel_id": r["panel_id"],
                        "member_count": r["member_count"],
                        "last_date": r["last_date"],
                        "persistence_prediction": r["persistence"],
                        "lightgbm_prediction": m.get("lightgbm_prediction") or None,
                        "baseline_status": r["status"],
                        "lightgbm_status": "model_input_incompatible"
                        if candidate_error
                        else r["status"],
                        "model_run_id": config["model_run_id"],
                        "input_dataset_id": metadata["dataset_id"],
                        "campaign_id": identity,
                        "public_forecast": False,
                        "interval_status": "not_calibrated",
                    }
                )
            write_csv(stage / "forecasts.csv", output)
            for name in ["context.json", "provenance.json", "metadata.json", "schema.json"]:
                shutil.copyfile(prepared / name, stage / name)
            write_json(
                stage / "issuance.json",
                {
                    "campaign_id": identity,
                    "issuance_date": today,
                    "generated_at_utc": stamp,
                    "source_manifest_sha256": digest(inputs_path),
                    "model_run_id": config["model_run_id"],
                    "rows": len(output),
                    "excluded_already_started_horizon_one": len(pilot.items) * len(pilot.districts),
                    "candidate_abstention": candidate_error,
                    "public_forecast": False,
                },
            )
            archive_id = hashlib.sha256(
                canonical(
                    {
                        "campaign": identity,
                        "day": today,
                        "forecasts": digest(stage / "forecasts.csv"),
                        "source": digest(inputs_path),
                        "producer": digest(Path(__file__)),
                    }
                )
            ).hexdigest()
            complete(stage, archive_id, [p.name for p in stage.iterdir() if p.is_file()])
            if _day() != today:
                raise ValueError("Job crossed issuance date before archive publication")
            stage.rename(destination)
            write_json(
                attempts / f"{attempt_id}.json",
                {
                    "started_at_utc": started,
                    "completed_at_utc": _now(),
                    "status": "issued",
                    "archive": str(destination),
                },
            )
            return destination
        except Exception as error:
            write_json(
                attempts / f"{attempt_id}.json",
                {
                    "started_at_utc": started,
                    "completed_at_utc": _now(),
                    "status": "failed",
                    "reason": str(error),
                },
            )
            raise


def verify_archive(path, config, identity, day, pilot):
    manifest = verify_artifacts(path)
    info = read_json(path / "issuance.json")
    records = read_csv(path / "forecasts.csv")
    stamp = datetime.fromisoformat(info["generated_at_utc"])
    if (
        info["campaign_id"] != identity
        or info["model_run_id"] != config["model_run_id"]
        or stamp.tzinfo is None
        or stamp.astimezone(MYT).date() != day
        or info["issuance_date"] != str(day)
    ):
        raise ValueError("Archive campaign/model/timestamp identity differs")
    if len(records) != len(planned(config, day, pilot)) or {_key(r) for r in records} != {
        _key(r) for r in planned(config, day, pilot)
    }:
        raise ValueError("Archive omits or duplicates planned forecast tasks")
    for r in records:
        if datetime.fromisoformat(r["generated_at_utc"]) != stamp or stamp >= datetime.combine(
            date.fromisoformat(r["target_date"]), time.min, MYT
        ).astimezone(UTC):
            raise ValueError("Archive is late or has inconsistent generation timestamps")
    return manifest, records


def score(config_path, inputs_path, root):
    config, location, identity = campaign(config_path, root)
    today = _day()
    inputs = validate_inputs(inputs_path, config, today)
    cutoff = min(today - timedelta(days=1), date.fromisoformat(inputs["as_of"]) - timedelta(days=1))
    calendar_cutoff = today - timedelta(days=1)
    pilot = load_pilot(Path(config["pilot_path"]))
    first = date.fromisoformat(config["first_issuance_date"])
    end = min(today, date.fromisoformat(config["target_end"]) - timedelta(days=1))
    archives = {}
    tasks = []
    missing = []
    pending = []
    for n in range(max(0, (end - first).days + 1)):
        day = first + timedelta(days=n)
        path = location / "issued" / str(day)
        if not path.exists():
            if day == today:
                pending.append(str(day))
                continue
            missing.append(str(day))
        else:
            manifest, forecast = verify_archive(path, config, identity, day, pilot)
            archives[str(day)] = {
                "path": path,
                "manifest": manifest,
                "forecasts": {_key(r): r for r in forecast},
                "context": read_json(path / "context.json"),
            }
        tasks.extend(planned(config, day, pilot))
    fingerprint = hashlib.sha256(
        canonical(
            {
                "campaign": identity,
                "cutoff": cutoff,
                "calendar_cutoff": calendar_cutoff,
                "inputs_sha256": digest(inputs_path),
                "archives": {d: a["manifest"] for d, a in archives.items()},
                "missing": missing,
                "pending": pending,
                "implementation": digest(Path(__file__)),
                "label_implementation": digest(Path(shadow_context.__file__)),
            }
        )
    ).hexdigest()
    output = location / "scores" / fingerprint[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output):
        due = [t for t in tasks if date.fromisoformat(t["target_date"]) <= calendar_cutoff]
        outcomes, items, stores = [], {}, {}
        if due and archives:
            codes = {m["premise_code"] for a in archives.values() for m in a["context"]["members"]}
            outcomes, items, stores = shadow_context.read_outcomes(
                inputs,
                codes,
                [i.item_code for i in pilot.items],
                cutoff,
                min(date.fromisoformat(a["context"]["origin"]) for a in archives.values())
                + timedelta(days=1),
            )
        truth = {
            d: shadow_context.labels(a["context"], outcomes, items, stores, cutoff)
            for d, a in archives.items()
        }
        records = []
        for task in tasks:
            a = archives.get(task["issuance_date"])
            forecast = a["forecasts"][_key(task)] if a else None
            key = (date.fromisoformat(task["target_date"]), task["district_id"], task["item_code"])
            contributors, actual = (
                truth[task["issuance_date"]].get(key, (0, None)) if a else (0, None)
            )
            is_due = key[0] <= calendar_cutoff
            if key[0] > cutoff:
                actual = None
            scales = (
                [
                    s
                    for s in a["context"]["scales"]
                    if s["district_id"] == task["district_id"]
                    and s["item_code"] == task["item_code"]
                ]
                if a
                else []
            )
            scale = scales[0]["denominator"] if scales else None
            values = {
                method: float(forecast[f"{method}_prediction"])
                if forecast and forecast[f"{method}_prediction"]
                else None
                for method in ["lightgbm", "persistence"]
            }
            common = actual is not None and all(v is not None for v in values.values())
            for method, value in values.items():
                error = (
                    abs(value - float(actual)) if value is not None and actual is not None else None
                )
                records.append(
                    task
                    | {
                        "phase": "prospective",
                        "method": method,
                        "prediction": value,
                        "actual": actual,
                        "abs_error": error,
                        "mase": error / float(scale)
                        if error is not None and scale is not None and float(scale) > 0
                        else None,
                        "common_scored": common,
                        "issued": bool(a),
                        "elapsed_target": is_due,
                        "contributors": contributors,
                        "generated_at_utc": forecast["generated_at_utc"] if a else None,
                        "outcome_status": "pending_target"
                        if not is_due
                        else "outcome_snapshot_stale"
                        if key[0] > cutoff
                        else "no_frozen_panel"
                        if not a
                        else "observed"
                        if actual is not None
                        else "missing_or_quarantined_target",
                    }
                )
        all_metrics = []
        elapsed_metrics = []
        if records:
            write_csv(output / "scores.csv", records)
            with duckdb.connect(config={"threads": 2}) as c:
                scores = metrics(c, output / "scores.csv")
                all_metrics = scores["overall"]
                for name, table in scores.items():
                    write_csv(output / f"metrics_{name}.csv", table)
                elapsed = [r for r in records if r["elapsed_target"]]
                if elapsed:
                    write_csv(output / "elapsed_scores.csv", elapsed)
                    elapsed_metrics = metrics(c, output / "elapsed_scores.csv")["overall"]
        observed = sum(r["method"] == "persistence" and r["actual"] is not None for r in records)
        window_done = today > date.fromisoformat(
            config["target_end"]
        ) and cutoff >= date.fromisoformat(config["target_end"])
        summary = {
            "campaign_id": identity,
            "score_id": fingerprint,
            "scored_at_utc": _now(),
            "observation_cutoff": cutoff,
            "calendar_completed_through": calendar_cutoff,
            "planned_tasks_per_method": len(tasks),
            "elapsed_target_tasks_per_method": len(due),
            "observed_panel_targets": observed,
            "missing_issuance_days": missing,
            "pending_issuance_days": pending,
            "metrics_all_planned": all_metrics,
            "metrics_elapsed_targets": elapsed_metrics,
            "performance_state": "awaiting_completed_targets"
            if not due
            else "collecting"
            if not window_done
            else "window_elapsed_with_reported_gaps",
            "final_window_elapsed": window_done,
            "forecast_enabled": False,
            "horizon_one": "not_prospectively_available_at_daily_issuance",
        }
        write_json(output / "summary.json", summary)
        write_json(
            output / "provenance.json",
            {
                "inputs": inputs,
                "campaign": config,
                "archives": {d: a["manifest"] for d, a in archives.items()},
            },
        )
        complete(
            output,
            fingerprint,
            [
                p.name
                for p in output.iterdir()
                if p.is_file() and p.name not in {"manifest.json", ".writer.lock"}
            ],
        )
    return output


def daily(config_path, root):
    config, _, _ = campaign(config_path, root)
    if _day() > date.fromisoformat(config["target_end"]) + timedelta(
        days=config["scoring_grace_days"]
    ):
        return {"status": "campaign_closed"}
    inputs = refresh(config_path, root)
    issued = (
        issue(config_path, inputs, root)
        if _day() < date.fromisoformat(config["target_end"])
        else None
    )
    scored = score(config_path, inputs, root)
    return {"inputs": str(inputs), "issued": str(issued) if issued else None, "score": str(scored)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["refresh", "issue", "score", "daily"])
    parser.add_argument("--campaign", type=Path, default=Path("configs/shadow_evaluation.json"))
    parser.add_argument("--inputs", type=Path)
    parser.add_argument("--root", type=Path, default=Path("data/forecasting/shadow"))
    args = parser.parse_args()
    if args.command in ["issue", "score"] and args.inputs is None:
        parser.error("--inputs is required for issue and score")
    result = {
        "refresh": lambda: refresh(args.campaign, args.root),
        "issue": lambda: issue(args.campaign, args.inputs, args.root),
        "score": lambda: score(args.campaign, args.inputs, args.root),
        "daily": lambda: daily(args.campaign, args.root),
    }[args.command]()
    print(json.dumps({"command": args.command, "result": result}, default=str))


if __name__ == "__main__":
    main()
