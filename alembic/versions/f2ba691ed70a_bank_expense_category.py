"""Allow one manual category on a valid bank debit. No historical guesses."""
import sqlalchemy as sa
from alembic import op

revision = "f2ba691ed70a"
down_revision = "d47d9415c2a7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("bank_mail_operation", sa.Column("expense_category", sa.String(), nullable=True))
    op.create_check_constraint(
        "ck_bank_mail_expense_category", "bank_mail_operation",
        "expense_category IS NULL OR (direction = 'expense' AND NOT voided AND parse_error IS NULL "
        "AND expense_category IN ('taxes', 'equipment', 'materials', 'advertising', 'logistics', 'rent', "
        "'services', 'payroll', 'bank_fees', 'internal_transfer', 'other'))",
    )


def downgrade() -> None:
    op.drop_constraint("ck_bank_mail_expense_category", "bank_mail_operation", type_="check")
    op.drop_column("bank_mail_operation", "expense_category")
