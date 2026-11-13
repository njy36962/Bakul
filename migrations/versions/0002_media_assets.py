"""Independent image metadata and guarded exact-item bindings; no image binaries."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "media_assets",
        sa.Column("id", sa.UUID(as_uuid=False), nullable=False),
        sa.Column("metadata", JSONB, nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_media_assets"),
    )
    op.create_table(
        "item_media",
        sa.Column("item_code", sa.BigInteger(), nullable=False),
        sa.Column("expected_item", sa.Text(), nullable=False),
        sa.Column("expected_unit", sa.String(100), nullable=False),
        sa.Column("asset_id", sa.UUID(as_uuid=False), nullable=False),
        sa.PrimaryKeyConstraint("item_code", name="pk_item_media"),
        sa.ForeignKeyConstraint(
            ["asset_id"], ["media_assets.id"], name="fk_item_media_asset_id_media_assets"
        ),
        sa.CheckConstraint("item_code > 0", name="ck_item_media_positive_item_code"),
    )


def downgrade():
    op.drop_table("item_media")
    op.drop_table("media_assets")
