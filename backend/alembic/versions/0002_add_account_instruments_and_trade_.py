""" add account, instruments, and trade planning """
from alembic import op
import sqlalchemy as sa


revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('accounts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('equity', sa.String(), nullable=False),
        sa.Column('cash', sa.String(), nullable=False),
        sa.Column('frozen', sa.String(), nullable=False),
        sa.Column('peak', sa.String(), nullable=False),
        sa.Column('complete', sa.Boolean(), nullable=False),
        sa.Column('positions', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('instruments',
        sa.Column('symbol', sa.String(length=6), nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('exchange', sa.String(), nullable=False),
        sa.Column('board', sa.String(), nullable=False),
        sa.Column('industry', sa.String(), nullable=True),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('actions_clear', sa.Boolean(), nullable=False),
        sa.Column('verified_day', sa.String(), nullable=True),
        sa.Column('source', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('symbol')
    )
    op.create_table('planning_audit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(), nullable=False),
        sa.Column('entity', sa.String(), nullable=False),
        sa.Column('entity_id', sa.String(), nullable=False),
        sa.Column('detail', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('risk_profiles',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('previous_id', sa.Integer(), nullable=True),
        sa.Column('parameters', sa.JSON(), nullable=False),
        sa.Column('reason', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['previous_id'], ['risk_profiles.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('cash_entries',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('kind', sa.String(), nullable=False),
        sa.Column('amount', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('plans',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('symbol', sa.String(length=6), nullable=False),
        sa.Column('profile_id', sa.Integer(), nullable=False),
        sa.Column('status', sa.String(), nullable=False),
        sa.Column('revision', sa.Integer(), nullable=False),
        sa.Column('spec', sa.JSON(), nullable=False),
        sa.Column('profile_snapshot', sa.JSON(), nullable=False),
        sa.Column('validation_snapshot', sa.JSON(), nullable=True),
        sa.Column('expires_at', sa.String(), nullable=True),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.Column('updated_at', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['profile_id'], ['risk_profiles.id'], ),
        sa.ForeignKeyConstraint(['symbol'], ['instruments.symbol'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('watch_items',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('symbol', sa.String(length=6), nullable=False),
        sa.Column('reason', sa.String(), nullable=False),
        sa.Column('entry_condition', sa.String(), nullable=False),
        sa.Column('tags', sa.JSON(), nullable=False),
        sa.Column('note', sa.String(), nullable=False),
        sa.Column('created_at', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['symbol'], ['instruments.symbol'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('symbol')
    )
    op.create_table('plan_reservations',
        sa.Column('plan_id', sa.Integer(), nullable=False),
        sa.Column('symbol', sa.String(), nullable=False),
        sa.Column('industry', sa.String(), nullable=False),
        sa.Column('cash', sa.String(), nullable=False),
        sa.Column('risk', sa.String(), nullable=False),
        sa.ForeignKeyConstraint(['plan_id'], ['plans.id'], ),
        sa.PrimaryKeyConstraint('plan_id')
    )


def downgrade():
    op.drop_table('plan_reservations')
    op.drop_table('watch_items')
    op.drop_table('plans')
    op.drop_table('cash_entries')
    op.drop_table('risk_profiles')
    op.drop_table('planning_audit')
    op.drop_table('instruments')
    op.drop_table('accounts')
