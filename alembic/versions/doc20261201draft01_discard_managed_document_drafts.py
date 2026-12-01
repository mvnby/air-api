"""Retain discarded native draft history without reusing reservations."""

import sqlalchemy as sa
from alembic import op

revision = "doc20261201draft01"
down_revision = "bot20261127review01"
branch_labels = None
depends_on = None

CONSTRAINT = "ck_order_document_status_valid"
ACTIVE_SCHEMA_STATUSES = "'draft', 'issued', 'sent', 'signed', 'void', 'replaced'"


def upgrade():
    op.drop_constraint(CONSTRAINT, "order_document", type_="check")
    op.create_check_constraint(
        CONSTRAINT, "order_document",
        f"status IS NULL OR status IN ({ACTIVE_SCHEMA_STATUSES}, 'discarded')",
    )


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT EXISTS(SELECT 1 FROM order_document WHERE status = 'discarded')"
    )).scalar_one():
        raise RuntimeError("Cannot remove the discarded status while draft history uses it")
    op.drop_constraint(CONSTRAINT, "order_document", type_="check")
    op.create_check_constraint(
        CONSTRAINT, "order_document", f"status IS NULL OR status IN ({ACTIVE_SCHEMA_STATUSES})",
    )
