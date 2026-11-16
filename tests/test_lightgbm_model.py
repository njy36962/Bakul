import csv
import json
import shutil
from datetime import date, timedelta
from pathlib import Path

import duckdb
import pytest
import yaml

pytest.importorskip("lightgbm", reason="Install the forecasting dependency group")
np = pytest.importorskip("numpy")

from test_baselines import connection, pilot, records  # noqa: E402

from pipelines.download import digest  # noqa: E402
from pipelines.forecast_features import feature_schema, origin_rows, prepare  # noqa: E402
from pipelines.forecast_io import complete, verify_artifacts, write_json, writer  # noqa: E402
from pipelines.lightgbm_model import (  # noqa: E402
    check_protocol,
    load_dataset,
    matrix,
    predict,
    split_training,
    train,
    validation_choice,
)


def test_features_do_not_change_when_future_prices_or_stores_change():
    origin = date(2026, 4, 1)
    schema = feature_schema(pilot())
    outputs = []
    for future in [12.0, 1000.0]:
        data = records(future=future) + [(origin + timedelta(days=n), 4, 1.0) for n in range(1, 8)]
        with connection(data) as c:
            result, _ = origin_rows(c, origin, pilot(), schema)
        outputs.append([[r[k] for k in schema["features"]] for r in result])
        assert all(r["member_count"] == 3 for r in result)
        assert all(r["lag_7"] is not None for r in result)
    # DuckDB's parallel floating aggregation can differ by a few last bits.
    np.testing.assert_allclose(
        np.asarray(outputs[0], dtype=float), np.asarray(outputs[1], dtype=float), rtol=0, atol=1e-12
    )


def test_feature_calendar_lags_keep_missing_prices_unknown():
    origin = date(2026, 4, 1)
    with connection(records(missing=lambda d, p: d == origin - timedelta(days=7))) as c:
        result, _ = origin_rows(c, origin, pilot(), feature_schema(pilot()))
    assert all(r["lag_7"] is None for r in result)
    assert all(r["target_weekday"] == r["target_date"].weekday() for r in result)
    assert all(r["last_price"] > 0 for r in result)


def test_direct_training_labels_are_purged_at_both_boundaries():
    origin = date(2026, 4, 1)
    data = []
    for n in range(70):
        o = origin + timedelta(days=n)
        for h in range(1, 8):
            data.append(
                dict(
                    origin=o,
                    target_date=o + timedelta(days=h),
                    status="available",
                    actual=10.0,
                    persistence=10.0,
                    horizon=h,
                )
            )
    cutoff = date(2026, 5, 31)
    fit, early = split_training(data, cutoff, 28)
    assert max(r["target_date"] for r in fit) <= date(2026, 5, 3)
    assert min(r["target_date"] for r in early) >= date(2026, 5, 4)
    assert max(r["target_date"] for r in early) <= cutoff
    assert max(r["origin"] for r in early) <= cutoff - timedelta(days=7)


def test_categorical_features_refuse_unmapped_values():
    origin = date(2026, 4, 1)
    schema = feature_schema(pilot())
    with connection(records()) as c:
        examples, _ = origin_rows(c, origin, pilot(), schema)
    examples[0]["item_id"] = -1
    with pytest.raises(ValueError, match="categorical"):
        matrix(examples, schema)


def test_artifact_writer_refuses_concurrent_writers(tmp_path):
    with writer(tmp_path / "run"), pytest.raises(ValueError, match="writer"):
        with writer(tmp_path / "run"):
            pass


@pytest.fixture
def prepared(tmp_path):
    p = pilot(days=7)
    pilot_path = tmp_path / "pilot.yaml"
    pilot_path.write_text(yaml.safe_dump(p.model_dump()), encoding="utf-8")
    sources = []
    with duckdb.connect(config={"threads": 2}) as c:
        c.execute("""
            CREATE TABLE lookup_item(item_code BIGINT,item VARCHAR,unit VARCHAR,
                item_group VARCHAR,item_category VARCHAR);
            INSERT INTO lookup_item VALUES (1,'Chicken','1kg','Fresh','AYAM');
            CREATE TABLE lookup_premise(premise_code BIGINT,premise VARCHAR,address VARCHAR,
                premise_type VARCHAR,state VARCHAR,district VARCHAR);
            INSERT INTO lookup_premise SELECT n,'Shop','Street','Supermarket','Johor','Johor Bahru'
                FROM generate_series(1,3) t(n);
        """)

        def snapshot(name, month):
            path = tmp_path / f"{name}-{month}.parquet"
            c.execute(f"COPY {name} TO ? (FORMAT PARQUET)", [str(path)])
            return dict(
                dataset=name,
                month=month,
                path=str(path),
                sha256=digest(path),
                bytes=path.stat().st_size,
            )

        for name in ["lookup_item", "lookup_premise"]:
            sources.append(snapshot(name, "2026-10"))
        for month in [8, 9, 10]:
            c.execute(
                "CREATE OR REPLACE TABLE pricecatcher("
                "date DATE,premise_code BIGINT,item_code BIGINT,price DOUBLE)"
            )
            data = []
            for offset in range(92):
                d = date(2026, 8, 1) + timedelta(days=offset)
                if d.month == month:
                    data.extend((d, s, 1, 10.0 + (d.toordinal() % 7) / 10) for s in [1, 2, 3])
            c.executemany("INSERT INTO pricecatcher VALUES (?,?,?,?)", data)
            sources.append(snapshot("pricecatcher", f"2026-{month:02}"))
    inputs = tmp_path / "inputs.json"
    inputs.write_text(
        json.dumps(
            dict(start_month="2026-08", end_month="2026-10", as_of="2026-11-01", sources=sources)
        ),
        encoding="utf-8",
    )
    output = prepare(inputs, pilot_path, inputs, tmp_path / "reviews.csv", tmp_path / "prepared")
    config = json.loads(Path("configs/lightgbm_experiment.json").read_text())
    config.update(
        history_start="2026-08-01",
        training_cutoff="2026-10-31",
        folds=[
            dict(validation_start="2026-09-07", validation_end="2026-09-14"),
            dict(validation_start="2026-09-15", validation_end="2026-09-22"),
            dict(validation_start="2026-09-23", validation_end="2026-09-30"),
        ],
        early_stopping_target_days=14,
        num_boost_round=20,
        early_stopping_rounds=3,
    )
    config["params"].update(min_data_in_leaf=2, num_threads=1)
    config["final_test"] = dict(target_start="2026-11-01", target_end="2026-11-28")
    path = tmp_path / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return output, path, tmp_path


