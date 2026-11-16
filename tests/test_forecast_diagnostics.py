import csv
import json

import pytest

pytest.importorskip("psutil", reason="Install the forecasting dependency group")

from pipelines.baselines import write_csv  # noqa: E402
from pipelines.forecast_diagnostics import diagnose  # noqa: E402
from pipelines.forecast_io import complete, write_json  # noqa: E402


def sample(tmp_path, fault=None):
    model = tmp_path / "model"
    model.mkdir()
    records = []
    for h, actual, estimate in [(1, 3.0, 3.01), (2, 4.0, 3.8)]:
        for method, pred in [("lightgbm", estimate), ("persistence", 3.0)]:
            records.append(
                dict(
                    phase="validation",
                    fold=1,
                    origin="2026-11-01",
                    target_date=f"2026-11-{h + 1:02}",
                    district_id="test",
                    item_code=1,
                    horizon=h,
                    panel_id="panel",
                    unit="1kg",
                    method=method,
                    prediction=pred,
                    actual=actual,
                )
            )
    if fault == "duplicate":
        records.append(records[0].copy())
    elif fault == "missing":
        records.pop()
    elif fault == "label":
        records[1]["actual"] = 3.1
    write_csv(model / "validation_predictions.csv", records)
    write_json(model / "schema.json", dict(items={"1": dict(item="Chicken", unit="1kg")}))
    complete(model, "sample-model", ["validation_predictions.csv", "schema.json"])
    return model


def test_diagnostics_measure_same_tasks_and_outcome_slices(tmp_path):
    model = sample(tmp_path)
    output = diagnose(model, tmp_path / "diagnostics")
    summary = json.loads((output / "summary.json").read_text())
    assert summary["planned_tasks"] == 2 and summary["unchanged_targets"] == 1
    assert summary["model_micro_mae"] == pytest.approx(0.105)
    assert summary["baseline_micro_mae"] == 0.5
    with (output / "by_horizon.csv").open(newline="") as f:
        horizons = list(csv.DictReader(f))
    assert float(horizons[0]["model_macro_mae"]) == pytest.approx(0.01)
    assert float(horizons[1]["baseline_macro_mae"]) == 1.0
    assert diagnose(model, tmp_path / "diagnostics") == output


@pytest.mark.parametrize(
    "fault,match",
    [
        ("duplicate", "Duplicate"),
        ("missing", "both methods"),
        ("label", "different evaluation labels"),
    ],
)
def test_diagnostics_refuse_unpaired_or_conflicting_tasks(tmp_path, fault, match):
    with pytest.raises(ValueError, match=match):
        diagnose(sample(tmp_path, fault), tmp_path / "diagnostics")
