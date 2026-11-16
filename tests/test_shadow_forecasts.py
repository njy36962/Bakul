import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import duckdb
import pytest

pytest.importorskip("lightgbm", reason="Install the forecasting dependency group")

from test_lightgbm_model import prepared  # noqa: E402,F401

from pipelines import shadow_forecasts as shadow  # noqa: E402
from pipelines.download import digest  # noqa: E402
from pipelines.forecast_io import write_json  # noqa: E402
from pipelines.lightgbm_model import train  # noqa: E402
from pipelines.shadow_context import labels  # noqa: E402


@pytest.fixture
def shadow_setup(prepared, monkeypatch):  # noqa: F811
    data, model_config, tmp = prepared
    model = train(data, model_config, tmp / "models", tmp / "tracking")
    reviews = tmp / "reviews.csv"
    reviews.write_text(
        "snapshot_sha256,date,premise_code,item_code,price,decision,reason,reviewed_by,reviewed_on\n"
    )
    config = dict(
        version=1,
        name="test",
        timezone="Asia/Kuala_Lumpur",
        first_issuance_date="2026-11-01",
        target_start="2026-11-02",
        target_end="2026-11-29",
        issue_time_local="13:30",
        scoring_grace_days=7,
        model_horizons=[2, 3, 4, 5, 6, 7],
        model_run=str(model),
        model_run_id=json.loads((model / "summary.json").read_text())["run_id"],
        model_manifest_sha256=digest(model / "manifest.json"),
        pilot_path=str(tmp / "pilot.yaml"),
        pilot_sha256=digest(tmp / "pilot.yaml"),
        review_path=str(reviews),
        review_sha256=digest(reviews),
        reference_bundle=str(tmp / "inputs.json"),
        reference_bundle_sha256=digest(tmp / "inputs.json"),
        history_start_month="2026-08",
        public_forecasting_enabled=False,
    )
    cfg = tmp / "campaign.json"
    write_json(cfg, config)
    clock = [datetime(2026, 11, 1, 10, tzinfo=UTC)]
    monkeypatch.setattr(shadow, "_now", lambda: clock[0])
    return cfg, tmp / "inputs.json", tmp / "shadow", clock


def test_issue_is_prospective_immutable_and_pending_has_no_zero_error(shadow_setup):
    cfg, inputs, root, clock = shadow_setup
    archive = shadow.issue(cfg, inputs, root)
    rows = shadow.read_csv(archive / "forecasts.csv")
    assert len(rows) == 6 and {int(r["horizon"]) for r in rows} == {2, 3, 4, 5, 6, 7}
    assert all(
        datetime.fromisoformat(r["generated_at_utc"])
        < datetime.fromisoformat(r["target_starts_at_utc"])
        for r in rows
    )
    before = (archive / "forecasts.csv").read_bytes()
    clock[0] = clock[0] + timedelta(hours=1)
    assert shadow.issue(cfg, inputs, root) == archive
    assert (archive / "forecasts.csv").read_bytes() == before
    report = shadow.score(cfg, inputs, root)
    summary = shadow.read_json(report / "summary.json")
    assert summary["planned_tasks_per_method"] == 6
    assert summary["elapsed_target_tasks_per_method"] == 0
    assert summary["performance_state"] == "awaiting_completed_targets"
    assert all(r["macro_mae_common"] is None for r in summary["metrics_all_planned"])
    assert all(r["predicted"] == 6 and r["scored"] == 0 for r in summary["metrics_all_planned"])


def test_cross_midnight_never_publishes_a_late_archive(shadow_setup, monkeypatch):
    cfg, inputs, root, clock = shadow_setup
    original = shadow.shadow_context.latest_inputs

    def crossed(*args):
        result = original(*args)
        clock[0] = datetime(2026, 11, 1, 16, 1, tzinfo=UTC)
        return result

    monkeypatch.setattr(shadow.shadow_context, "latest_inputs", crossed)
    with pytest.raises(ValueError, match="crossed issuance date"):
        shadow.issue(cfg, inputs, root)
    assert not list(root.glob("*/issued/2026-11-01"))
    attempts = list(root.glob("*/attempts/*.json"))
    assert attempts and shadow.read_json(attempts[0])["status"] == "failed"


def test_score_counts_missed_days_and_scores_only_elapsed_outcomes(shadow_setup):
    cfg, inputs, root, clock = shadow_setup
    archive = shadow.issue(cfg, inputs, root)
    config = shadow.read_json(inputs)
    path = inputs.parent / "november.parquet"
    with duckdb.connect(config={"threads": 2}) as c:
        c.execute("""CREATE TABLE p AS SELECT d::DATE date,s::BIGINT premise_code,
            1::BIGINT item_code,11.0::DOUBLE price FROM
            (VALUES ('2026-11-01'),('2026-11-02')) t(d) CROSS JOIN generate_series(1,3) x(s)""")
        c.execute("COPY p TO ? (FORMAT PARQUET)", [str(path)])
    config["sources"].append(
        dict(
            dataset="pricecatcher",
            month="2026-11",
            path=str(path),
            sha256=digest(path),
            bytes=path.stat().st_size,
        )
    )
    config.update(as_of="2026-11-03", end_month="2026-11")
    new_input = inputs.parent / "new-input.json"
    write_json(new_input, config)
    clock[0] = datetime(2026, 11, 3, 10, tzinfo=UTC)
    before = digest(archive / "forecasts.csv")
    report = shadow.score(cfg, new_input, root)
    summary = shadow.read_json(report / "summary.json")
    assert summary["planned_tasks_per_method"] == 12
    assert summary["missing_issuance_days"] == ["2026-11-02"]
    assert summary["pending_issuance_days"] == ["2026-11-03"]
    assert summary["observed_panel_targets"] == 1
    assert summary["elapsed_target_tasks_per_method"] == 1
    assert all(r["predicted"] == 6 and r["scored"] == 1 for r in summary["metrics_all_planned"])
    assert digest(archive / "forecasts.csv") == before
    assert shadow.score(cfg, new_input, root) == report
    clock[0] += timedelta(days=1)
    later = shadow.score(cfg, new_input, root)
    assert later != report
    assert "outcome_snapshot_stale" in {
        r["outcome_status"] for r in shadow.read_csv(later / "scores.csv")
    }
    assert digest(archive / "forecasts.csv") == before


