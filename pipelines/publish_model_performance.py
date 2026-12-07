"""Publish validated, aggregate-only shadow metrics without training or promotion."""

import argparse
import csv
import hashlib
import json
import os
import tempfile
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from bakul_bijak.config import load_pilot, malaysia_today
from pipelines.download import digest
from pipelines.forecast_io import verify_artifacts, writer
from pipelines.ingest import canonical
from pipelines.shadow_accuracy import METHODS, number, summarize
from services.api.model_performance import (
    MAX_BYTES,
    Counts,
    Group,
    PreparedReport,
    Snapshot,
    aggregate,
    report_digest,
)


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def prepare(score_run: Path, config: dict, *, today=None) -> Snapshot:
    today = today or malaysia_today()
    manifest = verify_artifacts(score_run)
    if not {"summary.json", "provenance.json", "scores.csv"}.issubset(manifest["artifact_sha256"]):
        raise ValueError("Expected sealed score, summary and provenance")
    summary, provenance = [
        read_json(score_run / f"{name}.json") for name in ("summary", "provenance")
    ]
    campaign_id = hashlib.sha256(canonical(config)).hexdigest()
    if (
        summary["campaign_id"] != campaign_id
        or provenance["campaign"] != config
        or manifest["identity"] != summary["score_id"]
        or config["public_forecasting_enabled"] is not False
        or summary["forecast_enabled"] is not False
        or digest(Path(config["pilot_path"])) != config["pilot_sha256"]
    ):
        raise ValueError("Score differs from the frozen campaign")
    pilot = load_pilot(Path(config["pilot_path"]))
    model_root = Path(config["model_run"])
    if digest(model_root / "manifest.json") != config["model_manifest_sha256"]:
        raise ValueError("Frozen model manifest changed")
    if verify_artifacts(model_root)["identity"] != config["model_run_id"]:
        raise ValueError("Frozen model identity differs")
    threshold = read_json(model_root / "provenance.json")["protocol"]["validation_gate"][
        "minimum_relative_macro_mae_improvement"
    ]
    districts = {d.id: d for d in pilot.districts}
    items = {i.item_code: i for i in pilot.items}
    with (score_run / "scores.csv").open(encoding="utf-8", newline="") as stream:
        records = list(csv.DictReader(stream))
    # Recompute paired absolute errors, task identities, dates and denominators.
    checked = summarize(records, summary)
    grouped = defaultdict(list)
    for row in records:
        code, horizon = int(row["item_code"]), int(row["horizon"])
        if (
            row["district_id"] not in districts
            or code not in items
            or (row["item"], row["unit"]) != (items[code].item, items[code].unit)
            or not config["target_start"] <= row["target_date"] <= config["target_end"]
        ):
            raise ValueError("Score outside the exact frozen cohort")
        if row["issued"] != "True" and row["prediction"]:
            raise ValueError("Unissued forecast has a prediction")
        grouped[row["district_id"], code, horizon].append(row)
    expected = {
        (district, code, horizon)
        for district in districts
        for code in items
        for horizon in config["model_horizons"]
    }
    if set(grouped) != expected:
        raise ValueError("Incomplete frozen evaluation cohort")
    groups = []
    for (district_id, code, horizon), rows in sorted(grouped.items()):
        count = len(rows) // 2
        elapsed = sum(r["method"] == "lightgbm" and r["elapsed_target"] == "True" for r in rows)
        local = summary | dict(
            planned_tasks_per_method=count,
            elapsed_target_tasks_per_method=elapsed,
            metrics_elapsed_targets=[],
        )
        result = summarize(rows, local)["overall"]
        mase = {method: [] for method in METHODS}
        for row in rows:
            value = number(row["mase"])
            if value is not None and row["abs_error"] == "":
                raise ValueError("MASE without an observed error")
            if row["common_scored"] == "True":
                mase[row["method"]].append(value)
        model, baseline = (mase[method] for method in METHODS)
        if [v is None for v in model] != [v is None for v in baseline]:
            raise ValueError("Paired MASE support differs")
        values = {method: [v for v in mase[method] if v is not None] for method in METHODS}
        district = districts[district_id]
        groups.append(
            Group(
                district_id=district_id,
                state=district.state,
                district=district.district,
                item_code=code,
                item=items[code].item,
                unit=items[code].unit,
                model_horizon=horizon,
                **{field: result[field] for field in Counts.model_fields},
                lightgbm_mae=result["lightgbm_macro_mae"],
                persistence_mae=result["persistence_macro_mae"],
                mase_common_n=len(values["lightgbm"]),
                **{
                    f"{method}_mase": sum(values[method], Decimal(0)) / len(values[method])
                    if values[method]
                    else None
                    for method in METHODS
                },
            )
        )
    totals = aggregate(groups)
    for key in Counts.model_fields:
        if totals[key] != checked["overall"][key]:
            raise ValueError("Aggregate denominators differ")
    for source in summary["metrics_elapsed_targets"]:
        expected_mase = number(source["macro_mase_common"])
        actual_mase = totals[f"{source['method']}_macro_mase"]
        if (expected_mase is None) != (actual_mase is None) or (
            actual_mase is not None and abs(actual_mase - expected_mase) > Decimal("1e-10")
        ):
            raise ValueError("Recomputed MASE differs from score summary")
    report = PreparedReport(
        **{
            key: summary[key]
            for key in (
                "score_id",
                "campaign_id",
                "observation_cutoff",
                "calendar_completed_through",
                "performance_state",
                "final_window_elapsed",
                "missing_issuance_days",
                "pending_issuance_days",
            )
        },
        scored_at=summary["scored_at_utc"],
        model_run_id=config["model_run_id"],
        target_start=config["target_start"],
        target_end=config["target_end"],
        forecast_enabled=False,
        recommended_method="persistence",
        promotion_status="not_approved",
        minimum_relative_mae_improvement=Decimal(str(threshold)),
        series_kind="fixed_store_panel_median",
        aggregation="macro_item_district_horizon_common",
        groups=groups,
    )
    if report.calendar_completed_through >= today or report.scored_at > datetime.now(UTC):
        raise ValueError("Future evaluation dates cannot be published")
    return Snapshot(report_id=report_digest(report), report=report)


