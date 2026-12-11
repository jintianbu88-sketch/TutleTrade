"""Add immutable account modes and operational validation storage."""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "account_mode", sa.Column("account_id", sa.Integer, primary_key=True),
        sa.Column("mode", sa.String, nullable=False), sa.Column("label", sa.String, nullable=False),
        sa.CheckConstraint("mode IN ('TEST','REPLAY','PAPER','LIVE')"),
    )
    op.execute(sa.text("""
        INSERT INTO account_mode (account_id, mode, label)
        SELECT account_id, CASE kind WHEN 'test' THEN 'TEST' WHEN 'backtest' THEN 'REPLAY'
             WHEN 'real' THEN 'LIVE' ELSE 'PAPER' END, '当前账户' FROM research_scope
    """))
    op.create_table(
        "replay_sessions", sa.Column("id", sa.String, primary_key=True),
        sa.Column("account_id", sa.String, nullable=False, unique=True),
        sa.Column("mode", sa.String, nullable=False), sa.Column("status", sa.String, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False), sa.Column("cursor", sa.Integer, nullable=False),
        sa.Column("data", sa.JSON, nullable=False), sa.Column("state", sa.JSON, nullable=False),
        sa.Column("created_at", sa.String, nullable=False),
    )
    op.create_table(
        "daily_job_runs", sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("day", sa.String, nullable=False), sa.Column("status", sa.String, nullable=False),
        sa.Column("started_at", sa.String, nullable=False), sa.Column("completed_at", sa.String),
        sa.Column("details", sa.JSON, nullable=False),
    )
    op.create_table(
        "backup_records", sa.Column("id", sa.String, primary_key=True),
        sa.Column("created_at", sa.String, nullable=False), sa.Column("digest", sa.String, nullable=False),
        sa.Column("revision", sa.String, nullable=False),
    )


def downgrade():
    op.drop_table("backup_records")
    op.drop_table("daily_job_runs")
    op.drop_table("replay_sessions")
    op.drop_table("account_mode")
