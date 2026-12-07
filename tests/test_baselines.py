import json
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import duckdb
import pytest
import yaml

from bakul_bijak.config import Pilot
from pipelines.baseline_panels import build_origin, index_history, predictions
from pipelines.baselines import metrics, origins, run, select_method, write_csv
from pipelines.download import digest


def pilot(days=90):
    config = yaml.safe_load(Path("configs/pilot.yaml").read_text(encoding="utf-8"))
    config["items"] = [dict(item_code=1, item="Chicken", unit="1kg", item_category="AYAM")]
    config["districts"] = [dict(id="test", state="Johor", district="Johor Bahru")]
    config["rules"]["forecast_panel_history_days"] = days
    return Pilot.model_validate(config)


def connection(records, reviews=()):
    c = duckdb.connect(config={"threads": 2})
    c.execute("""
        CREATE TABLE pilot_history(date DATE,premise_code BIGINT,item_code BIGINT,price DOUBLE,
            snapshot_sha256 VARCHAR,district_id VARCHAR);
        CREATE TABLE pairs(district_id VARCHAR,state VARCHAR,district VARCHAR,
            item_code BIGINT,item VARCHAR,unit VARCHAR);
        INSERT INTO pairs VALUES ('test','Johor','Johor Bahru',1,'Chicken','1kg');
    """)
    c.executemany("INSERT INTO pilot_history VALUES (?,?,1,?,'snapshot','test')", records)
    c.execute("CREATE TABLE national_history AS SELECT * EXCLUDE(district_id) FROM pilot_history")
    index_history(c, reviews)
    return c


def records(*, missing=None, future=12.0, origin=date(2026, 4, 1)):
    result = []
    for offset in range(-89, 8):
        d = origin + timedelta(days=offset)
        for p in (1, 2, 3):
            if not missing or not missing(d, p):
                result.append((d, p, future if offset > 0 else 10 + (d.toordinal() % 7) / 10))
    return result


def test_origin_split_purges_cross_boundary_horizons():
    assert origins(date(2026, 10, 19), date(2026, 11, 15)) == [
        date(2026, 10, 18) + timedelta(days=n) for n in range(22)
    ]
    assert max(
        t + timedelta(days=7) for t in origins(date(2026, 7, 27), date(2026, 10, 18))
    ) < date(2026, 10, 19)
    with pytest.raises(ValueError):
        origins(date(2026, 1, 1), date(2026, 1, 5))


def test_future_values_and_future_only_stores_cannot_change_predictions_or_members():
    origin = date(2026, 4, 1)
    outputs = []
    for future in (12.0, 1000.0):
        data = records(future=future) + [(origin + timedelta(days=n), 4, 2.0) for n in range(1, 8)]
        with connection(data) as c:
            points, members, _ = build_origin(c, origin, pilot())
            result = predictions(points, pilot(), "test")
            outputs.append(
                [
                    (
                        r["method"],
                        r["horizon"],
                        r["prediction"],
                        r["panel_id"],
                        r["denominator"],
                        r["last_date"],
                    )
                    for r in result
                ]
            )
            assert {r["premise_code"] for r in members} == {1, 2, 3}
            assert c.execute("SELECT national_median FROM reference").fetchone()[0] < 11
    assert outputs[0] == outputs[1]


def test_seasonal_is_exact_calendar_lag_and_missing_lag_does_not_fill():
    origin = date(2026, 4, 1)
    missing_day = origin - timedelta(days=6)
    with connection(records(missing=lambda d, p: d == missing_day)) as c:
        points, _, _ = build_origin(c, origin, pilot())
        result = predictions(points, pilot(), "test")
    seasonal = [r for r in result if r["method"] == "seasonal_naive_7"]
    assert seasonal[0]["prediction"] is None
    assert seasonal[0]["status"] == "missing_seasonal_target"
    assert seasonal[1]["prediction"] == Decimal(
        str(10 + ((origin - timedelta(days=5)).toordinal() % 7) / 10)
    )
    assert all(r["seasonal_date"] <= origin for r in result)
    assert all(r["prediction"] is not None for r in result if r["method"] == "persistence")


@pytest.mark.parametrize("gap,status", [(3, "stale_training_target"), (0, "available")])
def test_issuance_date_controls_freshness(gap, status):
    origin = date(2026, 4, 1)
    with connection(records(missing=lambda d, p: origin - timedelta(days=gap) < d <= origin)) as c:
        points, _, _ = build_origin(c, origin, pilot())
        result = predictions(points, pilot(), "test")
    assert result[0]["status"] == status


def test_zero_scale_keeps_mae_but_mase_is_unavailable(tmp_path):
    data = [(d, p, 10.0) for d, p, _ in records()]
    with connection(data) as c:
        points, _, _ = build_origin(c, date(2026, 4, 1), pilot())
        result = predictions(points, pilot(), "test")
        assert all(r["abs_error"] == 0 and r["mase"] is None for r in result)
        path = tmp_path / "predictions.csv"
        write_csv(path, result)
        score = metrics(c, path)["overall"]
    assert all(r["macro_mae_common"] == 0 and r["mase_n"] == 0 for r in score)


def test_sparse_panels_report_all_tasks_without_invented_targets(tmp_path):
    with connection(records(missing=lambda d, p: d.day % 3 == 0)) as c:
        points, members, _ = build_origin(c, date(2026, 4, 1), pilot())
        assert not members
        result = predictions(points, pilot(), "test")
        assert len(result) == 14
        assert all(r["prediction"] is None and r["actual"] is None for r in result)
        path = tmp_path / "empty.csv"
        write_csv(path, result)
        scores = metrics(c, path)["overall"]
    assert all(r["planned"] == 7 and r["macro_mae_common"] is None for r in scores)