def publish(snapshot: Snapshot, path: Path) -> str:
    content = (snapshot.model_dump_json(indent=2) + "\n").encode()
    if len(content) > MAX_BYTES:
        raise ValueError("Oversized performance projection")
    path.parent.mkdir(parents=True, exist_ok=True)
    history = path.parent / "model-performance"
    with writer(history):
        if path.exists():
            try:
                active = Snapshot.model_validate_json(path.read_bytes())
            except ValueError:
                active = None  # A validated publication can repair a damaged active copy.
            if active and active.report.scored_at > snapshot.report.scored_at:
                raise ValueError("Refusing to replace newer evaluation results")
        immutable = history / f"{snapshot.report_id}.json"
        if immutable.exists():
            if immutable.read_bytes() != content:
                raise ValueError("Immutable public report differs")
        else:
            with immutable.open("xb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
        temp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                dir=path.parent, suffix=".tmp", delete=False
            ) as stream:
                temp_path = Path(stream.name)
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp_path, path)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
    return snapshot.report_id


def latest_score(config: dict, root: Path) -> Path:
    campaign_id = hashlib.sha256(canonical(config)).hexdigest()
    scores = root / campaign_id[:20] / "scores"
    candidates = list(scores.glob("*/summary.json"))
    if not candidates:
        raise ValueError("No completed scores available")
    # Invalid newest metadata is an error; never silently substitute an older result.
    return max(
        candidates,
        key=lambda p: datetime.fromisoformat(read_json(p)["scored_at_utc"]),
    ).parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--score-run", type=Path)
    selection.add_argument("--latest", action="store_true")
    parser.add_argument("--campaign", type=Path, default=Path("configs/shadow_evaluation.json"))
    parser.add_argument("--shadow-root", type=Path, default=Path("data/forecasting/shadow"))
    parser.add_argument("--output", type=Path, default=Path("data/public/model-performance.json"))
    args = parser.parse_args()
    config = read_json(args.campaign)
    score = latest_score(config, args.shadow_root) if args.latest else args.score_run
    print(publish(prepare(score, config), args.output))


if __name__ == "__main__":
    main()
