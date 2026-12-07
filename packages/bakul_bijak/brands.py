"""Reviewed chain identities and logos, independent of immutable price releases."""

import argparse
import hashlib
from pathlib import Path
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert

from bakul_bijak.config import Settings
from bakul_bijak.database import make_engine, media_assets, premise_chains, premises, retail_chains
from bakul_bijak.media import Asset, Variant


class LogoVariant(Variant):
    object_key: str = Field(pattern=r"^chains/[a-z0-9-]+/[a-f0-9]{16}/[0-9]+-[a-f0-9]{12}\.webp$")


class LogoAsset(Asset):
    kind: Literal["retail_chain_logo"] = "retail_chain_logo"
    trademark_notice: str = Field(min_length=1, max_length=500)
    variants: list[LogoVariant] = Field(min_length=1, max_length=2)

    def validate_licence(self):
        if self.license_name == "Retailer artwork":
            if self.license_url != self.source_url:
                raise ValueError("Retailer artwork attribution must link to its source")
            return
        super().validate_licence()

    def public(self, base_url):
        return {**super().public(base_url), "trademark_notice": self.trademark_notice}


class Chain(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chain_id: str = Field(pattern=r"^[a-z0-9-]{1,80}$")
    chain_name: str = Field(min_length=1, max_length=200, pattern=r"^[^<>]+$")
    logo: LogoAsset | None
    fallback_reason: str | None = None


class Branch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    premise_code: int = Field(strict=True, gt=0)
    expected_premise: str
    expected_address: str | None
    expected_district_id: str
    reviewed_release_id: UUID
    chain_id: str | None
    review_note: str = Field(min_length=1, max_length=2000)


class BrandManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    chains: list[Chain] = Field(max_length=100)
    premises: list[Branch] = Field(min_length=1, max_length=10000)

    @model_validator(mode="after")
    def reviewed_mappings(self):
        ids = [chain.chain_id for chain in self.chains]
        codes = [branch.premise_code for branch in self.premises]
        if len(set(ids)) != len(ids) or len(set(codes)) != len(codes):
            raise ValueError("Duplicate chain or premise binding")
        for chain in self.chains:
            if chain.logo is None and not chain.fallback_reason:
                raise ValueError("Unavailable logos require a reviewed fallback reason")
            if chain.logo and any(
                not v.object_key.startswith(f"chains/{chain.chain_id}/")
                for v in chain.logo.variants
            ):
                raise ValueError("Logo object key belongs to another chain")
        if any(
            branch.chain_id is not None and branch.chain_id not in ids for branch in self.premises
        ):
            raise ValueError("Unknown chain in premise binding")
        return self


def publish_brands(engine, manifest_path: Path, static_root: Path):
    manifest = BrandManifest.model_validate_json(manifest_path.read_text(encoding="utf-8"))
    for chain in manifest.chains:
        if chain.logo is None:
            continue
        for variant in chain.logo.variants:
            path = (static_root / variant.object_key).resolve()
            if not path.is_relative_to(static_root.resolve()):
                raise ValueError("Logo path escapes static root")
            data = path.read_bytes()
            if len(data) != variant.bytes or hashlib.sha256(data).hexdigest() != variant.sha256:
                raise ValueError("Logo variant does not match reviewed bytes")
            if not (data[:4] == b"RIFF" and data[8:12] == b"WEBP"):
                raise ValueError("Logo variant must be WebP")
    with engine.begin() as connection:
        # Validate every binding against its exact reviewed source before any write.
        for branch in manifest.premises:
            row = (
                connection.execute(
                    select(premises).where(
                        premises.c.release_id == str(branch.reviewed_release_id),
                        premises.c.premise_code == branch.premise_code,
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is None or (row["premise"], row["address"], row["district_id"]) != (
                branch.expected_premise,
                branch.expected_address,
                branch.expected_district_id,
            ):
                raise ValueError(
                    f"Premise {branch.premise_code} does not match reviewed source identity"
                )
        for chain in manifest.chains:
            if chain.logo:
                connection.execute(
                    insert(media_assets)
                    .values(id=chain.logo.asset_id, metadata=chain.logo.model_dump())
                    .on_conflict_do_nothing(index_elements=["id"])
                )
            values = {
                "chain_id": chain.chain_id,
                "chain_name": chain.chain_name,
                "logo_asset_id": chain.logo.asset_id if chain.logo else None,
            }
            connection.execute(
                insert(retail_chains)
                .values(**values)
                .on_conflict_do_update(index_elements=["chain_id"], set_=values)
            )
        for branch in manifest.premises:
            if branch.chain_id is None:
                connection.execute(
                    delete(premise_chains).where(
                        premise_chains.c.premise_code == branch.premise_code
                    )
                )
                continue
            values = branch.model_dump(exclude={"review_note"}, mode="json")
            connection.execute(
                insert(premise_chains)
                .values(**values)
                .on_conflict_do_update(index_elements=["premise_code"], set_=values)
            )
    return {
        "chains": len(manifest.chains),
        "mapped_premises": sum(b.chain_id is not None for b in manifest.premises),
    }


def read_chains(connection, release_id, codes, base_url):
    """One bounded batch; exact identity guards apply even to historical releases."""
    if not codes:
        return {}
    rows = (
        connection.execute(
            select(
                premises.c.premise_code,
                premises.c.premise,
                premises.c.address,
                premises.c.district_id,
                premise_chains,
                retail_chains.c.chain_name,
                retail_chains.c.logo_asset_id,
                media_assets.c.metadata,
            )
            .join(premise_chains, premises.c.premise_code == premise_chains.c.premise_code)
            .join(retail_chains, premise_chains.c.chain_id == retail_chains.c.chain_id)
            .outerjoin(media_assets, retail_chains.c.logo_asset_id == media_assets.c.id)
            .where(premises.c.release_id == release_id, premises.c.premise_code.in_(codes))
        )
        .mappings()
        .all()
    )
    result = {}
    for row in rows:
        if (row["premise"], row["address"], row["district_id"]) != (
            row["expected_premise"],
            row["expected_address"],
            row["expected_district_id"],
        ):
            continue
        logo = None
        try:
            asset = LogoAsset.model_validate(row["metadata"])
            if asset.asset_id == row["logo_asset_id"] and all(
                variant.object_key.startswith(f"chains/{row['chain_id']}/")
                for variant in asset.variants
            ):
                logo = asset.public(base_url)
        except ValidationError:
            pass
        result[row["premise_code"]] = {
            "chain_id": row["chain_id"],
            "chain_name": row["chain_name"],
            "logo": logo,
        }
    return result


def main():
    parser = argparse.ArgumentParser(
        description="Publish reviewed retail chain metadata, never prices"
    )
    parser.add_argument("--manifest", type=Path, default=Path("configs/store_brands.json"))
    parser.add_argument("--static-root", type=Path, default=Path("apps/web/static/media"))
    args = parser.parse_args()
    engine = make_engine(Settings().database_url)
    try:
        print(publish_brands(engine, args.manifest, args.static_root))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
