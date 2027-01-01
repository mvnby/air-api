"""Opt-in installation days and approved historical examples. No initial publications."""
from alembic import op
import sqlalchemy as sa

revision = "ab593d420ca5"
down_revision = "f7ca22a81b31"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "installation_showcase",
        sa.Column("storefront_id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("publication", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["storefront_id", "tenant_id"], ["storefront.id", "storefront.tenant_id"],
            name="fk_installation_showcase_scope",
        ),
    )


def downgrade():
    op.drop_table("installation_showcase")
