import csv
import json

import pytest

pytest.importorskip("lightgbm", reason="Install the forecasting dependency group")

from test_lightgbm_model import prepared  # noqa: E402,F401

from pipelines.forecast_io import complete, verify_artifacts, write_json  # noqa: E402
from pipelines.forecast_profiles import MOMENTUM_FEATURES, apply_profile, momentum_values  # noqa: E402
from pipelines.lightgbm_model import predict, train  # noqa: E402


def example():
    return dict(
        price_at_origin=12.0,
        lag_1=11.0,
        lag_7=10.0,
        lag_14=None,
        lag_28=13.0,
        mean_7=11.5,
        mean_30=10.5,
        last_price=12.0,
        actual=1000.0,
    )


def test_momentum_changes_and_ratios_use_only_origin_inputs():
    record = example()
    result = momentum_values(record)
    assert result["change_1d"] == 1.0 and result["change_7d"] == 2.0
    assert result["change_14d"] is None and result["change_28d"] == -1.0
    assert result["deviation_mean_7"] == 0.5 and result["deviation_mean_30"] == 1.5
    assert result["relative_change_7d"] == 0.2
    assert result["relative_deviation_mean_30"] == pytest.approx(1.5 / 10.5)
    record["actual"] = -9000.0
    record["target_date"] = "2050-01-01"
    assert momentum_values(record) == result


def test_missing_origin_is_not_filled_from_latest_available_price():
    record = example() | {"price_at_origin": None}
    assert all(v is None for v in momentum_values(record).values())


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan")])
def test_invalid_denominator_stays_unknown(bad):
    record = example() | {"lag_7": bad, "mean_30": bad}
    result = momentum_values(record)
    assert result["change_7d"] is None and result["relative_change_7d"] is None
    assert result["deviation_mean_30"] is None and result["relative_deviation_mean_30"] is None


def test_profile_extends_saved_order_and_preserves_original_schema():
    schema = dict(features=["price_at_origin"], categorical=[], maps={})
    records, new_schema = apply_profile([example()], schema, "momentum_v2")
    assert schema["features"] == ["price_at_origin"]
    assert new_schema["features"] == ["price_at_origin", *MOMENTUM_FEATURES]
    assert records[0]["change_7d"] == 2.0
    with pytest.raises(ValueError, match="Unknown"):
        apply_profile(records, schema, "unknown")
    with pytest.raises(ValueError, match="already applied"):
        apply_profile(records, new_schema, "momentum_v2")


def test_native_momentum_training_reload_and_legacy_model_compatibility(prepared):  # noqa: F811
    data, config, tmp = prepared
    base = train(data, config, tmp / "models", tmp / "tracking")
    baseline_csv = predict(base, data, tmp / "base.csv")
    # Old v1 artifacts have no prepared_schema/profile implementation fields.
    provenance = json.loads((base / "provenance.json").read_text())
    provenance.pop("prepared_schema")
    provenance["implementation"].pop("forecast_profiles.py")
    write_json(base / "provenance.json", provenance)
    manifest = verify_artifacts(data)
    model_manifest = json.loads((base / "manifest.json").read_text())
    complete(base, model_manifest["identity"], list(model_manifest["artifact_sha256"]))
    assert predict(base, data, tmp / "legacy.csv").read_bytes() == baseline_csv.read_bytes()
    settings = json.loads(config.read_text()) | {"feature_profile": "momentum_v2"}
    write_json(config, settings)
    candidate = train(data, config, tmp / "models", tmp / "tracking")
    assert candidate != base
    summary = json.loads((candidate / "summary.json").read_text())
    schema = json.loads((candidate / "schema.json").read_text())
    assert summary["feature_count"] == 31 and summary["feature_profile"] == "momentum_v2"
    assert schema["features"][-8:] == MOMENTUM_FEATURES
    output = predict(candidate, data, tmp / "candidate.csv")
    with output.open(newline="") as f:
        values = list(csv.DictReader(f))
    assert len(values) == 7 and all(r["public_forecast"] == "False" for r in values)
    assert verify_artifacts(data) == manifest
    provenance = json.loads((candidate / "provenance.json").read_text())
    provenance["implementation"]["forecast_profiles.py"] = "changed"
    write_json(candidate / "provenance.json", provenance)
    model_manifest = json.loads((candidate / "manifest.json").read_text())
    complete(candidate, model_manifest["identity"], list(model_manifest["artifact_sha256"]))
    with pytest.raises(ValueError, match="profile implementation"):
        predict(candidate, data, tmp / "bad.csv")
