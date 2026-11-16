"""Build reproducible, origin-specific training examples with explicit future labels."""

from __future__ import annotations

import csv
import hashlib
import json
import platform
from datetime import date, timedelta
from pathlib import Path

import duckdb

from bakul_core import config as core_config
from bakul_core.config import load_pilot
from pipelines import audit, baseline_panels, forecast_io, forecast_readiness, ingest
from pipelines.audit import rows
from pipelines.download import digest
from pipelines.forecast_io import Resources, complete, verify_artifacts, write_json, writer
from pipelines.history_download import month_range
from pipelines.ingest import canonical, read_reviews

CATEGORICAL = ["item_id", "district_id_feature", "unit_id", "category_id"]
PRICE_FEATURES = [
    "price_at_origin",
    "lag_1",
    "lag_7",
    "lag_14",
    "lag_28",
    "mean_7",
    "mean_30",
    "std_7",
    "std_30",
    "days_7",
    "days_30",
    "reporting_fraction",
    "last_price",
    "last_age",
    "panel_size",
]
CALENDAR = ["origin_weekday", "target_weekday", "target_month", "target_month_end"]


def feature_schema(pilot):
    values = {
        "item_id": [str(i.item_code) for i in pilot.items],
        "district_id": [d.id for d in pilot.districts],
        "unit_id": [i.unit for i in pilot.items],
        "category_id": [i.item_category for i in pilot.items],
    }
    return {
        "version": 1,
        "features": CATEGORICAL + PRICE_FEATURES + CALENDAR,
        "categorical": CATEGORICAL,
        "maps": {k: {v: n for n, v in enumerate(sorted(set(vs)))} for k, vs in values.items()},
        "items": {str(i.item_code): i.model_dump() for i in pilot.items},
    }


def origin_rows(connection, origin, pilot, schema):
    points, members, _ = baseline_panels.build_origin(connection, origin, pilot)
    history = rows(
        connection,
        """
        SELECT district_id,item_code,
            max(panel_median) FILTER(WHERE date=b.origin) price_at_origin,
            max(panel_median) FILTER(WHERE date=b.origin-1) lag_1,
            max(panel_median) FILTER(WHERE date=b.origin-7) lag_7,
            max(panel_median) FILTER(WHERE date=b.origin-14) lag_14,
            max(panel_median) FILTER(WHERE date=b.origin-28) lag_28,
            avg(panel_median) FILTER(WHERE date>=b.origin-6) mean_7,
            avg(panel_median) FILTER(WHERE date>=b.origin-29) mean_30,
            stddev_pop(panel_median) FILTER(WHERE date>=b.origin-6) std_7,
            stddev_pop(panel_median) FILTER(WHERE date>=b.origin-29) std_30,
            count(panel_median) FILTER(WHERE date>=b.origin-6) days_7,
            count(panel_median) FILTER(WHERE date>=b.origin-29) days_30,
            max(contributors) FILTER(WHERE date=b.origin) reporting
        FROM targets CROSS JOIN origin_bounds b WHERE date<=b.origin
        GROUP BY district_id,item_code
    """,
    )
    indexed = {(r["district_id"], r["item_code"]): r for r in history}
    result = []
    for p in baseline_panels.predictions(points, pilot, "features"):
        if p["method"] != "persistence":
            continue
        code = str(p["item_code"])
        item = schema["items"][code]
        old = indexed[p["district_id"], p["item_code"]]
        target = p["target_date"]
        record = {
            k: p[k]
            for k in [
                "origin",
                "issued_on",
                "target_date",
                "horizon",
                "district_id",
                "district",
                "state",
                "item_code",
                "item",
                "unit",
                "panel_id",
                "member_count",
                "last_date",
                "actual",
                "denominator",
                "scale_pairs",
            ]
        }
        record.update(
            {
                "persistence": p["prediction"],
                "status": p["status"],
                **{k: old[k] for k in PRICE_FEATURES if k in old},
                "reporting_fraction": old["reporting"] / p["member_count"]
                if p["member_count"]
                else 0.0,
                "last_price": p["last_value"],
                "last_age": p["training_target_age_days"],
                "panel_size": p["member_count"],
                "origin_weekday": origin.weekday(),
                "target_weekday": target.weekday(),
                "target_month": target.month,
                "target_month_end": int(target.day >= 25),
                "item_id": schema["maps"]["item_id"][code],
                "district_id_feature": schema["maps"]["district_id"][p["district_id"]],
                "unit_id": schema["maps"]["unit_id"][item["unit"]],
                "category_id": schema["maps"]["category_id"][item["item_category"]],
            }
        )
        # Keep the source district ID as metadata; the encoded feature has its own name.
        result.append(record)
    return result, members


