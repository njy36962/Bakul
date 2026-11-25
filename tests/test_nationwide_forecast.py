import csv
import json
from pathlib import Path

import duckdb
import pytest
import yaml

from pipelines.download import digest
from pipelines.nationwide_forecast import COUNTRY_ID, run


def test_nationwide_run_uses_fixed_retail_panels_and_keeps_unknown_series(tmp_path):
    with duckdb.connect() as connection:
        connection.execute("""
            CREATE TABLE lookup_item (item_code BIGINT,item VARCHAR,unit VARCHAR,
                item_group VARCHAR,item_category VARCHAR);
            INSERT INTO lookup_item VALUES (1,'Chicken','1kg','Fresh','AYAM');
            CREATE TABLE lookup_premise (premise_code BIGINT,premise VARCHAR,address VARCHAR,
                premise_type VARCHAR,state VARCHAR,district VARCHAR);
            INSERT INTO lookup_premise VALUES
                (1,'A','1','Pasar Mini','Johor','Johor Bahru'),
                (2,'B','2','Kedai Runcit','Johor','Muar'),
                (3,'C','3','Hypermarket','Johor','Muar'),
                (4,'D','4','Pasar Raya / Supermarket','Perak','Kinta'),
                (5,'E','5','Kedai Runcit','Perak','Kinta'),
                (6,'F','6','Pasar Basah ','Perak','Gopeng'),
                (7,'Cafe','7','Restoran Melayu','Perak','Kinta'),
                (8,'Sparse','8','Pasar Mini','Sarawak','Kuching'),
                (9,'Future','9','Pasar Mini','Johor','Muar');
            CREATE TABLE pricecatcher AS
            SELECT day::DATE date, premise_code::BIGINT premise_code,
                1::BIGINT item_code, price::DOUBLE price
            FROM generate_series(DATE '2026-11-01', DATE '2026-11-24', INTERVAL 1 DAY) days(day)
            CROSS JOIN (VALUES (1,3.99),(2,4.00),(3,4.01),(4,6.00),(5,7.00),(6,8.00),
                (7,2.50),(8,12.00)) stores(premise_code,price)
            WHERE premise_code<>8 OR day=DATE '2026-11-24';
            INSERT INTO pricecatcher VALUES ('2026-11-25',9,1,3.50);
        """)
        sources = []
        for table in ("pricecatcher", "lookup_item", "lookup_premise"):
            path = tmp_path / f"{table}.parquet"
            connection.execute(f"COPY {table} TO ? (FORMAT PARQUET)", [str(path)])
            sources.append(
                {
                    "dataset": table,
                    "month": "2026-11",
                    "path": str(path),
                    "sha256": digest(path),
                    "bytes": path.stat().st_size,
                }
            )

    inputs = tmp_path / "inputs.json"
    inputs.write_text(
        json.dumps(
            {
                "as_of": "2026-11-25",
                "start_month": "2026-11",
                "end_month": "2026-11",
                "sources": sources,
            }
        )
    )
    pilot = yaml.safe_load(Path("configs/pilot.yaml").read_text(encoding="utf-8"))
    pilot["items"] = [dict(item_code=1, item="Chicken", unit="1kg", item_category="AYAM")]
    pilot["rules"]["forecast_panel_history_days"] = 7
    pilot_path = tmp_path / "pilot.yaml"
    pilot_path.write_text(yaml.safe_dump(pilot))
    protocol = json.loads(Path("configs/nationwide_forecast_evaluation.json").read_text())
    protocol.update(
        history_start="2026-11-01",
        cutoff="2026-11-21",
        validation={"target_start": "2026-11-08", "target_end": "2026-11-14"},
        test={"target_start": "2026-11-15", "target_end": "2026-11-21"},
    )
    protocol_path = tmp_path / "protocol.json"
    protocol_path.write_text(json.dumps(protocol))
    args = (inputs, protocol_path, pilot_path, inputs, tmp_path / "reviews.csv", tmp_path / "runs")

    output = run(*args)
    summary = json.loads((output / "summary.json").read_text())
    assert summary["forecast_enabled"] is False
    assert summary["selection_sha256_before_test"] == digest(output / "selection.json")
    assert {area["label"] for area in summary["areas"]} == {"Malaysia", "Johor", "Perak", "Sarawak"}
    with (output / "offline_projections.csv").open(newline="", encoding="utf-8") as file:
        projections = list(csv.DictReader(file))
    assert len(projections) == 4 * 6
    assert {int(row["days_ahead_from_as_of"]) for row in projections} == set(range(1, 7))
    assert {row["unit"] for row in projections} == {"1kg"}
    assert {row["actual"] for row in projections} == {""}
    assert {row["prediction"] for row in projections if row["district_id"] == COUNTRY_ID} == {
        "5.005"
    }
    assert {row["prediction"] for row in projections if row["district"] == "Johor"} == {"4.000"}
    assert {row["prediction"] for row in projections if row["district"] == "Perak"} == {"7.000"}
    assert {row["status"] for row in projections if row["district"] == "Sarawak"} == {
        "insufficient_consistent_stores"
    }
    with (output / "projection_members.csv").open(newline="", encoding="utf-8") as file:
        assert {int(row["premise_code"]) for row in csv.DictReader(file)} == set(range(1, 7))

    before = digest(output / "summary.json")
    assert run(*args) == output
    assert digest(output / "summary.json") == before
    (output / "offline_projections.csv").write_text("tampered", encoding="utf-8")
    with pytest.raises(ValueError, match="Artifact integrity check failed"):
        run(*args)
