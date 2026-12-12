"""Persist an immutable research account classification."""
import os

from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    kind = os.environ.get("TUTLE_RESEARCH_KIND", "simulation")
    if kind not in {"real", "simulation", "backtest", "test"}:
        raise ValueError("Invalid TUTLE_RESEARCH_KIND")
    table = op.create_table("research_scope", sa.Column("account_id", sa.Integer(), primary_key=True),
                            sa.Column("kind", sa.String(), nullable=False),
                            sa.CheckConstraint("kind IN ('real','simulation','backtest','test')"))
    op.bulk_insert(table, [{"account_id": 1, "kind": kind}])


def downgrade():
    op.drop_table("research_scope")
