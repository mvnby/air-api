"""Keep private tender evidence and editable drafts until order deletion."""

from alembic import op
import sqlalchemy as sa


revision = "f6ab2112a395"
down_revision = "f4dc1716a92b"
branch_labels = None
depends_on = None


def _scope():
    return (
        sa.Column("tenant_id", sa.Integer(), primary_key=True),
        sa.Column("storefront_id", sa.Integer(), primary_key=True),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("order.id", ondelete="CASCADE"), primary_key=True),
    )


def upgrade() -> None:
    op.create_table(
        "tender_study_evidence",
        *_scope(),
        sa.Column("source_key", sa.String(64), primary_key=True),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("processed", sa.Integer(), nullable=False),
        sa.Column("total", sa.Integer(), nullable=False),
        sa.Column("headline", sa.String(240)),
        sa.Column("job_id", sa.String(32)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("attempt", sa.JSON()),
        sa.Column("inventory", sa.JSON(), nullable=False),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("requests", sa.JSON(), nullable=False),
    )
    op.create_index("ix_tender_study_evidence_lease", "tender_study_evidence", ["lease_until"])
    op.create_table(
        "tender_study_draft",
        *_scope(),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("source_key", sa.String(64), nullable=False),
        sa.Column("preview", sa.JSON()),
        sa.Column("hashes", sa.JSON(), nullable=False),
        sa.Column("fields", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("token", sa.String(32)),
        sa.Column("fingerprint", sa.String(64)),
        sa.Column("error", sa.String(500)),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("tender_study_draft")
    op.drop_table("tender_study_evidence")