def prepare(inputs_path, pilot_path, reference_path, review_path, output_root):
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    pilot = load_pilot(pilot_path)
    months = month_range(inputs["start_month"], inputs["end_month"])
    sources = inputs["sources"]
    if sorted(s["month"] for s in sources if s["dataset"] == "pricecatcher") != months or sorted(
        s["dataset"] for s in sources if s["dataset"] != "pricecatcher"
    ) != ["lookup_item", "lookup_premise"]:
        raise ValueError("Need contiguous monthly snapshots and exactly two lookups")
    reference = {
        s["dataset"]: s
        for s in json.loads(reference_path.read_text(encoding="utf-8"))["sources"]
        if s["dataset"] != "pricecatcher"
    }
    if set(reference) != {"lookup_item", "lookup_premise"}:
        raise ValueError("Need both reference lookups")
    for source in [*sources, *reference.values()]:
        path = Path(source["path"])
        if digest(path) != source["sha256"] or path.stat().st_size != source["bytes"]:
            raise ValueError(f"Snapshot integrity check failed: {path}")
    reviews = read_reviews(review_path)
    start = date.fromisoformat(months[0] + "-01")
    cutoff = date.fromisoformat(inputs["as_of"]) - timedelta(days=1)
    first_origin = start + timedelta(days=int(pilot.rules["forecast_panel_history_days"]) - 1)
    if first_origin > cutoff or months[-1] != cutoff.strftime("%Y-%m"):
        raise ValueError("Need complete calendar history up to the as-of cutoff month")
    schema = feature_schema(pilot)
    provenance = {
        "inputs": inputs,
        "reference": reference,
        "reviews": reviews,
        "pilot": pilot.model_dump(),
        "pilot_sha256": digest(pilot_path),
        "schema": schema,
        "dependency_lock_sha256": digest(Path("uv.lock")),
        "runtime": {"python": platform.python_version(), "duckdb": duckdb.__version__},
        "implementation": {
            Path(p).name: digest(Path(p))
            for p in [
                __file__,
                baseline_panels.__file__,
                forecast_io.__file__,
                forecast_readiness.__file__,
                audit.__file__,
                ingest.__file__,
                core_config.__file__,
            ]
        },
    }
    identity = hashlib.sha256(canonical(provenance)).hexdigest()
    output = output_root / identity[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output):
        return _prepare_new(
            output,
            inputs,
            reference,
            pilot,
            reviews,
            cutoff,
            first_origin,
            schema,
            provenance,
            identity,
            start,
        )


def _prepare_new(
    output,
    inputs,
    reference,
    pilot,
    reviews,
    cutoff,
    first_origin,
    schema,
    provenance,
    identity,
    start,
):
    with Resources() as measured:
        (output / "months").mkdir(exist_ok=True)
        (output / "temp").mkdir(exist_ok=True)
        with duckdb.connect(
            config={
                "threads": 2,
                "memory_limit": "1GB",
                "temp_directory": str((output / "temp").resolve()),
            }
        ) as connection:
            quality = baseline_panels.load_history(
                connection, inputs, reference, pilot, reviews, output / "months", cutoff
            )
            # Semantic history signatures allow appended source files, but reject past revisions.
            daily_hashes = rows(
                connection,
                """
                SELECT date,sha256(string_agg(premise_code::VARCHAR||':'||item_code::VARCHAR||':'||
                    price::VARCHAR,'|' ORDER BY premise_code,item_code)) digest
                FROM national_history GROUP BY date ORDER BY date
            """,
            )
            count = 0
            csv_path = output / "features.csv"
            with (
                csv_path.open("w", encoding="utf-8", newline="") as f,
                (output / "members.csv").open("w", encoding="utf-8", newline="") as mf,
            ):
                data_writer = None
                member_writer = csv.DictWriter(
                    mf,
                    fieldnames=[
                        "origin",
                        "district_id",
                        "item_code",
                        "premise_code",
                        "recent_days",
                    ],
                    lineterminator="\n",
                )
                member_writer.writeheader()
                for n in range((cutoff - first_origin).days + 1):
                    origin = first_origin + timedelta(days=n)
                    records, members = origin_rows(connection, origin, pilot, schema)
                    if data_writer is None:
                        data_writer = csv.DictWriter(
                            f, fieldnames=records[0].keys(), lineterminator="\n"
                        )
                        data_writer.writeheader()
                    data_writer.writerows(records)
                    member_writer.writerows({"origin": origin, **r} for r in members)
                    count += len(records)
                    if (n + 1) % 20 == 0 or origin == cutoff:
                        print(f"Prepared {n + 1} origins, {count:,} forecast rows", flush=True)
            types = {k: "DOUBLE" for k in schema["features"]}
            types.update({k: "DOUBLE" for k in ["actual", "persistence", "denominator"]})
            connection.execute(
                "CREATE TABLE feature_rows AS SELECT * FROM read_csv_auto(?,types=?)",
                [str(csv_path), types],
            )
            connection.execute(
                "COPY feature_rows TO ? (FORMAT PARQUET)", [str(output / "features.parquet")]
            )
            csv_path.unlink()
            metadata = {
                "dataset_id": identity,
                "history_start": start,
                "first_origin": first_origin,
                "cutoff": cutoff,
                "rows": count,
                "history_day_hashes": {str(r["date"]): r["digest"] for r in daily_hashes},
            }
            write_json(output / "metadata.json", metadata)
            write_json(output / "schema.json", schema)
            write_json(output / "provenance.json", provenance)
            write_json(output / "quality.json", quality)
    write_json(output / "resources.json", measured.result)
    complete(
        output,
        identity,
        [
            "metadata.json",
            "schema.json",
            "provenance.json",
            "quality.json",
            "features.parquet",
            "members.csv",
            "resources.json",
        ],
    )
    return output
