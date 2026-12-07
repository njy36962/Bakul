"""Reuse reviewed product photos and chain logos in nationwide staging."""

import csv
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from sqlalchemy import select

from bakul_bijak.brands import Branch, BrandManifest, publish_brands
from bakul_bijak.config import Settings
from bakul_bijak.database import active_release, data_releases, items, make_engine, premises
from bakul_bijak.media import Binding, Manifest, publish_media
from bakul_bijak.publication import NATIONWIDE_STAGING_RULE, require_nationwide_staging_database


def main():
    settings = Settings()
    engine = make_engine(settings.database_url)
    static_root = Path("apps/web/static/media")
    try:
        with engine.connect() as connection:
            require_nationwide_staging_database(connection)
            release = connection.scalar(
                select(active_release.c.release_id)
                .join(data_releases, active_release.c.release_id == data_releases.c.id)
                .where(data_releases.c.rules_version == NATIONWIDE_STAGING_RULE)
            )
            if release is None:
                raise ValueError("Publish a nationwide staging release before importing its media")
            item_keys = set(
                connection.execute(
                    select(items.c.item_code, items.c.item, items.c.unit).where(
                        items.c.release_id == release
                    )
                ).tuples()
            )
            branch_keys = set(
                connection.execute(
                    select(
                        premises.c.premise_code,
                        premises.c.premise,
                        premises.c.address,
                        premises.c.district_id,
                    ).where(premises.c.release_id == release)
                ).tuples()
            )

        reviewed_photos = Manifest.model_validate_json(
            Path("configs/media_manifest.json").read_bytes()
        )
        nationwide_photos = Manifest.model_validate_json(
            Path("configs/nationwide_media_manifest.json").read_bytes()
        )
        reviewed_brands = BrandManifest.model_validate_json(
            Path("configs/store_brands.json").read_bytes()
        )
        direct_photos = reviewed_photos.items + nationwide_photos.items
        source_assets = {item.item_code: item.asset for item in direct_photos if item.asset}
        with Path("configs/nationwide_photo_reuse.csv").open(encoding="utf-8", newline="") as file:
            reused_photos = [
                Binding(
                    item_code=int(row["item_code"]),
                    expected_item=row["expected_item"],
                    expected_unit=row["expected_unit"],
                    asset=source_assets[int(row["source_item_code"])],
                )
                for row in csv.DictReader(file)
            ]
        with Path("configs/nationwide_store_branches.csv").open(
            encoding="utf-8", newline=""
        ) as file:
            additional_branches = [
                Branch.model_validate(
                    {
                        **row,
                        "premise_code": int(row["premise_code"]),
                        "expected_address": row["expected_address"] or None,
                        "review_note": "The source premise name identifies this retail banner.",
                    }
                )
                for row in csv.DictReader(file)
            ]
        photos = [
            item
            for item in direct_photos + reused_photos
            if item.asset is not None
            and (item.item_code, item.expected_item, item.expected_unit) in item_keys
        ]
        branches = [
            branch.model_copy(update={"reviewed_release_id": UUID(release)})
            for branch in reviewed_brands.premises + additional_branches
            if branch.chain_id is not None
            and (
                branch.premise_code,
                branch.expected_premise,
                branch.expected_address,
                branch.expected_district_id,
            )
            in branch_keys
        ]
        chain_ids = {branch.chain_id for branch in branches}
        chains = [chain for chain in reviewed_brands.chains if chain.chain_id in chain_ids]

        with TemporaryDirectory(prefix="bakul-bijak-staging-media-") as temporary:
            root = Path(temporary)
            photo_path = root / "photos.json"
            brand_path = root / "brands.json"
            photo_count = 0
            brand_counts = {"chains": 0, "mapped_premises": 0}
            if photos:
                photo_path.write_text(
                    Manifest(version=1, items=photos).model_dump_json(), encoding="utf-8"
                )
                photo_count = publish_media(
                    engine, photo_path, static_root, settings, staging_release_id=release
                )
            if branches:
                brand_path.write_text(
                    BrandManifest(version=1, chains=chains, premises=branches).model_dump_json(),
                    encoding="utf-8",
                )
                brand_counts = publish_brands(engine, brand_path, static_root)
    finally:
        engine.dispose()
    print(json.dumps({"release_id": release, "item_photos": photo_count, **brand_counts}))


if __name__ == "__main__":
    main()
