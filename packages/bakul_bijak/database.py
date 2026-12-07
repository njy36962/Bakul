"""Release-scoped PostgreSQL schema and pooled connection construction."""

from __future__ import annotations

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(column_0_label)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)

source_snapshots = Table(
    "source_snapshots",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("dataset", String(40), nullable=False),
    Column("month", String(7), nullable=False),
    Column("sha256", String(64), nullable=False),
    Column("url", Text, nullable=False),
    Column("bytes", BigInteger, nullable=False),
    Column("retrieved_at", DateTime(timezone=True), nullable=False),
    Column("storage_path", Text, nullable=False),
)

data_releases = Table(
    "data_releases",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("status", String(20), nullable=False),
    Column("rules_version", String(50), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("min_observed_on", Date, nullable=False),
    Column("max_observed_on", Date, nullable=False),
    Column("row_count", Integer, nullable=False),
    Column("manifest", JSONB, nullable=False),
    Column("change_summary", JSONB, nullable=False),
    CheckConstraint("row_count > 0", name="nonempty"),
    CheckConstraint("status = 'published'", name="published_only"),
    CheckConstraint("max_observed_on >= min_observed_on", name="ordered_dates"),
)

active_release = Table(
    "active_release",
    metadata,
    Column("singleton", Integer, primary_key=True),
    Column("release_id", UUID(as_uuid=False), ForeignKey("data_releases.id"), nullable=False),
    Column("activated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("singleton = 1", name="singleton"),
)

job_runs = Table(
    "job_runs",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("job_type", String(30), nullable=False),
    Column("status", String(20), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True)),
    Column("candidate_id", UUID(as_uuid=False)),
    Column("reason", Text),
    Column("details", JSONB, nullable=False),
    CheckConstraint("status IN ('running','succeeded','failed')", name="known_status"),
)

items = Table(
    "items",
    metadata,
    Column("release_id", UUID(as_uuid=False), ForeignKey("data_releases.id"), primary_key=True),
    Column("item_code", BigInteger, primary_key=True),
    Column("item", Text, nullable=False),
    Column("unit", String(100), nullable=False),
    Column("item_group", Text, nullable=False),
    Column("item_category", Text, nullable=False),
)

districts = Table(
    "districts",
    metadata,
    Column("release_id", UUID(as_uuid=False), ForeignKey("data_releases.id"), primary_key=True),
    Column("district_id", String(80), primary_key=True),
    Column("state", Text, nullable=False),
    Column("district", Text, nullable=False),
)

premises = Table(
    "premises",
    metadata,
    Column("release_id", UUID(as_uuid=False), primary_key=True),
    Column("premise_code", BigInteger, primary_key=True),
    Column("premise", Text, nullable=False),
    Column("address", Text),
    Column("premise_type", Text),
    Column("district_id", String(80), nullable=False),
    ForeignKeyConstraint(
        ["release_id", "district_id"], ["districts.release_id", "districts.district_id"]
    ),
)

observations = Table(
    "price_observations",
    metadata,
    Column("release_id", UUID(as_uuid=False), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("premise_code", BigInteger, primary_key=True),
    Column("item_code", BigInteger, primary_key=True),
    Column("price", Numeric(12, 2), nullable=False),
    Column("snapshot_id", UUID(as_uuid=False), ForeignKey("source_snapshots.id"), nullable=False),
    ForeignKeyConstraint(
        ["release_id", "premise_code"], ["premises.release_id", "premises.premise_code"]
    ),
    ForeignKeyConstraint(["release_id", "item_code"], ["items.release_id", "items.item_code"]),
    CheckConstraint(
        "price > 0 AND price < 'Infinity'::numeric AND price <> 'NaN'::numeric",
        name="finite_positive_price",
    ),
)
Index(
    "ix_observation_item_date",
    observations.c.release_id,
    observations.c.item_code,
    observations.c.date,
)
Index(
    "ix_observation_latest",
    observations.c.release_id,
    observations.c.premise_code,
    observations.c.item_code,
    observations.c.date.desc(),
)
Index("ix_premise_district", premises.c.release_id, premises.c.district_id)

daily_summaries = Table(
    "daily_item_district",
    metadata,
    Column("release_id", UUID(as_uuid=False), primary_key=True),
    Column("district_id", String(80), primary_key=True),
    Column("item_code", BigInteger, primary_key=True),
    Column("date", Date, primary_key=True),
    Column("median_price", Numeric(14, 3), nullable=False),
    Column("premise_count", Integer, nullable=False),
    ForeignKeyConstraint(
        ["release_id", "district_id"], ["districts.release_id", "districts.district_id"]
    ),
    ForeignKeyConstraint(["release_id", "item_code"], ["items.release_id", "items.item_code"]),
    CheckConstraint("premise_count > 0", name="positive_count"),
    CheckConstraint(
        "median_price > 0 AND median_price < 'Infinity'::numeric "
        "AND median_price <> 'NaN'::numeric",
        name="finite_positive_median",
    ),
)


media_assets = Table(
    "media_assets",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("metadata", JSONB, nullable=False),
)

item_media = Table(
    "item_media",
    metadata,
    Column("item_code", BigInteger, primary_key=True),
    Column("expected_item", Text, nullable=False),
    Column("expected_unit", String(100), nullable=False),
    Column("asset_id", UUID(as_uuid=False), ForeignKey("media_assets.id"), nullable=False),
    CheckConstraint("item_code > 0", name="positive_item_code"),
)

retail_chains = Table(
    "retail_chains",
    metadata,
    Column("chain_id", String(80), primary_key=True),
    Column("chain_name", Text, nullable=False),
    Column("logo_asset_id", UUID(as_uuid=False), ForeignKey("media_assets.id")),
)

premise_chains = Table(
    "premise_chains",
    metadata,
    Column("premise_code", BigInteger, primary_key=True),
    Column("expected_premise", Text, nullable=False),
    Column("expected_address", Text),
    Column("expected_district_id", String(80), nullable=False),
    Column(
        "reviewed_release_id", UUID(as_uuid=False), ForeignKey("data_releases.id"), nullable=False
    ),
    Column("chain_id", String(80), ForeignKey("retail_chains.chain_id"), nullable=False),
    CheckConstraint("premise_code > 0", name="positive_premise_code"),
)


premise_location_reviews = Table(
    "premise_location_reviews",
    metadata,
    Column("id", UUID(as_uuid=False), primary_key=True),
    Column("premise_code", BigInteger, nullable=False),
    Column("reviewed_release_id", UUID(as_uuid=False), nullable=False),
    Column("supersedes_review_id", UUID(as_uuid=False), ForeignKey("premise_location_reviews.id")),
    Column("status", String(16), nullable=False),
    Column("latitude", Numeric(9, 6)),
    Column("longitude", Numeric(10, 6)),
    Column("reviewed_on", Date),
    Column("record", JSONB, nullable=False),
    Column("imported_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("id", "premise_code"),
    ForeignKeyConstraint(
        ["reviewed_release_id", "premise_code"], ["premises.release_id", "premises.premise_code"]
    ),
    CheckConstraint("status IN ('pending','verified','estimated','rejected')", name="known_status"),
    CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="coordinate_pair"),
    CheckConstraint(
        "latitude IS NULL OR (latitude BETWEEN 0 AND 8 AND longitude BETWEEN 99 AND 120)",
        name="malaysia_envelope",
    ),
    CheckConstraint(
        "status NOT IN ('verified','estimated') "
        "OR (latitude IS NOT NULL AND reviewed_on IS NOT NULL)",
        name="usable_coordinates",
    ),
)

premise_locations = Table(
    "premise_locations",
    metadata,
    Column("premise_code", BigInteger, primary_key=True),
    Column("review_id", UUID(as_uuid=False), nullable=False),
    ForeignKeyConstraint(
        ["review_id", "premise_code"],
        ["premise_location_reviews.id", "premise_location_reviews.premise_code"],
    ),
)


def make_engine(url: str):
    if not url.startswith("postgresql+psycopg://"):
        raise ValueError("Bakul Bijak serving requires PostgreSQL with the psycopg driver")
    return create_engine(
        url,
        pool_pre_ping=True,
        pool_size=5,
        max_overflow=5,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )
