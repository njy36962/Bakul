from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal

import pytest

from pipelines.baselines import write_csv
from pipelines.download import digest
from pipelines.forecast_io import complete, write_json
from pipelines.shadow_accuracy import export, summarize


def pair(code=1, target="2026-11-17", actual="10", model="11", baseline="10"):
    target_day = date.fromisoformat(target)
    common = actual is not None and model is not None and baseline is not None
    due = target <= "2026-11-18"
    result = []
    for method, prediction in [("lightgbm", model), ("persistence", baseline)]:
        error = (
            abs(Decimal(prediction) - Decimal(actual))
            if prediction is not None and actual is not None
            else None
        )
        result.append(
            dict(
                issuance_date=str(target_day - timedelta(days=1)),
                origin=str(target_day - timedelta(days=2)),
                target_date=target,
                district_id="pilot",
                item_code=str(code),
                horizon="2",
                item=f"Item {code}",
                unit="1kg",
                phase="prospective",
                method=method,
                actual=actual or "",
                prediction=prediction or "",
                abs_error=str(error) if error is not None else "",
                elapsed_target=str(due),
                common_scored=str(common),
                issued="True",
                contributors="3",
                outcome_status="pending_target"
                if not due
                else "observed"
                if actual is not None
                else "missing_or_quarantined_target",
            )
        )
    return result


def metadata(planned, elapsed):
    return dict(
        planned_tasks_per_method=planned,
        elapsed_target_tasks_per_method=elapsed,
        calendar_completed_through="2026-11-18",
        observation_cutoff="2026-11-18",
        metrics_elapsed_targets=[],
        forecast_enabled=False,
        score_id="test-score",
        scored_at_utc="2026-11-18T17:00:00+00:00",
        performance_state="collecting",
        final_window_elapsed=False,
        missing_issuance_days=[],
        pending_issuance_days=[],
    )


def test_macro_uses_equal_series_groups_and_future_targets_stay_pending():
    records = (
        pair()
        + pair(target="2026-11-18", model="13")
        + pair(code=2, model="18", baseline="14")
        + pair(target="2026-11-19", actual=None)
    )
    summary = metadata(4, 3)
    summary["metrics_elapsed_targets"] = [
        dict(method="lightgbm", macro_mae_common=5, common_n=3),
        dict(method="persistence", macro_mae_common=2, common_n=3),
    ]
    report = summarize(records, summary)
    overall = report["overall"]
    assert overall["lightgbm_macro_mae"] == 5  # micro MAE would be 4
    assert overall["persistence_macro_mae"] == 2
    assert overall["relative_mae_improvement_pct"] == -150
    assert overall["common_scored"] == 3 and overall["pending_targets"] == 1
    assert len(report["elapsed_pairs"]) == 3
    assert all(r["target_date"] < "2026-11-19" for r in report["elapsed_pairs"])
    assert report["by_horizon"][0]["days_ahead_at_issuance"] == 1
    assert len(report["by_item"]) == 2


def test_missing_prediction_and_target_remain_unknown_and_zero_baseline_is_not_divided():
    missing = summarize(pair(actual=None) + pair(code=2, model=None), metadata(2, 2))
    assert missing["overall"]["lightgbm_macro_mae"] is None
    assert missing["overall"]["missing_elapsed_targets"] == 1
    assert missing["overall"]["observed_elapsed"] == 1
    assert missing["overall"]["lightgbm_predicted"] == 1
    assert missing["overall"]["persistence_predicted"] == 2
    exact = summarize(pair(model="10"), metadata(1, 1))["overall"]
    assert exact["persistence_macro_mae"] == 0 and exact["equal_error"] == 1
    assert exact["relative_mae_improvement_pct"] is None
    assert summarize([], metadata(0, 0))["overall"]["lightgbm_macro_mae"] is None


@pytest.mark.parametrize(
    "failure", ["duplicate", "missing_method", "actual", "unit", "error", "future", "summary"]
)
def test_invalid_pairs_cannot_produce_an_accuracy_claim(failure):
    records = pair()
    summary = metadata(1, 1)
    if failure == "duplicate":
        records += [deepcopy(records[0])]
    elif failure == "missing_method":
        records.pop()
    elif failure == "actual":
        records[1]["actual"] = "12"
    elif failure == "unit":
        records[1]["unit"] = "500g"
    elif failure == "error":
        records[0]["abs_error"] = "999"
    elif failure == "future":
        records = pair(target="2026-11-19")
        summary = metadata(1, 0)
    else:
        summary["planned_tasks_per_method"] = 2
    with pytest.raises(ValueError):
        summarize(records, summary)


def test_export_is_immutable_idempotent_and_checks_source_artifacts(tmp_path):
    source = tmp_path / "scores"
    source.mkdir()
    write_csv(source / "scores.csv", pair())
    write_json(source / "summary.json", metadata(1, 1))
    complete(source, "score-version", ["scores.csv", "summary.json"])
    output = export(source, tmp_path / "reports")
    before = {p.name: digest(p) for p in output.iterdir()}
    assert export(source, tmp_path / "reports") == output
    assert {p.name: digest(p) for p in output.iterdir()} == before
    with (source / "scores.csv").open("a") as stream:
        stream.write("corrupted\n")
    with pytest.raises(ValueError, match="integrity"):
        export(source, tmp_path / "reports")
