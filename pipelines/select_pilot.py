"""Select a provisional, coverage-ranked pilot from an audit's exported evidence."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path

import yaml

from pipelines.download import digest


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, default=Path("data/audit/2026-10"))
    parser.add_argument("--output", type=Path, default=Path("configs/pilot.yaml"))
    args = parser.parse_args()
    summary = json.loads((args.audit / "summary.json").read_text(encoding="utf-8"))
    districts = read_csv(args.audit / "district_coverage.csv")[:2]
    if len(districts) != 2:
        raise ValueError("Need at least two audited districts")
    keys = [(d["state"], d["district"]) for d in districts]
    metrics = read_csv(args.audit / "item_district_coverage.csv")
    by_district = [
        {
            int(r["item_code"]): r
            for r in metrics
            if (r["state"], r["district"]) == key and r["comparison_candidate"] == "True"
        }
        for key in keys
    ]
    common = set(by_district[0]) & set(by_district[1])
    ranking = sorted(
        common, key=lambda i: (-min(int(d[i]["stable_premises"]) for d in by_district), i)
    )
    catalogue = {int(i["item_code"]): i for i in read_csv(args.audit / "lookup_item.csv")}
    selected, categories = [], set()
    for code in ranking:
        category = catalogue[code]["item_category"]
        if category not in categories:
            selected.append(code)
            categories.add(category)
    if len(selected) > 25:
        raise ValueError("More category anchors than the pilot item limit; review scope")
    for code in ranking:
        if len(selected) == 25:
            break
        if code not in selected:
            selected.append(code)
    if len(selected) != 25:
        raise ValueError("Insufficient jointly eligible items for a 25-item pilot")
    config = {
        "version": 1,
        "status": "provisional_comparison_pilot",
        "audit_month": summary["month"],
        "decision_date": "2026-11-12",
        "methodology": "docs/DATA_COVERAGE_REPORT.md",
        "sources": {s["dataset"]: s["sha256"] for s in summary["source_manifest"]["sources"]},
        "geography_ids": "Project-managed IDs; state/district labels are exact lookup values.",
        "district_selection": (
            "Top two by candidate items, then stable store/item pairs, then labels"
        ),
        "item_selection": (
            "Common candidates ranked by weakest-district stable premise count, then item_code; "
            "best item per source category first, then fill to 25 in ranking order"
        ),
        "rules": {
            "freshness_max_age_calendar_days_inclusive": 3,
            "minimum_comparable_premises": 3,
            "minimum_source_day_store_coverage": 0.8,
            "minimum_source_days_with_three_same_day_premises": 0.8,
            "calendar_coverage_required_for_forecast_panel": 0.8,
            "forecast_panel_history_days": 90,
            "forecast_enabled": False,
            "flagged_positive_price_action": "Require review before publishing rankings",
            "unknown_identity_action": "quarantine",
            "conflicting_key_action": "quarantine_entire_key",
        },
        "limitations": [
            "One source month only; no historical forecast eligibility established.",
            f"{len(summary['missing_dates'])} missing national calendar dates; do not fill gaps.",
            "Selection uses this entire snapshot and is descriptive; not a backtest panel.",
            "Price flags need review; no production publication is authorized by this config.",
        ],
        "districts": [
            {"id": f"pilot-district-{n}", "state": d["state"], "district": d["district"]}
            for n, d in enumerate(districts, 1)
        ],
        "items": [
            {
                "item_code": code,
                "item": catalogue[code]["item"],
                "unit": catalogue[code]["unit"],
                "item_category": catalogue[code]["item_category"],
            }
            for code in sorted(selected)
        ],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        yaml.safe_dump(config, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    print(f"Selected {keys}, {len(selected)} exact items, {len(categories)} categories")
    print(f"Config: {args.output}, sha256={digest(args.output)}")


if __name__ == "__main__":
    main()
