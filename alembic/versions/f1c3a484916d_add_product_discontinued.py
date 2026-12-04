"""Add a discontinued status for canonical storefront products."""

import sqlalchemy as sa
from alembic import op


revision = "f1c3a484916d"
down_revision = "doc20261201draft01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "product",
        sa.Column("is_discontinued", sa.Boolean(), server_default=sa.false(), nullable=False),
    )


def downgrade() -> None:
    op.drop_column("product", "is_discontinued")
