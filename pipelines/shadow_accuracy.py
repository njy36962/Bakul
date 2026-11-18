"""Export paired interim accuracy and coverage without training or promotion."""

import argparse
import csv
import hashlib
import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path

from pipelines.baselines import write_csv
from pipelines.download import digest
from pipelines.forecast_io import complete, verify_artifacts, write_json, writer
from pipelines.ingest import canonical

METHODS = ("lightgbm", "persistence")
KEY = ("issuance_date", "origin", "target_date", "district_id", "item_code", "horizon")


def number(value):
    if value in (None, ""):
        return None
    result = Decimal(str(value))
    if not result.is_finite() or result < 0:
        raise ValueError("Invalid forecast score number")
    return result


def flag(value):
    if value not in ("True", "False"):
        raise ValueError("Invalid forecast score flag")
    return value == "True"


def summarize(records, summary):
    pairs = defaultdict(dict)
    for row in records:
        if row["method"] not in METHODS or row["phase"] != "prospective":
            raise ValueError("Expected paired prospective methods")
        key = tuple(row[k] for k in KEY)
        if row["method"] in pairs[key]:
            raise ValueError("Duplicate forecast task/method")
        pairs[key][row["method"]] = row
    grouped = defaultdict(list)
    labels = {}
    elapsed = []
    for pair in pairs.values():
        if set(pair) != set(METHODS):
            raise ValueError("Missing paired forecast method")
        model, baseline = (pair[m] for m in METHODS)
        for key in (
            "item",
            "unit",
            "actual",
            "elapsed_target",
            "outcome_status",
            "contributors",
            "issued",
        ):
            if model[key] != baseline[key]:
                raise ValueError("Paired forecast labels or identities differ")
        code, horizon = int(model["item_code"]), int(model["horizon"])
        identity = model["item"], model["unit"]
        if code in labels and labels[code] != identity:
            raise ValueError("Exact item identity differs across tasks")
        labels[code] = identity
        actual = number(model["actual"])
        values = {m: number(pair[m]["prediction"]) for m in METHODS}
        common = actual is not None and all(v is not None for v in values.values())
        due = flag(model["elapsed_target"])
        target = date.fromisoformat(model["target_date"])
        if (
            horizon not in range(2, 8)
            or (target - date.fromisoformat(model["origin"])).days != horizon
            or (
                date.fromisoformat(model["issuance_date"]) - date.fromisoformat(model["origin"])
            ).days
            != 1
        ):
            raise ValueError("Inconsistent prospective horizon")
        if due != (target <= date.fromisoformat(summary["calendar_completed_through"])):
            raise ValueError("Elapsed flag differs from completed calendar dates")
        if actual is not None and (
            not due or target > date.fromisoformat(summary["observation_cutoff"])
        ):
            raise ValueError("Future target has an outcome")
        if any(value is not None and value <= 0 for value in [actual, *values.values()]):
            raise ValueError("Nonpositive forecast or target")
        errors = {}
        for method in METHODS:
            error = (
                abs(values[method] - actual)
                if values[method] is not None and actual is not None
                else None
            )
            saved = number(pair[method]["abs_error"])
            if flag(pair[method]["common_scored"]) != common or (
                (saved is None) != (error is None)
                or saved is not None
                and abs(saved - error) > Decimal("1e-10")
            ):
                raise ValueError("Score support or absolute error differs")
            errors[method] = error
        group = model["district_id"], code, horizon
        grouped[group].append(
            dict(
                due=due,
                common=common,
                errors=errors,
                values=values,
                actual=actual,
                issued=flag(model["issued"]),
            )
        )
        if due:
            elapsed.append(
                {k: model[k] for k in KEY}
                | dict(
                    item=model["item"],
                    unit=model["unit"],
                    actual=actual,
                    lightgbm_prediction=values["lightgbm"],
                    persistence_prediction=values["persistence"],
                    lightgbm_abs_error=errors["lightgbm"],
                    persistence_abs_error=errors["persistence"],
                    common_scored=common,
                    contributors=int(model["contributors"]),
                    outcome_status=model["outcome_status"],
                )
            )
    if (
        len(pairs) != summary["planned_tasks_per_method"]
        or len(elapsed) != summary["elapsed_target_tasks_per_method"]
    ):
        raise ValueError("Summary denominators differ from scored tasks")

    def aggregate(groups):
        points = [r for group in groups for r in grouped[group]]
        means = {
            m: [
                sum(r["errors"][m] for r in grouped[g] if r["common"])
                / sum(r["common"] for r in grouped[g])
                for g in groups
                if any(r["common"] for r in grouped[g])
            ]
            for m in METHODS
        }
        maes = {m: sum(means[m]) / len(means[m]) if means[m] else None for m in METHODS}
        common = [r for r in points if r["common"]]
        baseline = maes["persistence"]
        return dict(
            planned=len(points),
            elapsed=sum(r["due"] for r in points),
            pending_targets=sum(not r["due"] for r in points),
            issued=sum(r["issued"] for r in points),
            lightgbm_predicted=sum(r["values"]["lightgbm"] is not None for r in points),
            persistence_predicted=sum(r["values"]["persistence"] is not None for r in points),
            observed_elapsed=sum(r["due"] and r["actual"] is not None for r in points),
            missing_elapsed_targets=sum(r["due"] and r["actual"] is None for r in points),
            common_scored=len(common),
            supported_groups=len(means["lightgbm"]),
            lightgbm_macro_mae=maes["lightgbm"],
            persistence_macro_mae=baseline,
            relative_mae_improvement_pct=(baseline - maes["lightgbm"]) / baseline * 100
            if baseline is not None and baseline > 0
            else None,
            lightgbm_lower_error=sum(
                r["errors"]["lightgbm"] < r["errors"]["persistence"] for r in common
            ),
            persistence_lower_error=sum(
                r["errors"]["lightgbm"] > r["errors"]["persistence"] for r in common
            ),
            equal_error=sum(r["errors"]["lightgbm"] == r["errors"]["persistence"] for r in common),
        )

    overall = aggregate(list(grouped))
    for source in summary["metrics_elapsed_targets"]:
        value = overall[source["method"] + "_macro_mae"]
        expected = number(source["macro_mae_common"])
        if (
            (value is None) != (expected is None)
            or value is not None
            and abs(value - expected) > Decimal("1e-10")
        ):
            raise ValueError("Recomputed macro MAE differs from score summary")
        if source["common_n"] != overall["common_scored"]:
            raise ValueError("Recomputed common support differs from score summary")
    items = [
        dict(
            item_code=code,
            item=labels[code][0],
            unit=labels[code][1],
            **aggregate([g for g in grouped if g[1] == code]),
        )
        for code in sorted(labels)
    ]
    districts = [
        dict(district_id=district, **aggregate([g for g in grouped if g[0] == district]))
        for district in sorted({g[0] for g in grouped})
    ]
    horizons = [
        dict(
            model_horizon=horizon,
            days_ahead_at_issuance=horizon - 1,
            **aggregate([g for g in grouped if g[2] == horizon]),
        )
        for horizon in sorted({g[2] for g in grouped})
    ]
    return dict(
        overall=overall,
        by_item=items,
        by_district=districts,
        by_horizon=horizons,
        elapsed_pairs=elapsed,
    )


