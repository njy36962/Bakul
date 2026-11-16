import csv
import json
from datetime import date, timedelta

import duckdb
import pytest
import yaml

from pipelines.download import digest
from pipelines.forecast_readiness import run_audit
from pipelines.history_download import collect, month_range


@pytest.fixture
def history_fixture(tmp_path):
    def build(*, missing=None, extra=None, unit="1kg", changed_premise=False, prices=None):
        store_prices = prices or {p: 10.0 + p for p in (1, 2, 3)}
        pilot = yaml.safe_load(open("configs/pilot.yaml", encoding="utf-8"))
        pilot["items"] = [dict(item_code=1, item="Chicken", unit="1kg", item_category="AYAM")]
        pilot["districts"] = [dict(id="test", state="Johor", district="Johor Bahru")]
        pilot_path = tmp_path / "pilot.yaml"
        pilot_path.write_text(yaml.safe_dump(pilot), encoding="utf-8")
        sources = []
        connection = duckdb.connect()
        connection.execute("""
            CREATE TABLE lookup_item(item_code BIGINT,item VARCHAR,unit VARCHAR,
                item_group VARCHAR,item_category VARCHAR);
            CREATE TABLE lookup_premise(premise_code BIGINT,premise VARCHAR,address VARCHAR,
                premise_type VARCHAR,state VARCHAR,district VARCHAR);
        """)
        connection.execute("INSERT INTO lookup_item VALUES (1,'Chicken',?,'Fresh','AYAM')", [unit])
        connection.executemany(
            "INSERT INTO lookup_premise VALUES (?,?,?,'Supermarket','Johor','Johor Bahru')",
            [(p, f"Store {p}", f"Address {p}") for p in store_prices],
        )

        def snapshot(table, month):
            path = tmp_path / f"{table}-{month}.parquet"
            connection.execute(f"COPY {table} TO ? (FORMAT PARQUET)", [str(path)])
            return dict(
                dataset=table,
                month=month,
                path=str(path),
                bytes=path.stat().st_size,
                sha256=digest(path),
            )

        reference = [snapshot("lookup_premise", "reference")]
        if changed_premise:
            connection.execute("UPDATE lookup_premise SET address='Moved' WHERE premise_code=3")
        sources.extend(snapshot(name, "2026-10") for name in ("lookup_item", "lookup_premise"))
        for month in month_range("2026-08", "2026-10"):
            connection.execute("""
                CREATE OR REPLACE TABLE pricecatcher(
                    date DATE,premise_code BIGINT,item_code BIGINT,price DOUBLE)
            """)
            records = []
            for offset in range(92):
                day = date(2026, 8, 1) + timedelta(days=offset)
                if day.strftime("%Y-%m") != month:
                    continue
                for premise, price in store_prices.items():
                    if not missing or not missing(day, premise):
                        records.append((day, premise, 1, price))
            records.extend((extra or {}).get(month, []))
            if records:
                connection.executemany("INSERT INTO pricecatcher VALUES (?,?,?,?)", records)
            sources.append(snapshot("pricecatcher", month))
        connection.close()
        manifest = tmp_path / "inputs.json"
        manifest.write_text(
            json.dumps(
                dict(
                    start_month="2026-08", end_month="2026-10", as_of="2026-11-01", sources=sources
                )
            )
        )
        ref = tmp_path / "reference.json"
        ref.write_text(json.dumps({"sources": reference}))
        return manifest, pilot_path, tmp_path / "audit", ref

    return build


def audit(fixture, **kwargs):
    manifest, pilot, output, reference = fixture(**kwargs)
    path = run_audit(manifest, pilot, output, reference_path=reference)
    summary = json.loads((path / "summary.json").read_text())
    with (path / "item_district_readiness.csv").open(newline="") as stream:
        readiness = list(csv.DictReader(stream))[0]
    return path, summary, readiness


def test_dense_history_selects_three_stores_and_preserves_exact_daily_target(history_fixture):
    path, summary, ready = audit(history_fixture)
    assert summary["counts"]["eligible_panels"] == 1
    assert ready["supported_target_days"] == "90"
    assert ready["readiness"] == "candidate_for_baseline_evaluation"
    assert summary["forecast_enabled"] is False
    with (path / "panel_targets.csv").open(newline="") as stream:
        targets = list(csv.DictReader(stream))
    assert len(targets) == 90
    assert {float(t["panel_median"]) for t in targets} == {12.0}
    assert summary["recent_start"] == "2026-08-03"


def test_audit_panel_targets_preserve_half_sen_medians(history_fixture):
    path, _, _ = audit(history_fixture, prices={1: 8.0, 2: 8.94, 3: 8.95, 4: 10.0})
    with (path / "panel_targets.csv").open(newline="") as stream:
        assert {r["panel_median"] for r in csv.DictReader(stream)} == {"8.945"}


