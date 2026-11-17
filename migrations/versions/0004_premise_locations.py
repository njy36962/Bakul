"""Audited location decisions and exact-branch current pointers, separate from prices."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "premise_location_reviews",
        sa.Column("id", sa.UUID(as_uuid=False), primary_key=True),
        sa.Column("premise_code", sa.BigInteger(), nullable=False),
        sa.Column("reviewed_release_id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column(
            "supersedes_review_id",
            sa.UUID(as_uuid=False),
            sa.ForeignKey("premise_location_reviews.id"),
        ),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("latitude", sa.Numeric(9, 6)),
        sa.Column("longitude", sa.Numeric(10, 6)),
        sa.Column("reviewed_on", sa.Date()),
        sa.Column("record", JSONB, nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("id", "premise_code"),
        sa.ForeignKeyConstraint(
            ["reviewed_release_id", "premise_code"],
            ["premises.release_id", "premises.premise_code"],
        ),
        sa.CheckConstraint("status IN ('pending','verified','rejected')", name="known_status"),
        sa.CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="coordinate_pair"),
        sa.CheckConstraint(
            "latitude IS NULL OR (latitude BETWEEN 0 AND 8 AND longitude BETWEEN 99 AND 120)",
            name="malaysia_envelope",
        ),
        sa.CheckConstraint(
            "status <> 'verified' OR (latitude IS NOT NULL AND reviewed_on IS NOT NULL)",
            name="verified_coordinates",
        ),
    )
    op.create_table(
        "premise_locations",
        sa.Column("premise_code", sa.BigInteger(), primary_key=True),
        sa.Column("review_id", sa.UUID(as_uuid=False), nullable=False),
        sa.ForeignKeyConstraint(
            ["review_id", "premise_code"],
            ["premise_location_reviews.id", "premise_location_reviews.premise_code"],
        ),
    )


def downgrade():
    op.drop_table("premise_locations")
    op.drop_table("premise_location_reviews")
