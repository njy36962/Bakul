"""Explain paired development errors without changing models or final-test boundaries."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

import duckdb

from pipelines.audit import rows
from pipelines.baselines import write_csv
from pipelines.download import digest
from pipelines.forecast_io import complete, verify_artifacts, write_json, writer
from pipelines.ingest import canonical

KEY = "phase,fold,origin,target_date,district_id,item_code,horizon,panel_id,unit"


def diagnose(model_dir, output_root):
    manifest = verify_artifacts(model_dir)
    identity = hashlib.sha256(
        canonical(
            {
                "model": manifest["identity"],
                "predictions_sha256": digest(model_dir / "validation_predictions.csv"),
                "implementation_sha256": digest(Path(__file__)),
            }
        )
    ).hexdigest()
    output = output_root / identity[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output), duckdb.connect(config={"threads": 2}) as c:
        c.execute(
            """CREATE TABLE predictions AS SELECT * FROM read_csv_auto(?,
            types={'prediction':'DOUBLE','actual':'DOUBLE'})""",
            [str(model_dir / "validation_predictions.csv")],
        )
        if c.execute(
            f"SELECT count(*) FROM (SELECT {KEY},method FROM predictions "
            "GROUP BY ALL HAVING count(*)<>1)"
        ).fetchone()[0]:
            raise ValueError("Duplicate forecast task/method keys")
        if c.execute(
            "SELECT count(*) FROM predictions WHERE method NOT IN "
            "('lightgbm','persistence') OR phase<>'validation'"
        ).fetchone()[0]:
            raise ValueError("Diagnostics require the two development-validation methods")
        c.execute(f"""
            CREATE TABLE pairs AS SELECT a.*,b.prediction baseline,b.actual baseline_actual,
                abs(a.prediction-a.actual) model_error,abs(b.prediction-b.actual) baseline_error
            FROM predictions a FULL JOIN predictions b USING({KEY})
            WHERE a.method='lightgbm' AND b.method='persistence';
        """)
        count = c.execute("SELECT count(*) FROM predictions").fetchone()[0]
        paired = c.execute("SELECT count(*) FROM pairs").fetchone()[0]
        if count != paired * 2:
            raise ValueError("Every forecast task needs both methods")
        if c.execute(
            "SELECT count(*) FROM pairs WHERE actual IS DISTINCT FROM baseline_actual"
        ).fetchone()[0]:
            raise ValueError("Paired methods have different evaluation labels")
        c.execute("""
            CREATE TABLE scored AS SELECT * FROM pairs WHERE prediction IS NOT NULL
                AND baseline IS NOT NULL AND actual IS NOT NULL;
            CREATE TABLE series AS SELECT district_id,item_code,horizon,count(*) scored,
                avg(model_error) model_mae,avg(baseline_error) baseline_mae
            FROM scored GROUP BY ALL;
        """)
        schema = json.loads((model_dir / "schema.json").read_text(encoding="utf-8"))
        by_item = rows(
            c,
            """
            SELECT item_code,sum(scored)::INT scored,avg(model_mae) model_macro_mae,
                avg(baseline_mae) baseline_macro_mae,
                avg(model_mae-baseline_mae) delta_mae
            FROM series GROUP BY item_code ORDER BY model_macro_mae DESC,item_code
        """,
        )
        for record in by_item:
            item = schema["items"][str(record["item_code"])]
            record.update(item=item["item"], unit=item["unit"])
        tables = {
            "by_item": by_item,
            "by_horizon": rows(
                c,
                """
                SELECT horizon,sum(scored)::INT scored,avg(model_mae) model_macro_mae,
                    avg(baseline_mae) baseline_macro_mae,
                    avg(model_mae-baseline_mae) delta_mae
                FROM series GROUP BY horizon ORDER BY horizon
            """,
            ),
            "by_district": rows(
                c,
                """
                SELECT district_id,sum(scored)::INT scored,avg(model_mae) model_macro_mae,
                    avg(baseline_mae) baseline_macro_mae FROM series GROUP BY district_id
                ORDER BY district_id
            """,
            ),
            "by_movement": rows(
                c,
                """
                SELECT CASE WHEN abs(actual-baseline)<0.000000001
                    THEN 'unchanged' ELSE 'changed' END outcome,
                    count(*) scored,avg(model_error) model_micro_mae,
                    avg(baseline_error) baseline_micro_mae,
                    avg(prediction-actual) model_signed_error
                FROM scored GROUP BY outcome ORDER BY outcome
            """,
            ),
            "by_adjustment": rows(
                c,
                """
                SELECT CASE WHEN abs(prediction-baseline)<0.000000001 THEN 'zero'
                    WHEN abs(prediction-baseline)<0.01 THEN 'under_one_sen'
                    ELSE 'at_least_one_sen' END adjustment,
                    count(*) scored,avg(model_error) model_micro_mae,
                    avg(baseline_error) baseline_micro_mae
                FROM scored GROUP BY adjustment ORDER BY adjustment
            """,
            ),
        }
        summary = rows(
            c,
            """
            SELECT (SELECT count(*) FROM pairs) planned_tasks,count(*) shared_scored_tasks,
                count(*) FILTER(WHERE abs(actual-baseline)<0.000000001) unchanged_targets,
                count(*) FILTER(WHERE abs(prediction-baseline)<0.000000001) unchanged_predictions,
                avg(model_error) model_micro_mae,avg(baseline_error) baseline_micro_mae
            FROM scored
        """,
        )[0]
        summary.update(
            diagnostic_id=identity,
            model_run_id=manifest["identity"],
            scope="development_validation_only",
            note="Outcome slices use future prices for analysis, never as model inputs.",
        )
        for name, records in tables.items():
            write_csv(output / f"{name}.csv", records)
        write_json(output / "summary.json", summary)
        complete(output, identity, ["summary.json", *[f"{name}.csv" for name in tables]])
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-run", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=Path("data/forecasting/diagnostics"))
    args = parser.parse_args()
    print(f"Diagnostic output: {diagnose(args.model_run, args.output)}")


if __name__ == "__main__":
    main()