def context():
    return dict(
        origin="2026-11-01",
        rules=dict(
            minimum_comparable_premises=3, calendar_coverage_required_for_forecast_panel=0.8
        ),
        references=[dict(item_code=1, national_median=10.0)],
        reviews=[],
        members=[dict(district_id="test", item_code=1, premise_code=p) for p in range(1, 5)],
        priors=[dict(premise_code=p, item_code=1, price=10.0) for p in range(1, 5)],
        items=[
            dict(item_code=1, item="Chicken", unit="1kg", item_group="Fresh", item_category="AYAM")
        ],
        stores=[
            dict(
                premise_code=p,
                premise="Shop",
                address="Street",
                premise_type="Supermarket",
                state="Johor",
                district="Johor Bahru",
            )
            for p in range(1, 5)
        ],
    )


def test_outcome_uses_frozen_members_and_retains_half_sen():
    frozen = context()
    items = {r["item_code"]: r for r in frozen["items"]}
    stores = {r["premise_code"]: r.copy() for r in frozen["stores"]}
    observations = [
        dict(
            date=date(2026, 11, 2),
            premise_code=p,
            item_code=1,
            price=value,
            snapshot_sha256="future",
        )
        for p, value in enumerate([8.0, 8.94, 8.95, 10.0, 0.5], 1)
    ]
    result = labels(frozen, observations, items, stores, date(2026, 11, 2))
    assert str(result[date(2026, 11, 2), "test", 1][1]) == "8.945"
    # A new cheap fifth store cannot replace a missing or changed original member.
    missing = [r for r in observations if r["premise_code"] != 4]
    assert (
        labels(frozen, missing, items, stores, date(2026, 11, 2))[date(2026, 11, 2), "test", 1][1]
        is None
    )
    stores[4]["address"] = "Changed identity"
    assert (
        labels(frozen, observations, items, stores, date(2026, 11, 2))[
            date(2026, 11, 2), "test", 1
        ][1]
        is None
    )


def test_outcome_later_prices_do_not_change_earlier_label():
    frozen = context()
    items = {r["item_code"]: r for r in frozen["items"]}
    stores = {r["premise_code"]: r for r in frozen["stores"]}
    observations = [
        dict(date=date(2026, 11, 2), premise_code=p, item_code=1, price=10.0, snapshot_sha256="a")
        for p in range(1, 5)
    ]
    before = labels(frozen, observations, items, stores, date(2026, 11, 2))
    observations += [
        dict(date=date(2026, 11, 3), premise_code=p, item_code=1, price=1000.0, snapshot_sha256="b")
        for p in range(1, 5)
    ]
    after = labels(frozen, observations, items, stores, date(2026, 11, 3))
    assert after[date(2026, 11, 2), "test", 1] == before[date(2026, 11, 2), "test", 1]


def test_frozen_campaign_edit_and_archive_tampering_are_refused(shadow_setup):
    cfg, inputs, root, _ = shadow_setup
    archive = shadow.issue(cfg, inputs, root)
    (archive / "forecasts.csv").write_text("tampered")
    with pytest.raises(ValueError, match="integrity"):
        shadow.score(cfg, inputs, root)
    config = shadow.read_json(cfg)
    Path(config["review_path"]).write_text("changed")
    with pytest.raises(ValueError, match="Frozen campaign input"):
        shadow.issue(cfg, inputs, root)


@pytest.mark.parametrize(
    "message,published",
    [
        ("Historical inputs were revised; train a new model before prediction", True),
        ("Unexpected calculation failure", False),
    ],
)
def test_only_known_model_compatibility_failures_become_abstentions(
    shadow_setup, monkeypatch, message, published
):
    cfg, inputs, root, _ = shadow_setup

    def incompatible(*_args):
        raise ValueError(message)

    monkeypatch.setattr(shadow, "predict", incompatible)
    if not published:
        with pytest.raises(ValueError, match="Unexpected"):
            shadow.issue(cfg, inputs, root)
        assert not list(root.glob("*/issued/2026-11-01"))
    else:
        archive = shadow.issue(cfg, inputs, root)
        rows = shadow.read_csv(archive / "forecasts.csv")
        assert all(not r["lightgbm_prediction"] and r["persistence_prediction"] for r in rows)
        assert {r["lightgbm_status"] for r in rows} == {"model_input_incompatible"}
