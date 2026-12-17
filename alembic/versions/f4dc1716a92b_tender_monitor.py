"""Persist tender feed health and replay progress on the existing singleton."""

from alembic import op
import sqlalchemy as sa


revision = "f4dc1716a92b"
down_revision = "a6b7218e4fd3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("tender_market_checkpoint", sa.Column("monitor", sa.JSON(), nullable=False, server_default="{}"))


def downgrade() -> None:
    op.drop_column("tender_market_checkpoint", "monitor")
