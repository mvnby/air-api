"""Private, explicitly enabled wrong-number retention and daily counts."""
from alembic import op
import sqlalchemy as sa


revision = "f7ca22a81b31"
down_revision = "f6ab2112a395"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("call_drive_connection", sa.Column("wrong_calls_enabled", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("call_drive_connection", sa.Column("wrong_calls_since", sa.DateTime(timezone=True)))
    op.add_column("call_recording", sa.Column("wrong_call_kind", sa.String()))
    op.add_column("call_recording", sa.Column("wrong_call_due_at", sa.DateTime(timezone=True)))
    op.add_column("call_recording", sa.Column("wrong_call_retry_at", sa.DateTime(timezone=True)))
    op.create_index("ix_call_recording_wrong_call_due_at", "call_recording", ["wrong_call_due_at"])
    op.create_table(
        "call_wrong_count",
        sa.Column("connection_id", sa.Integer(), sa.ForeignKey("call_drive_connection.id"), primary_key=True),
        sa.Column("source_key", sa.String(64), primary_key=True),
        sa.Column("imported_at", sa.DateTime(timezone=True)),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("direct", sa.Integer(), nullable=False),
        sa.Column("similar", sa.Integer(), nullable=False),
    )


def downgrade():
    op.drop_table("call_wrong_count")
    op.drop_index("ix_call_recording_wrong_call_due_at", table_name="call_recording")
    for field in ("wrong_call_kind", "wrong_call_due_at", "wrong_call_retry_at"):
        op.drop_column("call_recording", field)
    op.drop_column("call_drive_connection", "wrong_calls_since")
    op.drop_column("call_drive_connection", "wrong_calls_enabled")
