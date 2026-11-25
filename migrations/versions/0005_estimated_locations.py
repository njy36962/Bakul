"""Allow approximate location decisions alongside verified branch pins."""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

TABLE = "premise_location_reviews"


def upgrade():
    op.drop_constraint(op.f("ck_premise_location_reviews_known_status"), TABLE, type_="check")
    op.drop_constraint(
        op.f("ck_premise_location_reviews_verified_coordinates"), TABLE, type_="check"
    )
    op.create_check_constraint(
        "known_status", TABLE, "status IN ('pending','verified','estimated','rejected')"
    )
    op.create_check_constraint(
        "usable_coordinates",
        TABLE,
        "status NOT IN ('verified','estimated') "
        "OR (latitude IS NOT NULL AND reviewed_on IS NOT NULL)",
    )


def downgrade():
    op.drop_constraint(op.f("ck_premise_location_reviews_known_status"), TABLE, type_="check")
    op.drop_constraint(op.f("ck_premise_location_reviews_usable_coordinates"), TABLE, type_="check")
    # Keep immutable review IDs intact. Roll back the app with a pre-migration data backup.
    op.create_check_constraint("known_status", TABLE, "status IN ('pending','verified','rejected')")
    op.create_check_constraint(
        "verified_coordinates",
        TABLE,
        "status <> 'verified' OR (latitude IS NOT NULL AND reviewed_on IS NOT NULL)",
    )
