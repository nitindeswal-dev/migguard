"""Sample unsafe Alembic migration with zero-downtime hazards."""

import sqlalchemy as sa
from alembic import op

revision = "001_unsafe"
down_revision = None


def upgrade() -> None:
    # MG001: Missing postgresql_concurrently=True
    op.create_index("idx_users_org_id", "users", ["org_id"])

    # MG002: NOT NULL column added without server_default
    op.add_column("users", sa.Column("phone", sa.String(length=32), nullable=False))

    # MG003: Changing column type triggers table rewrite
    op.alter_column("orders", "amount_cents", type_=sa.BigInteger())

    # MG005: Destructive column drop
    op.drop_column("users", "legacy_code")

    # MG007: Raw SQL executed via op.execute
    op.execute("LOCK TABLE orders IN ACCESS EXCLUSIVE MODE;")


def downgrade() -> None:
    op.drop_index("idx_users_org_id", table_name="users")
