"""Independent reviewed retail brands; immutable price releases are untouched."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "retail_chains",
        sa.Column("chain_id", sa.String(80), primary_key=True),
        sa.Column("chain_name", sa.Text(), nullable=False),
        sa.Column("logo_asset_id", sa.UUID(as_uuid=False), sa.ForeignKey("media_assets.id")),
    )
    op.create_table(
        "premise_chains",
        sa.Column("premise_code", sa.BigInteger(), primary_key=True),
        sa.Column("expected_premise", sa.Text(), nullable=False),
        sa.Column("expected_address", sa.Text()),
        sa.Column("expected_district_id", sa.String(80), nullable=False),
        sa.Column(
            "reviewed_release_id",
            sa.UUID(as_uuid=False),
            sa.ForeignKey("data_releases.id"),
            nullable=False,
        ),
        sa.Column(
            "chain_id", sa.String(80), sa.ForeignKey("retail_chains.chain_id"), nullable=False
        ),
        sa.CheckConstraint("premise_code > 0", name="ck_premise_chains_positive_premise_code"),
    )


def downgrade():
    op.drop_table("premise_chains")
    op.drop_table("retail_chains")
