"""places.source / google_place_id / provider_refreshed_at, nullable name+city, trips.transport_cost

Revision ID: 0003_google_source_transport
Revises: 0002_user_is_admin
Create Date: 2026-12-02

Google data rule: a place with source='google' may only store its google_place_id,
our own category label, temporary coordinates (plus provider_refreshed_at) and our
own relationships. The CHECK constraints below make the database refuse a google row
that carries a name, address, description, image or neighborhood.

Existing rows keep working: they all become source='local'.

Downgrade: google rows have no name or city, so before name and city are made
NOT NULL again they get our own placeholder text ('Google place' / 'Unknown'),
which is not Google content. Everything else about those rows is dropped with the
columns.
"""
from alembic import op
import sqlalchemy as sa

revision = "0003_google_source_transport"
down_revision = "0002_user_is_admin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("places") as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(length=16), nullable=False, server_default="local"))
        batch_op.add_column(sa.Column("google_place_id", sa.String(length=255), nullable=True))
        batch_op.add_column(sa.Column("provider_refreshed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.alter_column("name", existing_type=sa.String(length=150), nullable=True)
        batch_op.alter_column("city", existing_type=sa.String(length=100), nullable=True)
        batch_op.create_unique_constraint("uq_places_google_place_id", ["google_place_id"])
        batch_op.create_check_constraint("ck_places_source", "source IN ('local', 'google')")
        batch_op.create_check_constraint(
            "ck_places_local_has_name", "source <> 'local' OR (name IS NOT NULL AND city IS NOT NULL)"
        )
        batch_op.create_check_constraint(
            "ck_places_google_has_id", "source <> 'google' OR google_place_id IS NOT NULL"
        )
        batch_op.create_check_constraint(
            "ck_places_google_no_content",
            "source <> 'google' OR (name IS NULL AND address IS NULL AND description IS NULL "
            "AND image_url IS NULL AND neighborhood IS NULL)",
        )
    op.add_column("trips", sa.Column("transport_cost", sa.Float(), nullable=True))


def downgrade() -> None:
    op.drop_column("trips", "transport_cost")
    with op.batch_alter_table("places") as batch_op:
        batch_op.drop_constraint("ck_places_google_no_content", type_="check")
        batch_op.drop_constraint("ck_places_local_has_name", type_="check")
        batch_op.drop_constraint("ck_places_google_has_id", type_="check")
    op.execute(
        "UPDATE places SET name = 'Google place', city = 'Unknown' WHERE source = 'google'"
    )
    with op.batch_alter_table("places") as batch_op:
        batch_op.drop_constraint("ck_places_source", type_="check")
        batch_op.drop_constraint("uq_places_google_place_id", type_="unique")
        batch_op.alter_column("name", existing_type=sa.String(length=150), nullable=False)
        batch_op.alter_column("city", existing_type=sa.String(length=100), nullable=False)
        batch_op.drop_column("provider_refreshed_at")
        batch_op.drop_column("google_place_id")
        batch_op.drop_column("source")
