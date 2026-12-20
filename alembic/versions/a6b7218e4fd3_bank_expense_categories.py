"""Extend the bank expense check without rewriting journal entries."""
from alembic import op

revision = "a6b7218e4fd3"
down_revision = "f2ba691ed70a"
branch_labels = None
depends_on = None

_PREVIOUS = (
    "taxes", "equipment", "materials", "advertising", "logistics", "rent",
    "services", "payroll", "bank_fees", "internal_transfer", "other",
)
_CHECK = "ck_bank_mail_expense_category"
_TABLE = "bank_mail_operation"


def _replace_check(categories: tuple[str, ...]) -> None:
    op.drop_constraint(_CHECK, _TABLE, type_="check")
    op.create_check_constraint(
        _CHECK, _TABLE,
        "expense_category IS NULL OR (direction = 'expense' AND NOT voided AND parse_error IS NULL "
        f"AND expense_category IN {categories})",
    )


def upgrade() -> None:
    _replace_check(_PREVIOUS + ("fuel", "fszn", "owner_draw"))


def downgrade() -> None:
    # PostgreSQL rejects the old check transactionally if any new tag is still in use.
    _replace_check(_PREVIOUS)
