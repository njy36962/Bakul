"""Correct serving medians without changing the frozen forecasting implementation."""

from __future__ import annotations

import argparse
import hashlib
import shutil
from datetime import UTC, date, datetime
from pathlib import Path
from uuid import NAMESPACE_URL, uuid4, uuid5

import duckdb

from bakul_bijak.config import Settings
from pipelines import ingest
from pipelines.download import digest

RULES_VERSION = "pilot-prices-v2-half-sen"


def correct_release(base: Path, settings: Settings) -> Path:
    """Derive an immutable summary-only revision from a validated v1 release."""
    metadata = ingest.verify_release(base)
    if metadata["identity"]["rules_version"] != metadata["rules_version"]:
        raise ValueError("Inconsistent base release rules")
    if metadata["rules_version"] == RULES_VERSION:
        return base
    if metadata["rules_version"] != ingest.RULES_VERSION:
        raise ValueError("Unsupported base release rules")
    identity = {
        **metadata["identity"],
        "rules_version": RULES_VERSION,
        "base_release_id": base.name,
        "base_manifest_sha256": digest(base / "release.json"),
        "observation_transform_sha256": metadata["identity"]["transform_sha256"],
        "transform_sha256": digest(Path(__file__)),
        "duckdb_version": duckdb.__version__,
    }
    release_id = str(uuid5(NAMESPACE_URL, hashlib.sha256(ingest.canonical(identity)).hexdigest()))
    area = settings.release_root.resolve()
    destination = area / release_id
    if destination.exists():
        ingest.verify_release(destination)
        return destination
    stage = area / f".building-precision-{uuid4()}"
    stage.mkdir(parents=True)
    try:
        for name in metadata["artifacts"]:
            if name != "daily_item_district.parquet":
                shutil.copyfile(base / name, stage / name)
        with duckdb.connect(config={"threads": 1}) as c:
            c.execute(
                """CREATE TABLE corrected AS
                    SELECT district_id,item_code,date,
                           median(price::DECIMAL(14,3))::DECIMAL(14,3) median_price,
                           count(*) premise_count
                    FROM read_parquet(?) GROUP BY ALL ORDER BY ALL""",
                [str(stage / "published_observations.parquet")],
            )
            c.execute(
                "COPY corrected TO ? (FORMAT PARQUET)", [str(stage / "daily_item_district.parquet")]
            )
            changed, max_delta, structural_changes = c.execute(
                """SELECT count(*) FILTER (WHERE a.median_price<>b.median_price),
                          max(abs(a.median_price-b.median_price)),
                          count(*) FILTER (WHERE a.premise_count IS DISTINCT FROM b.premise_count)
                   FROM read_parquet(?) a FULL JOIN read_parquet(?) b
                   USING(district_id,item_code,date)""",
                [
                    str(base / "daily_item_district.parquet"),
                    str(stage / "daily_item_district.parquet"),
                ],
            ).fetchone()
            if structural_changes:
                raise ValueError("Base summaries require more than a precision correction")
        revised = {
            **metadata,
            "release_id": release_id,
            "rules_version": RULES_VERSION,
            "created_at_utc": datetime.now(UTC).isoformat(),
            "identity": identity,
            "summary_policy": "Exact sen observations widened before median; half-sen retained.",
            "summary_correction": {
                "base_release_id": base.name,
                "changed_daily_medians": changed,
                "maximum_absolute_change": str(max_delta),
            },
            "artifacts": {p.name: digest(p) for p in sorted(stage.iterdir())},
        }
        ingest.write_json(stage / "release.json", revised)
        if stage.resolve().parent != area or destination.resolve().parent != area:
            raise ValueError("Precision release would escape configured storage")
        try:
            stage.rename(destination)
        except FileExistsError:
            ingest.verify_release(destination)
        return destination
    finally:
        if stage.exists():
            if stage.resolve().parent != area or not stage.name.startswith(".building-precision-"):
                raise ValueError("Precision cleanup would escape configured storage")
            shutil.rmtree(stage)


def build_release(manifests: list[Path], settings: Settings, *, as_of: date | None = None) -> Path:
    return correct_release(ingest.build_release(manifests, settings, as_of=as_of), settings)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    inputs = parser.add_mutually_exclusive_group(required=True)
    inputs.add_argument("--base-release", type=Path)
    inputs.add_argument("--manifest", type=Path, action="append")
    args = parser.parse_args()
    settings = Settings()
    print(
        correct_release(args.base_release, settings)
        if args.base_release
        else build_release(args.manifest, settings)
    )


if __name__ == "__main__":
    main()