def test_review_information_after_origin_does_not_rewrite_training():
    origin = date(2026, 4, 1)
    data = records()
    review = dict(
        snapshot_sha256="snapshot",
        date=origin.isoformat(),
        premise_code=1,
        item_code=1,
        price=str(next(v for d, p, v in data if d == origin and p == 1)),
        decision="quarantine",
        reviewed_on=(origin + timedelta(days=1)).isoformat(),
    )
    with connection(data, [review]) as c:
        points, _, _ = build_origin(c, origin, pilot())
        assert points[0]["last_date"] == origin
        assert (
            c.execute(
                "SELECT count(*) FROM screened WHERE quarantine_reason IS NOT NULL AND date<=?",
                [origin],
            ).fetchone()[0]
            == 0
        )


@pytest.mark.parametrize("extra", [[], [(date(2026, 4, 1), 4, 10.2)]])
def test_weighted_reference_matches_raw_past_median(extra):
    with connection(records() + extra) as c:
        build_origin(c, date(2026, 4, 1), pilot())
        reference = c.execute("SELECT national_median FROM reference").fetchone()[0]
        expected = c.execute(
            "SELECT median(price) FROM national_history WHERE date<='2026-04-01'"
        ).fetchone()[0]
        assert reference == expected


def test_missing_future_target_is_not_imputed_or_scored():
    origin = date(2026, 4, 1)
    with connection(records(missing=lambda d, p: d == origin + timedelta(days=2) and p == 3)) as c:
        points, _, _ = build_origin(c, origin, pilot())
        result = predictions(points, pilot(), "test")
    day_two = [r for r in result if r["horizon"] == 2]
    assert all(
        r["prediction"] is not None
        and r["actual"] is None
        and r["abs_error"] is None
        and not r["common_scored"]
        for r in day_two
    )
    assert all(r["target_contributors"] == 2 for r in day_two)


def test_even_store_median_preserves_half_sen_before_aggregation():
    origin = date(2026, 4, 1)
    data = [
        (origin + timedelta(days=n), store, price)
        for n in range(-89, 8)
        for store, price in enumerate([8.0, 8.94, 8.95, 10.0], 1)
    ]
    with connection(data) as c:
        points, _, _ = build_origin(c, origin, pilot())
        result = predictions(points, pilot(), "test")
    assert all(
        r["actual"] == Decimal("8.945") and r["prediction"] == Decimal("8.945") for r in result
    )


@pytest.mark.parametrize(
    "mae,coverage,expected",
    [
        (0.9, 95, "seasonal_naive_7"),
        (0.9, 80, "persistence"),
        (1.0, 100, "persistence"),
        (None, 100, "persistence"),
    ],
)
def test_validation_selection_enforces_error_and_coverage_gates(mae, coverage, expected):
    settings = json.loads(Path("configs/baseline_evaluation.json").read_text())["selection"]
    scores = [
        dict(method="persistence", macro_mae_common=1.0, predicted=100),
        dict(method="seasonal_naive_7", macro_mae_common=mae, predicted=coverage),
    ]
    assert select_method(scores, settings)["method"] == expected


def test_end_to_end_run_is_reproducible_and_checks_completed_artifacts(tmp_path):
    p = pilot(days=7)
    pilot_path = tmp_path / "pilot.yaml"
    pilot_path.write_text(yaml.safe_dump(p.model_dump()))
    with connection(
        [(date(2026, 8, 1) + timedelta(days=d), s, 10.0) for d in range(31) for s in (1, 2, 3)]
    ) as c:
        c.execute(
            "CREATE TABLE pricecatcher AS "
            "SELECT date,premise_code,item_code,price FROM pilot_history"
        )
        c.execute("""
            CREATE TABLE lookup_item AS SELECT 1::BIGINT item_code,'Chicken' item,'1kg' unit,
                'Fresh' item_group,'AYAM' item_category;
            CREATE TABLE lookup_premise AS SELECT premise_code,'Store' premise,'Street' address,
                'Supermarket' premise_type,'Johor' state,'Johor Bahru' district
                FROM (VALUES (1::BIGINT),(2::BIGINT),(3::BIGINT)) t(premise_code);
        """)
        sources = []
        for name in ("pricecatcher", "lookup_item", "lookup_premise"):
            path = tmp_path / f"{name}.parquet"
            c.execute(f"COPY {name} TO ? (FORMAT PARQUET)", [str(path)])
            sources.append(
                dict(
                    dataset=name,
                    month="2026-08",
                    path=str(path),
                    sha256=digest(path),
                    bytes=path.stat().st_size,
                )
            )
    inputs = tmp_path / "inputs.json"
    inputs.write_text(
        json.dumps(
            dict(start_month="2026-08", end_month="2026-08", as_of="2026-09-01", sources=sources)
        )
    )
    protocol = json.loads(Path("configs/baseline_evaluation.json").read_text())
    protocol.update(
        history_start="2026-08-01",
        cutoff="2026-08-31",
        validation=dict(target_start="2026-08-09", target_end="2026-08-16"),
        test=dict(target_start="2026-08-17", target_end="2026-08-31"),
    )
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps(protocol))
    args = (
        inputs,
        protocol_path,
        pilot_path,
        inputs,
        tmp_path / "no-reviews.csv",
        tmp_path / "runs",
    )
    first = run(*args)
    summary = json.loads((first / "summary.json").read_text())
    assert summary["selection"]["method"] == "persistence"
    assert summary["forecast_enabled"] is False and summary["shadow_available"] == 7
    assert summary["origin_counts"] == dict(validation=2, test=9)
    assert run(*args) == first
    (first / "shadow_predictions.csv").write_text("tampered")
    with pytest.raises(ValueError, match="artifact was modified"):
        run(*args)
