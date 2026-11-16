"""Current-origin inputs and frozen evaluation state for prospective forecasts."""

from __future__ import annotations

import calendar
import csv
import hashlib
import json
import math
from collections import defaultdict
from datetime import date
from decimal import Decimal
from pathlib import Path
from statistics import median

import duckdb

from bakul_core import config as core_config
from bakul_core.config import load_pilot
from pipelines import (
    audit,
    baseline_panels,
    forecast_features,
    forecast_io,
    forecast_readiness,
    ingest,
)
from pipelines.audit import prepare, rows
from pipelines.download import digest
from pipelines.forecast_io import Resources, complete, verify_artifacts, write_json, writer
from pipelines.forecast_readiness import load_lookup, verify_source
from pipelines.ingest import canonical, read_reviews

ITEM_FIELDS = ["item_code", "item", "unit", "item_group", "item_category"]
STORE_FIELDS = ["premise_code", "premise", "address", "premise_type", "state", "district"]


def implementation():
    return {
        Path(p).name: digest(Path(p))
        for p in [
            forecast_features.__file__,
            baseline_panels.__file__,
            forecast_io.__file__,
            forecast_readiness.__file__,
            audit.__file__,
            ingest.__file__,
            core_config.__file__,
        ]
    }


def latest_inputs(inputs_path, config, root, origin):
    inputs = json.loads(inputs_path.read_text(encoding="utf-8"))
    reference = {
        s["dataset"]: s
        for s in json.loads(Path(config["reference_bundle"]).read_text(encoding="utf-8"))["sources"]
        if s["dataset"] != "pricecatcher"
    }
    # Keep the feature implementation identity identical to the functions used in training.
    provenance = {
        "inputs": inputs,
        "reference": reference,
        "implementation": implementation(),
        "producer_sha256": digest(Path(__file__)),
        "mode": "latest_origin_only",
        "pilot_sha256": config["pilot_sha256"],
        "review_sha256": config["review_sha256"],
        "origin": origin,
    }
    identity = hashlib.sha256(canonical(provenance)).hexdigest()
    output = root / identity[:20]
    if (output / "manifest.json").exists():
        verify_artifacts(output)
        return output
    with writer(output):
        _latest(output, identity, inputs, reference, provenance, config, origin)
    return output


def _latest(output, identity, inputs, reference, provenance, config, origin):
    pilot = load_pilot(Path(config["pilot_path"]))
    reviews = read_reviews(Path(config["review_path"]))
    schema = forecast_features.feature_schema(pilot)
    (output / "months").mkdir(exist_ok=True)
    (output / "temp").mkdir(exist_ok=True)
    with (
        Resources() as measured,
        duckdb.connect(
            config={
                "threads": 2,
                "memory_limit": "1GB",
                "temp_directory": str((output / "temp").resolve()),
            }
        ) as c,
    ):
        quality = baseline_panels.load_history(
            c, inputs, reference, pilot, reviews, output / "months", origin
        )
        records, members = forecast_features.origin_rows(c, origin, pilot, schema)
        context = {
            "origin": origin,
            "members": members,
            "rules": pilot.rules,
            "references": rows(c, "SELECT * FROM reference ORDER BY item_code"),
            "priors": rows(
                c,
                """
                SELECT premise_code,item_code,arg_max(price,date) price,max(date) date
                FROM pilot_candidates JOIN members USING(district_id,item_code,premise_code)
                WHERE date<=(SELECT origin FROM origin_bounds)
                GROUP BY premise_code,item_code ORDER BY premise_code,item_code
            """,
            ),
            "items": rows(
                c,
                "SELECT * FROM lookup_item WHERE item_code IN "
                "(SELECT item_code FROM allowed) ORDER BY item_code",
            ),
            "stores": rows(
                c,
                "SELECT * FROM lookup_premise WHERE premise_code IN "
                "(SELECT premise_code FROM members) ORDER BY premise_code",
            ),
            "reviews": [r for r in reviews if date.fromisoformat(r["reviewed_on"]) <= origin],
            "scales": [
                {k: r[k] for k in ["district_id", "item_code", "denominator", "scale_pairs"]}
                for r in records
                if r["horizon"] == 1
            ],
        }
        day_hashes = rows(
            c,
            """
            SELECT date,sha256(string_agg(premise_code::VARCHAR||':'||item_code::VARCHAR||':'||
                price::VARCHAR,'|' ORDER BY premise_code,item_code)) digest
            FROM national_history GROUP BY date ORDER BY date
        """,
        )
        csv_path = output / "features.csv"
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=records[0], lineterminator="\n")
            w.writeheader()
            w.writerows(records)
        types = {k: "DOUBLE" for k in [*schema["features"], "actual", "persistence", "denominator"]}
        c.execute(
            "CREATE TABLE feature_rows AS SELECT * FROM read_csv_auto(?,types=?)",
            [str(csv_path), types],
        )
        c.execute("COPY feature_rows TO ? (FORMAT PARQUET)", [str(output / "features.parquet")])
        csv_path.unlink()
        write_json(output / "schema.json", schema)
        write_json(
            output / "metadata.json",
            {
                "dataset_id": identity,
                "cutoff": origin,
                "rows": len(records),
                "history_start": inputs["start_month"] + "-01",
                "first_origin": origin,
                "history_day_hashes": {str(r["date"]): r["digest"] for r in day_hashes},
            },
        )
        write_json(output / "context.json", context)
        write_json(output / "provenance.json", provenance)
        write_json(output / "quality.json", quality)
    write_json(output / "resources.json", measured.result)
    complete(
        output,
        identity,
        [
            "features.parquet",
            "schema.json",
            "metadata.json",
            "context.json",
            "provenance.json",
            "quality.json",
            "resources.json",
        ],
    )


