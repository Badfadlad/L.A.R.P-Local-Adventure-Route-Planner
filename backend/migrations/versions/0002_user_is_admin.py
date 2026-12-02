"""users.is_admin flag for admin-only place management

Revision ID: 0002_user_is_admin
Revises: 0001_baseline
Create Date: 2026-12-01
"""
from alembic import op
import sqlalchemy as sa

revision = "0002_user_is_admin"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Plain ADD COLUMN (no table rebuild), so existing rows are never touched.
    op.add_column("users", sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("is_admin")
