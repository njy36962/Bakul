import hashlib
import json
from datetime import date
from decimal import Decimal

import pytest
import yaml
from fastapi.testclient import TestClient
from pydantic import ValidationError

from pipelines.baselines import write_csv
from pipelines.download import digest
from pipelines.forecast_io import complete, write_json
from pipelines.ingest import canonical
from pipelines.publish_model_performance import latest_score, prepare, publish
from services.api.app import create_app
from services.api.model_performance import (
    MAX_BYTES,
    Group,
    PerformanceSettings,
    PreparedReport,
    Snapshot,
    aggregate,
    report_digest,
)


def group(**updates):
    return Group.model_validate(
        dict(
            district_id="pilot",
            state="Johor",
            district="Johor Bahru",
            item_code=1,
            item="Chicken",
            unit="1kg",
            model_horizon=2,
            planned=4,
            elapsed=3,
            pending_targets=1,
            issued=4,
            lightgbm_predicted=4,
            persistence_predicted=4,
            observed_elapsed=2,
            missing_elapsed_targets=1,
            common_scored=2,
            lightgbm_mae="2",
            persistence_mae="1",
            mase_common_n=1,
            lightgbm_mase="0.2",
            persistence_mase="0.1",
        )
        | updates
    )


def snapshot(groups=None, **updates):
    report = PreparedReport.model_validate(
        dict(
            score_id="a" * 64,
            campaign_id="b" * 64,
            model_run_id="c" * 64,
            scored_at="2026-11-18T01:00:00Z",
            observation_cutoff="2026-11-17",
            calendar_completed_through="2026-11-17",
            target_start="2026-11-17",
            target_end="2026-12-14",
            performance_state="collecting",
            final_window_elapsed=False,
            forecast_enabled=False,
            recommended_method="persistence",
            promotion_status="not_approved",
            minimum_relative_mae_improvement="0.05",
            series_kind="fixed_store_panel_median",
            aggregation="macro_item_district_horizon_common",
            missing_issuance_days=[],
            pending_issuance_days=[],
            groups=groups or [group()],
        )
        | updates
    )
    return Snapshot(report_id=report_digest(report), report=report)


class NoDatabase:
    def connect(self):
        raise AssertionError("Performance must not open PostgreSQL")


def client(path):
    return TestClient(
        create_app(
            engine=NoDatabase(),
            today=lambda: date(2026, 11, 18),
            performance_settings=PerformanceSettings(model_performance_path=path),
        )
    )


def test_macro_is_equal_group_weighted_with_exact_filters_and_no_private_prices(tmp_path):
    path = tmp_path / "active.json"
    publish(
        snapshot(
            [
                group(),
                group(
                    item_code=2,
                    item="Rice",
                    unit="5kg",
                    common_scored=1,
                    lightgbm_mae="8",
                    persistence_mae="3",
                    mase_common_n=0,
                    lightgbm_mase=None,
                    persistence_mase=None,
                ),
            ]
        ),
        path,
    )
    response = client(path).get("/api/v1/model-performance")
    assert response.status_code == 200 and response.headers["Cache-Control"] == "no-store"
    report = response.json()["report"]
    assert report["overall"]["lightgbm_macro_mae"] == "5"  # Not task-weighted 4.
    assert report["overall"]["persistence_macro_mae"] == "2"
    assert report["overall"]["relative_mae_improvement_pct"] == "-150.0"
    assert report["overall"]["mase_common_n"] == 1
    assert report["overall"]["mase_supported_groups"] == 1
    assert report["by_horizon"][0]["days_ahead_at_issuance"] == 1
    for forbidden in ("prediction", "actual", "premise_code", "source_path", "groups"):
        assert f'"{forbidden}"' not in response.text
    filtered = client(path).get("/api/v1/model-performance?item_code=2&district=pilot").json()
    assert filtered["report"]["overall"]["lightgbm_macro_mae"] == "8"
    assert filtered["report"]["scope"] == {"item_code": 2, "district_id": "pilot"}
    assert filtered["report"]["by_item"][0]["unit"] == "5kg"
    assert filtered["forecast_enabled"] is False