def read_outcomes(inputs, member_codes, item_codes, cutoff, first_date):
    """Read current structural observations; no future panel/reference selection."""
    with duckdb.connect(config={"threads": 2, "memory_limit": "1GB"}) as c:
        lookups = {s["dataset"]: s for s in inputs["sources"] if s["dataset"] != "pricecatcher"}
        for name, source in lookups.items():
            load_lookup(c, source, name)
        current_items = {r["item_code"]: r for r in rows(c, "SELECT * FROM lookup_item")}
        current_stores = {r["premise_code"]: r for r in rows(c, "SELECT * FROM lookup_premise")}
    return _read_all_months(
        inputs, member_codes, item_codes, cutoff, first_date, current_items, current_stores
    )


def _read_all_months(
    inputs, member_codes, item_codes, cutoff, first_date, current_items, current_stores
):
    lookups = {s["dataset"]: s for s in inputs["sources"] if s["dataset"] != "pricecatcher"}
    result = []
    for source in sorted(inputs["sources"], key=lambda s: s["month"]):
        if source["dataset"] != "pricecatcher" or not first_date.strftime("%Y-%m") <= source[
            "month"
        ] <= cutoff.strftime("%Y-%m"):
            continue
        with duckdb.connect(config={"threads": 2, "memory_limit": "1GB"}) as c:
            for name, lookup in lookups.items():
                load_lookup(c, lookup, name)
            verify_source(c, source, "pricecatcher")
            year, month = map(int, source["month"].split("-"))
            prepare(
                c,
                date(year, month, 1),
                min(cutoff, date(year, month, calendar.monthrange(year, month)[1])),
            )
            result.extend(
                rows(
                    c,
                    """
                SELECT date,premise_code,item_code,price,?::VARCHAR snapshot_sha256 FROM clean
                WHERE premise_code IN (SELECT unnest(?::BIGINT[]))
                  AND item_code IN (SELECT unnest(?::BIGINT[]))
            """,
                    [source["sha256"], list(member_codes), list(item_codes)],
                )
            )
    return result, current_items, current_stores


def labels(context, observations, current_items, current_stores, cutoff):
    """Freeze origin information, then screen each future observation at its own date."""
    origin = date.fromisoformat(context["origin"])
    refs = {r["item_code"]: float(r["national_median"]) for r in context["references"]}
    old_items = {r["item_code"]: r for r in context["items"]}
    old_stores = {r["premise_code"]: r for r in context["stores"]}
    decisions = {
        (
            r["snapshot_sha256"],
            r["date"],
            int(r["premise_code"]),
            int(r["item_code"]),
            Decimal(r["price"]),
        ): r["decision"]
        for r in context["reviews"]
    }
    prior = {(r["premise_code"], r["item_code"]): float(r["price"]) for r in context["priors"]}
    members = defaultdict(list)
    for r in context["members"]:
        members[r["district_id"], r["item_code"]].append(r["premise_code"])
    accepted = defaultdict(dict)
    for r in sorted(observations, key=lambda x: (x["date"], x["premise_code"], x["item_code"])):
        d, p, i, price = r["date"], r["premise_code"], r["item_code"], float(r["price"])
        if not origin < d <= cutoff or (p, i) not in prior:
            continue
        previous = prior[p, i]
        prior[p, i] = price
        if any(current_items.get(i, {}).get(f) != old_items.get(i, {}).get(f) for f in ITEM_FIELDS):
            continue
        if any(
            current_stores.get(p, {}).get(f) != old_stores.get(p, {}).get(f) for f in STORE_FIELDS
        ):
            continue
        review = decisions.get((r["snapshot_sha256"], str(d), p, i, Decimal(str(price))))
        flagged = (
            price < refs[i] / 5
            or price > refs[i] * 5
            or price > previous * 2
            or price < previous / 2
        )
        if review == "quarantine" or (flagged and review != "accept"):
            continue
        if abs(price - round(price, 2)) > 1e-8 or price >= 1e10:
            continue
        accepted[d, i][p] = Decimal(str(price)).quantize(Decimal(".01"))
    result = {}
    for (district, item), stores in members.items():
        for d in sorted({r["date"] for r in observations if origin < r["date"] <= cutoff}):
            values = [accepted[d, item][p] for p in stores if p in accepted[d, item]]
            result[d, district, item] = (
                len(values),
                median(values)
                if len(stores) >= int(context["rules"]["minimum_comparable_premises"])
                and len(values)
                >= math.ceil(
                    float(context["rules"]["calendar_coverage_required_for_forecast_panel"])
                    * len(stores)
                )
                else None,
            )
    return result