def test_sparse_calendar_does_not_pass_even_with_perfect_reporting_on_source_days(history_fixture):
    _, summary, ready = audit(history_fixture, missing=lambda d, p: d.day % 3 == 0)
    assert summary["counts"]["eligible_panels"] == 0
    assert ready["supported_target_days"] == "0"
    assert len(summary["missing_national_dates"]) == 30


def test_membership_does_not_fill_missing_panel_targets(history_fixture):
    path, _, ready = audit(history_fixture, missing=lambda d, p: p == 3 and d.day == 31)
    assert ready["eligible_members"] == "3"
    assert ready["supported_target_days"] == "88"
    with (path / "panel_targets.csv").open(newline="") as stream:
        missing = [r for r in csv.DictReader(stream) if r["panel_median"] == ""]
    assert {r["date"] for r in missing} == {"2026-08-31", "2026-10-31"}
    assert {r["contributors"] for r in missing} == {"2"}


@pytest.mark.parametrize("missing_days,expected_members", [(18, 3), (19, 0)])
def test_panel_coverage_boundary_is_72_of_90_calendar_days(
    history_fixture, missing_days, expected_members
):
    _, _, ready = audit(
        history_fixture,
        missing=lambda d, p: 0 <= (d - date(2026, 8, 3)).days < missing_days,
    )
    assert int(ready["eligible_members"]) == expected_members


def test_offline_rerun_has_identical_identity_and_summary(history_fixture):
    manifest, pilot, output, reference = history_fixture()
    first = run_audit(manifest, pilot, output, reference_path=reference)
    before = (first / "summary.json").read_bytes()
    second = run_audit(manifest, pilot, output, reference_path=reference)
    assert second == first
    assert (second / "summary.json").read_bytes() == before


@pytest.mark.parametrize(
    "kwargs,reason",
    [
        ({"unit": "500g"}, "item_identity_mismatch"),
        ({"changed_premise": True}, "insufficient_consistent_stores"),
    ],
)
def test_changed_identity_cannot_form_continuous_panel(history_fixture, kwargs, reason):
    _, summary, ready = audit(history_fixture, **kwargs)
    assert summary["counts"]["eligible_panels"] == 0
    assert ready["readiness"] == reason


def test_conflicts_invalid_prices_duplicates_and_future_dates_are_excluded(history_fixture):
    path, summary, _ = audit(
        history_fixture,
        extra={
            "2026-10": [
                ("2026-10-01", 1, 1, 11),  # identical duplicate
                ("2026-10-02", 1, 1, 14),  # conflicts with 11: neither survives
                ("2026-10-03", 9, 1, 0),
                ("2026-11-01", 1, 1, 11),  # after completed-day cutoff
            ]
        },
    )
    quality = summary["monthly_quality"][-1]
    assert quality["exact_duplicate_excess"] == 1
    assert quality["conflicting_rows"] == 2
    assert quality["invalid_price_rows"] == 1
    assert quality["invalid_date_rows"] == 1
    with duckdb.connect() as connection:
        result = connection.execute(
            "SELECT max(date),count(*) FILTER(WHERE date='2026-10-02' AND premise_code=1) "
            "FROM read_parquet(?)",
            [str(path / "pilot_observations.parquet")],
        ).fetchone()
    assert result == (date(2026, 10, 31), 0)


def test_tampered_snapshot_is_rejected(history_fixture):
    manifest, pilot, output, _ = history_fixture()
    inputs = json.loads(manifest.read_text())
    inputs["sources"][0]["sha256"] = "0" * 64
    manifest.write_text(json.dumps(inputs))
    with pytest.raises(ValueError, match="integrity"):
        run_audit(manifest, pilot, output)


def test_history_download_pins_each_month_and_current_lookups_once(tmp_path, monkeypatch):
    calls = []

    def acquire(dataset, month, root):
        calls.append((dataset, month))
        return dict(dataset=dataset, month=month, sha256="f" * 64, bytes=10)

    monkeypatch.setattr("pipelines.history_download.acquire", acquire)
    path = collect("2025-11", "2026-11", tmp_path / "raw", date(2026, 11, 16))
    assert len(json.loads(path.read_text())["sources"]) == 15
    assert sum(name == "lookup_item" for name, _ in calls) == 1
    assert month_range("2025-12", "2026-02") == ["2025-12", "2026-01", "2026-02"]
    with pytest.raises(ValueError, match="future"):
        collect("2026-11", "2026-12", tmp_path / "raw", date(2026, 11, 16))
    with pytest.raises(ValueError, match="ordered"):
        month_range("2026-01", "2025-12")