def test_unsupported_metrics_and_zero_baseline_stay_null():
    pending = group(
        elapsed=0,
        pending_targets=4,
        observed_elapsed=0,
        missing_elapsed_targets=0,
        common_scored=0,
        mase_common_n=0,
        lightgbm_mae=None,
        persistence_mae=None,
        lightgbm_mase=None,
        persistence_mase=None,
    )
    assert aggregate([pending])["lightgbm_macro_mae"] is None
    assert aggregate([pending])["relative_mae_improvement_pct"] is None
    assert aggregate([group(persistence_mae="0")])["relative_mae_improvement_pct"] is None


@pytest.mark.parametrize(
    "change",
    [
        {"planned": 5},
        {"common_scored": 4},
        {"issued": 2},
        {"mase_common_n": 3},
        {"lightgbm_mae": None},
        {"lightgbm_mae": "NaN"},
        {"persistence_mae": "-1"},
        {"planned": True},
        {"prediction": "123"},
    ],
)
def test_inconsistent_support_or_private_fields_are_rejected(change):
    with pytest.raises(ValidationError):
        group(**change)


def test_identity_conflicts_and_naive_dates_rejected():
    for groups in ([group(), group()], [group(), group(model_horizon=3, unit="500g")]):
        with pytest.raises(ValidationError):
            snapshot(groups)
    with pytest.raises(ValidationError):
        snapshot(scored_at="2026-11-18T01:00:00")


def test_missing_publication_and_query_validation(tmp_path):
    path = tmp_path / "missing.json"
    response = client(path).get("/api/v1/model-performance")
    assert response.status_code == 200 and response.json()["reason"] == "not_published"
    publish(snapshot(), path)
    for query in ("file=secret", "item_code=1&item_code=2", "district=x&district=y", "item_code=0"):
        assert client(path).get("/api/v1/model-performance?" + query).status_code == 422
    for query in ("item_code=999", "district=unknown"):
        assert client(path).get("/api/v1/model-performance?" + query).status_code == 404


@pytest.mark.parametrize("damage", ["hash", "private", "future", "oversized", "json"])
def test_bad_snapshot_fails_closed_without_paths(tmp_path, damage):
    path = tmp_path / "private-path.json"
    value = snapshot().model_dump(mode="json")
    if damage == "hash":
        value["report"]["groups"][0]["lightgbm_mae"] = "999"
    elif damage == "private":
        value["report"]["groups"][0]["prediction"] = "123"
    elif damage == "future":
        value = snapshot(
            scored_at="2026-11-19T01:00:00Z", calendar_completed_through="2026-11-18"
        ).model_dump(mode="json")
    path.write_text(
        "x" * (MAX_BYTES + 1)
        if damage == "oversized"
        else "broken"
        if damage == "json"
        else json.dumps(value),
        encoding="utf-8",
    )
    response = client(path).get("/api/v1/model-performance")
    assert response.status_code == 503 and "private-path" not in response.text
    assert response.headers["Cache-Control"] == "no-store"


def test_atomic_idempotent_publication_retains_old_active_on_failure(tmp_path, monkeypatch):
    from pipelines import publish_model_performance as publisher

    path = tmp_path / "active.json"
    first = snapshot()
    assert publish(first, path) == publish(first, path)
    original = path.read_bytes()
    assert len(list((tmp_path / "model-performance").glob("*.json"))) == 1

    def fail_replace(*_args):
        raise OSError("simulated disk failure")

    monkeypatch.setattr(publisher.os, "replace", fail_replace)
    with pytest.raises(OSError):
        publish(snapshot(score_id="d" * 64), path)
    assert path.read_bytes() == original
    assert not list(tmp_path.glob("*.tmp"))
    with pytest.raises(ValueError, match="newer"):
        publish(
            snapshot(
                scored_at="2026-11-18T00:00:00Z",
            ),
            path,
        )


