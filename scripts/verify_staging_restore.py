"""Check a staging restore and its separately retained active-release files."""

import argparse
import json
import os
import re
import shutil
from datetime import date
from pathlib import Path

from sqlalchemy import text
from starlette.testclient import TestClient

from bakul_core.config import Settings
from bakul_core.database import make_engine
from pipelines import ingest
from pipelines.download import digest
from services.api.app import create_app

RELEASE_ROOT = Path("data/nationwide-staging/releases")
EVIDENCE_ROOT = Path("data/locations/evidence")


def database_state(engine):
    with engine.connect() as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY"))
        release, activated, metadata = session.execute(
            text("""
            SELECT id,activated_at,manifest
            FROM data_releases JOIN active_release ON release_id=id
        """)
        ).one()
        data = dict(
            session.execute(
                text("""
            SELECT 'all_prices',count(*) FROM price_observations
            UNION ALL SELECT 'retained_releases',count(*) FROM data_releases
            UNION ALL SELECT 'active_prices',count(*)
                FROM price_observations JOIN active_release USING(release_id)
            UNION ALL SELECT 'active_premises',count(*)
                FROM premises JOIN active_release USING(release_id)
        """)
            ).all()
        )
        decisions = session.execute(
            text("""
            SELECT l.premise_code,r.id::text,r.status,r.record
            FROM premise_locations l JOIN premise_location_reviews r ON r.id=l.review_id
            ORDER BY l.premise_code
        """)
        ).all()
        evidence = session.scalars(
            text("""
            SELECT DISTINCT record->>'evidence_sha256'
            FROM premise_location_reviews
            WHERE record->>'evidence_sha256' IS NOT NULL ORDER BY 1
        """)
        ).all()
        if data["active_prices"] != metadata["counts"]["published_observations"]:
            raise ValueError("Active price count disagrees with the release manifest")
    return metadata, (str(release), activated, data, decisions, evidence)


def check_files(root, destination, metadata, evidence):
    release = RELEASE_ROOT / metadata["release_id"]
    if ingest.verify_release(root / release) != metadata:
        raise ValueError("Retained release metadata differs from the restored database")
    paths = {release / name: sha for name, sha in metadata["artifacts"].items()}
    paths[release / "release.json"] = digest(root / release / "release.json")
    for source in metadata["sources"]:
        paths[Path(source["path"])] = source["sha256"]
    for sha in evidence:
        if not re.fullmatch("[a-f0-9]{64}", sha):
            raise ValueError("Invalid evidence hash in database")
        paths[EVIDENCE_ROOT / sha] = sha
    for path, sha in paths.items():
        original = (root / path).resolve()
        if not original.is_relative_to(root.resolve()) or digest(original) != sha:
            raise ValueError(f"File outside archive or hash mismatch: {path}")
        if destination:
            target = (destination / path).resolve()
            if not target.is_relative_to(destination.resolve()):
                raise ValueError(f"Restore path would escape its directory: {path}")
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)
            if digest(target) != sha:
                raise ValueError(f"Copied file failed verification: {path}")
    return {
        "release_files": len(metadata["artifacts"]) + 1,
        "source_files": len(metadata["sources"]),
        "store_evidence_files": len(evidence),
    }


def shopping_snapshot(engine, day):
    def request(method, path, **kwargs):
        response = client.request(method, "/api/v1/" + path, **kwargs)
        response.raise_for_status()
        return response.json()

    with TestClient(create_app(engine=engine, today=lambda: day)) as client:
        snapshot = {}
        areas = request("GET", "locations")["state_areas"]
        johor = next(area["district_id"] for area in areas if area["state"] == "Johor")
        for district in ("pilot-district-1", "pilot-district-2", johor):
            key = {"district": district, "as_of": day.isoformat()}
            prices = request("GET", "items/1/prices", params=key)
            if not prices["prices"]:
                raise ValueError(f"Choose an as-of date with fresh chicken prices in {district}")
            snapshot[district] = {
                "catalogue": request("GET", "items", params={**key, "q": "AYAM BERSIH"}),
                "prices": prices,
                "basket": request(
                    "POST",
                    "basket/compare",
                    json={
                        **key,
                        "items": [{"item_code": 1, "quantity": "1"}],
                    },
                ),
                "map": request("GET", "store-locations", params={"district": district}),
            }
        return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--as-of", type=date.fromisoformat, required=True)
    parser.add_argument("--files-root", type=Path, required=True)
    parser.add_argument("--copy-to", type=Path)
    parser.add_argument("--compare-live", action="store_true")
    args = parser.parse_args()
    if args.copy_to and args.copy_to.exists():
        parser.error("--copy-to must be a new directory")
    restored = make_engine(os.environ["BAKUL_RESTORE_DATABASE_URL"])
    live = None
    try:
        if not restored.url.database.startswith("bakul_restore_"):
            raise ValueError("Point BAKUL_RESTORE_DATABASE_URL at a disposable bakul_restore_* DB")
        metadata, (release_id, activation, counts, decisions, evidence) = database_state(restored)
        files = check_files(args.files_root, args.copy_to, metadata, evidence)
        if args.compare_live:
            live = make_engine(Settings().database_url)
            if live.url.database != "bakul_nationwide_staging":
                raise ValueError("Point BAKUL_DATABASE_URL at the original staging database")
            if database_state(live) != (
                metadata,
                (release_id, activation, counts, decisions, evidence),
            ):
                raise ValueError("Original and restored release or location decisions differ")
            if shopping_snapshot(live, args.as_of) != shopping_snapshot(restored, args.as_of):
                raise ValueError("Original and restored API responses differ")
        print(
            json.dumps(
                {
                    "release_id": release_id,
                    "activation": activation.isoformat(),
                    **counts,
                    **files,
                    "current_store_decisions": len(decisions),
                    "compared_original_database_and_api": args.compare_live,
                },
                indent=2,
            )
        )
    finally:
        restored.dispose()
        if live:
            live.dispose()


if __name__ == "__main__":
    main()
