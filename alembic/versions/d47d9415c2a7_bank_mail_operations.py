"""Add the system bank notification journal. No data reprocessing on deploy."""
import sqlalchemy as sa
from alembic import op

revision = "d47d9415c2a7"
down_revision = "f1c3a484916d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "bank_mail_operation",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("fingerprint", sa.String(), unique=True, nullable=False),
        sa.Column("receipt_fingerprint", sa.String()),
        sa.Column("voided", sa.Boolean(), nullable=False),
        sa.Column("message_id", sa.String(), unique=True),
        sa.Column("direction", sa.String(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("account", sa.String()),
        sa.Column("amount", sa.Numeric(20, 2)),
        sa.Column("currency", sa.String()),
        sa.Column("counterparty", sa.String()),
        sa.Column("counterparty_unp", sa.String()),
        sa.Column("counterparty_account", sa.String()),
        sa.Column("document_number", sa.String()),
        sa.Column("purpose", sa.String()),
        sa.Column("balance_after", sa.Numeric(20, 2)),
        sa.Column("parse_error", sa.String()),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.CheckConstraint("direction IN ('income','expense')", name="ck_bank_mail_direction"),
        sa.CheckConstraint(
            "(parse_error IS NOT NULL AND amount IS NULL) OR "
            "(parse_error IS NULL AND amount IS NOT NULL AND amount > 0 AND currency IS NOT NULL)",
            name="ck_bank_mail_amount",
        ),
    )
    op.create_index("ix_bank_mail_operation_occurred_at", "bank_mail_operation", ["occurred_at"])


def downgrade() -> None:
    op.drop_table("bank_mail_operation")