def export(score_run, output_root):
    manifest = verify_artifacts(score_run)
    summary = json.loads((score_run / "summary.json").read_text(encoding="utf-8"))
    if summary["forecast_enabled"] is not False:
        raise ValueError("Expected a closed shadow evaluation")
    records = []
    if (score_run / "scores.csv").exists():
        with (score_run / "scores.csv").open(encoding="utf-8", newline="") as stream:
            records = list(csv.DictReader(stream))
    result = summarize(records, summary)
    identity = hashlib.sha256(
        canonical(dict(score_manifest=manifest, implementation=digest(Path(__file__))))
    ).hexdigest()
    output = output_root / identity[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output):
        for key in ("by_item", "by_district", "by_horizon", "elapsed_pairs"):
            if result[key]:
                write_csv(output / (key + ".csv"), result[key])
        write_json(
            output / "summary.json",
            dict(
                score_run=str(score_run),
                score_id=summary["score_id"],
                scored_at_utc=summary["scored_at_utc"],
                observation_cutoff=summary["observation_cutoff"],
                calendar_completed_through=summary["calendar_completed_through"],
                performance_state=summary["performance_state"],
                final_window_elapsed=summary["final_window_elapsed"],
                missing_issuance_days=summary["missing_issuance_days"],
                pending_issuance_days=summary["pending_issuance_days"],
                forecast_enabled=False,
                **result["overall"],
            ),
        )
        complete(
            output,
            identity,
            [p.name for p in output.iterdir() if p.is_file() and p.name != ".writer.lock"],
        )
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--score-run", type=Path, required=True)
    parser.add_argument(
        "--output-root", type=Path, default=Path("data/forecasting/shadow/accuracy")
    )
    args = parser.parse_args()
    print(export(args.score_run, args.output_root))


if __name__ == "__main__":
    main()