def sealed_score(tmp_path):
    model = tmp_path / "model"
    model.mkdir()
    write_json(
        model / "provenance.json",
        dict(
            protocol=dict(
                validation_gate=dict(
                    minimum_relative_macro_mae_improvement=0.05,
                )
            )
        ),
    )
    complete(model, "c" * 64, ["provenance.json"])
    pilot = tmp_path / "pilot.yaml"
    pilot.write_text(
        yaml.safe_dump(
            dict(
                version=1,
                districts=[dict(id="pilot", state="Johor", district="Johor Bahru")],
                items=[dict(item_code=1, item="Chicken", unit="1kg", item_category="AYAM")],
                rules={},
            )
        ),
        encoding="utf-8",
    )
    config = dict(
        pilot_path=str(pilot),
        pilot_sha256=digest(pilot),
        model_run_id="c" * 64,
        model_run=str(model),
        model_manifest_sha256=digest(model / "manifest.json"),
        model_horizons=[2],
        public_forecasting_enabled=False,
        target_start="2026-11-17",
        target_end="2026-12-14",
    )
    campaign_id = hashlib.sha256(canonical(config)).hexdigest()
    score = tmp_path / campaign_id[:20] / "scores" / "example"
    score.mkdir(parents=True)
    records = []
    for method, prediction, error in [("lightgbm", "12", "2"), ("persistence", "11", "1")]:
        records.append(
            dict(
                issuance_date="2026-11-16",
                origin="2026-11-15",
                target_date="2026-11-17",
                district_id="pilot",
                item_code="1",
                horizon="2",
                item="Chicken",
                unit="1kg",
                phase="prospective",
                method=method,
                prediction=prediction,
                actual="10",
                abs_error=error,
                mase=error,
                common_scored="True",
                elapsed_target="True",
                issued="True",
                contributors="3",
                outcome_status="observed",
            )
        )
    write_csv(score / "scores.csv", records)
    write_json(
        score / "summary.json",
        dict(
            campaign_id=campaign_id,
            score_id="a" * 64,
            forecast_enabled=False,
            scored_at_utc="2026-11-18T01:00:00Z",
            observation_cutoff="2026-11-17",
            calendar_completed_through="2026-11-17",
            planned_tasks_per_method=1,
            elapsed_target_tasks_per_method=1,
            metrics_elapsed_targets=[],
            performance_state="collecting",
            final_window_elapsed=False,
            missing_issuance_days=[],
            pending_issuance_days=[],
        ),
    )
    write_json(score / "provenance.json", dict(campaign=config))
    complete(score, "a" * 64, ["scores.csv", "summary.json", "provenance.json"])
    return score, config


def test_real_sealed_projection_validation_and_latest_selection(tmp_path):
    score, config = sealed_score(tmp_path)
    projection = prepare(score, config, today=date(2026, 11, 18))
    assert aggregate(projection.report.groups)["lightgbm_macro_mae"] == Decimal(2)
    assert latest_score(config, tmp_path) == score
    assert "prediction" not in projection.model_dump_json()
    # Integrity validation precedes any active publication.
    (score / "scores.csv").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="integrity"):
        prepare(score, config)


def test_publisher_rejects_resealed_unknown_item_unit_or_future_label(tmp_path):
    score, config = sealed_score(tmp_path)
    original = (score / "scores.csv").read_text(encoding="utf-8")
    for changed in (
        original.replace("Chicken", "Other"),
        original.replace("1kg", "500g"),
        original.replace("2026-11-17", "2026-11-19"),
    ):
        (score / "scores.csv").write_text(changed, encoding="utf-8")
        complete(score, "a" * 64, ["scores.csv", "summary.json", "provenance.json"])
        with pytest.raises(ValueError):
            prepare(score, config, today=date(2026, 11, 18))
