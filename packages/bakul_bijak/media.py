"""Reviewed asset metadata, deterministic identities and local media publication."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from uuid import NAMESPACE_URL, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from bakul_bijak.config import Settings, load_pilot
from bakul_bijak.database import data_releases, item_media, items, make_engine, media_assets
from bakul_bijak.publication import NATIONWIDE_STAGING_RULE, require_nationwide_staging_database

PRICECATCHER_PHOTO_PERMISSION = "KPDN permission for Bakul"
PRICECATCHER_PHOTO_ROOT = "https://myharga.kpdn.gov.my/myharga/mobile/apps/"


class Variant(BaseModel):
    model_config = ConfigDict(extra="forbid")
    object_key: str = Field(pattern=r"^items/[0-9]+/[a-f0-9]{16}/[0-9]+-[a-f0-9]{12}\.webp$")
    width: int = Field(ge=1, le=800)
    height: int = Field(ge=1, le=4000)
    bytes: int = Field(gt=0, le=500_000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


class Asset(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["illustrative_photo"] = "illustrative_photo"
    alt: str = Field(min_length=1, max_length=500)
    title: str = Field(min_length=1, max_length=500)
    author: str = Field(min_length=1, max_length=2000)
    source_url: str
    license_name: str = Field(min_length=1, max_length=100)
    license_url: str
    changes: str = Field(min_length=1, max_length=500)
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewed_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    review_note: str = Field(min_length=1, max_length=2000)
    variants: list[Variant] = Field(min_length=1, max_length=3)

    @field_validator("alt", "title", "author", "changes", "review_note")
    @classmethod
    def plain_text(cls, value):
        if "<" in value or ">" in value:
            raise ValueError("Asset display text must not contain HTML")
        return value

    @field_validator("source_url", "license_url")
    @classmethod
    def safe_url(cls, value):
        parsed = urlsplit(value)
        if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
            raise ValueError("Attribution URLs must be HTTPS without credentials")
        return value

    def validate_licence(self):
        allowed = {
            "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
            "CC BY 2.5": "https://creativecommons.org/licenses/by/2.5/",
            "CC BY 3.0": "https://creativecommons.org/licenses/by/3.0/",
            "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
            "CC BY-SA 2.0": "https://creativecommons.org/licenses/by-sa/2.0/",
            "CC BY-SA 2.5": "https://creativecommons.org/licenses/by-sa/2.5/",
            "CC BY-SA 3.0": "https://creativecommons.org/licenses/by-sa/3.0/",
            "CC BY-SA 4.0": "https://creativecommons.org/licenses/by-sa/4.0/",
            "CC0": "https://creativecommons.org/publicdomain/zero/1.0/",
            "Public domain": "https://creativecommons.org/publicdomain/mark/1.0/",
            "Unsplash License": "https://unsplash.com/license",
            PRICECATCHER_PHOTO_PERMISSION: "https://pricecatcher.kpdn.gov.my/portal/terms",
        }
        if allowed.get(self.license_name) != self.license_url:
            raise ValueError("Unsupported or inconsistent reviewed licence")

    @model_validator(mode="after")
    def licence_and_variants(self):
        self.validate_licence()
        widths = [v.width for v in self.variants]
        if widths != sorted(set(widths)):
            raise ValueError("Variants must have unique ascending widths")
        return self

    @property
    def asset_id(self):
        payload = json.dumps(self.model_dump(), sort_keys=True, separators=(",", ":"))
        return str(
            uuid5(NAMESPACE_URL, "bakul:media:" + hashlib.sha256(payload.encode()).hexdigest())
        )

    def public(self, base_url):
        return {
            "asset_id": self.asset_id,
            **self.model_dump(
                include={
                    "kind",
                    "alt",
                    "title",
                    "author",
                    "source_url",
                    "license_name",
                    "license_url",
                    "changes",
                }
            ),
            "variants": [
                {"url": base_url + v.object_key, "width": v.width, "height": v.height}
                for v in self.variants
            ],
        }


class Binding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_code: int = Field(gt=0)
    expected_item: str
    expected_unit: str
    asset: Asset | None
    fallback_reason: str | None = None

    @model_validator(mode="after")
    def pricecatcher_photo_matches_item_code(self):
        if self.asset and self.asset.license_name == PRICECATCHER_PHOTO_PERMISSION:
            if self.asset.source_url != f"{PRICECATCHER_PHOTO_ROOT}{self.item_code}.png":
                raise ValueError("KPDN photo URL must match the exact item code")
        return self


class Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    items: list[Binding] = Field(min_length=1, max_length=2000)

    @model_validator(mode="after")
    def unique_items(self):
        codes = [i.item_code for i in self.items]
        if len(set(codes)) != len(codes):
            raise ValueError("Duplicate item media binding")
        if any(i.asset is None and not i.fallback_reason for i in self.items):
            raise ValueError("Missing assets require a fallback reason")
        return self


def publish_media(
    engine, manifest_path: Path, static_root: Path, settings: Settings, *, staging_release_id=None
):
    manifest = Manifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    if staging_release_id is None:
        identities = {(i.item_code, i.item, i.unit) for i in load_pilot(settings.pilot_path).items}
    else:
        with engine.connect() as connection:
            require_nationwide_staging_database(connection)
            identities = set(
                connection.execute(
                    select(items.c.item_code, items.c.item, items.c.unit)
                    .join(data_releases, items.c.release_id == data_releases.c.id)
                    .where(
                        items.c.release_id == staging_release_id,
                        data_releases.c.rules_version == NATIONWIDE_STAGING_RULE,
                    )
                ).tuples()
            )
    for binding in manifest.items:
        if (binding.item_code, binding.expected_item, binding.expected_unit) not in identities:
            raise ValueError("Media binding does not match the approved exact item identity")
        if not binding.asset:
            continue
        for variant in binding.asset.variants:
            path = (static_root / variant.object_key).resolve()
            if not path.is_relative_to(static_root.resolve()):
                raise ValueError("Media path escapes its static root")
            data = path.read_bytes()
            if len(data) != variant.bytes or hashlib.sha256(data).hexdigest() != variant.sha256:
                raise ValueError("Media variant does not match reviewed bytes")
            if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
                raise ValueError("Reviewed variant must be a WebP image")
    with engine.begin() as connection:
        for binding in manifest.items:
            if binding.asset:
                asset = binding.asset
                connection.execute(
                    insert(media_assets)
                    .values(
                        id=asset.asset_id,
                        metadata=asset.model_dump(),
                    )
                    .on_conflict_do_nothing(index_elements=["id"])
                )
                connection.execute(
                    insert(item_media)
                    .values(
                        item_code=binding.item_code,
                        expected_item=binding.expected_item,
                        expected_unit=binding.expected_unit,
                        asset_id=asset.asset_id,
                    )
                    .on_conflict_do_update(
                        index_elements=["item_code"],
                        set_={
                            "expected_item": binding.expected_item,
                            "expected_unit": binding.expected_unit,
                            "asset_id": asset.asset_id,
                        },
                    )
                )
            else:
                connection.execute(
                    delete(item_media).where(item_media.c.item_code == binding.item_code)
                )
    return sum(i.asset is not None for i in manifest.items)


def read_media(connection, identities, base_url):
    """Batch lookup and strict identity guard; malformed optional media stays absent."""
    from pydantic import ValidationError

    codes = [i["item_code"] for i in identities]
    if not codes:
        return {}
    rows = (
        connection.execute(
            select(item_media, media_assets.c.metadata)
            .join(media_assets, item_media.c.asset_id == media_assets.c.id)
            .where(item_media.c.item_code.in_(codes))
        )
        .mappings()
        .all()
    )
    expected = {i["item_code"]: (i["item"], i["unit"]) for i in identities}
    result = {}
    for row in rows:
        if expected[row["item_code"]] != (row["expected_item"], row["expected_unit"]):
            continue
        try:
            asset = Asset.model_validate(row["metadata"])
            if asset.asset_id == row["asset_id"]:
                result[row["item_code"]] = asset.public(base_url)
        except ValidationError:
            continue
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Publish reviewed local media metadata; never price data"
    )
    parser.add_argument("--manifest", type=Path, default=Path("configs/media_manifest.json"))
    parser.add_argument("--static-root", type=Path, default=Path("apps/web/static/media"))
    args = parser.parse_args()
    settings = Settings()
    engine = make_engine(settings.database_url)
    try:
        count = publish_media(engine, args.manifest, args.static_root, settings)
        print(f"Published {count} reviewed item images")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