def test_prepare_native_train_reload_prediction_and_integrity(prepared):
    prepared_path, config, tmp = prepared
    records, schema, meta, _ = load_dataset(prepared_path)
    assert len(records) == 602
    assert len(schema["features"]) == 23
    assert all(r["actual"] is None for r in records if r["target_date"] > date(2026, 10, 31))
    model_dir = train(prepared_path, config, tmp / "models", tmp / "tracking")
    summary = json.loads((model_dir / "summary.json").read_text())
    assert summary["forecast_enabled"] is False
    assert summary["final_test_status"] == "pending_unseen_outcomes"
    assert len(list((model_dir / "models").glob("h*.txt"))) == 7
    first = predict(model_dir, prepared_path, tmp / "first.csv")
    second = predict(model_dir, prepared_path, tmp / "second.csv")
    assert first.read_bytes() == second.read_bytes()
    output = list(csv.DictReader(first.open()))
    assert len(output) == 7 and all(r["public_forecast"] == "False" for r in output)
    assert train(prepared_path, config, tmp / "models", tmp / "tracking") == model_dir
    assert (tmp / "tracking" / "tracking.db").exists()
    folds = json.loads((model_dir / "folds.json").read_text())
    for fold in folds:
        cutoff = date.fromisoformat(fold["validation_start"]) - timedelta(days=1)
        assert date.fromisoformat(fold["fit_max_label"]) <= cutoff - timedelta(days=14)
        assert date.fromisoformat(fold["inner_max_label"]) <= cutoff
        assert date.fromisoformat(fold["refit_max_label"]) <= cutoff
    revised = tmp / "revised"
    shutil.copytree(prepared_path, revised)
    revised_meta = json.loads((revised / "metadata.json").read_text())
    revised_meta["history_day_hashes"]["2026-08-02"] = "revised"
    write_json(revised / "metadata.json", revised_meta)
    manifest = verify_artifacts(prepared_path)
    complete(revised, manifest["identity"], list(manifest["artifact_sha256"]))
    with pytest.raises(ValueError, match="Historical inputs"):
        predict(model_dir, revised, tmp / "revised.csv")
    changed_schema = json.loads((revised / "schema.json").read_text())
    changed_schema["items"]["1"]["unit"] = "500g"
    write_json(revised / "schema.json", changed_schema)
    complete(revised, manifest["identity"], list(manifest["artifact_sha256"]))
    with pytest.raises(ValueError, match="identities"):
        predict(model_dir, revised, tmp / "unit.csv")
    (model_dir / "models" / "h1.txt").write_text("tampered")
    with pytest.raises(ValueError, match="integrity"):
        predict(model_dir, prepared_path, tmp / "bad.csv")


def test_training_protocol_rejects_overlap_with_fresh_test(prepared):
    root, config, _ = prepared
    _, _, meta, _ = load_dataset(root)
    settings = json.loads(config.read_text())
    settings["final_test"]["target_start"] = settings["training_cutoff"]
    with pytest.raises(ValueError, match="final"):
        check_protocol(settings, meta)


def test_prepared_feature_tampering_is_refused(prepared):
    root, _, _ = prepared
    (root / "features.parquet").write_bytes(b"changed")
    with pytest.raises(ValueError, match="integrity"):
        verify_artifacts(root)


@pytest.mark.parametrize(
    "candidate_mae,seconds,expected",
    [(0.4, 1.0, "persistence"), (0.2, 1.0, "lightgbm"), (0.2, 140.0, "persistence")],
)
def test_validation_gate_checks_error_and_cost(candidate_mae, seconds, expected):
    gate = json.loads(Path("configs/lightgbm_experiment.json").read_text())["validation_gate"]
    scores = dict(
        overall=[
            dict(method="persistence", macro_mae_common=0.3, predicted=100),
            dict(method="lightgbm", macro_mae_common=candidate_mae, predicted=100),
        ],
        by_district=[
            dict(method="persistence", district_id="x", macro_mae_common=0.3),
            dict(method="lightgbm", district_id="x", macro_mae_common=candidate_mae),
        ],
        by_series_horizon=[dict(common_n=50)],
    )
    assert validation_choice(scores, gate, seconds)["recommended_method"] == expected
