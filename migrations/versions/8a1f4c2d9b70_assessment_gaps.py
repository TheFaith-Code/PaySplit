"""sessions, password resets, collection accounts, pay-ins, notifications, limits

Revision ID: 8a1f4c2d9b70
Revises: 3f173c5aed66
Create Date: 2026-12-14 00:00:00.000000
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '8a1f4c2d9b70'
down_revision: str | None = '3f173c5aed66'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column('users', sa.Column('kyc_tier', sa.Integer(), nullable=False, server_default='0'))
    op.add_column('cycle_runs', sa.Column('trigger', sa.String(length=20), nullable=False, server_default='schedule'))
    op.add_column('cycle_runs', sa.Column('payin_id', sa.String(length=32), nullable=True))
    op.add_column('cycle_runs', sa.Column('notified', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_index(op.f('ix_cycle_runs_payin_id'), 'cycle_runs', ['payin_id'], unique=True)

    op.create_table('sessions',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('user_agent', sa.String(length=255), nullable=False),
        sa.Column('ip', sa.String(length=45), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_sessions_user_id'), 'sessions', ['user_id'], unique=False)
    op.create_index(op.f('ix_sessions_token_hash'), 'sessions', ['token_hash'], unique=True)

    op.create_table('password_reset_tokens',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('used_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_password_reset_tokens_user_id'), 'password_reset_tokens', ['user_id'], unique=False)
    op.create_index(op.f('ix_password_reset_tokens_token_hash'), 'password_reset_tokens', ['token_hash'], unique=True)

    op.create_table('collection_accounts',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('customer_code', sa.String(length=100), nullable=True),
        sa.Column('account_number', sa.String(length=20), nullable=False),
        sa.Column('account_name', sa.String(length=255), nullable=False),
        sa.Column('bank_name', sa.String(length=100), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_collection_accounts_user_id'), 'collection_accounts', ['user_id'], unique=True)
    op.create_index(op.f('ix_collection_accounts_account_number'), 'collection_accounts', ['account_number'], unique=True)

    op.create_table('pay_ins',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('collection_account_id', sa.String(length=32), nullable=False),
        sa.Column('provider_reference', sa.String(length=100), nullable=False),
        sa.Column('amount', sa.BigInteger(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('run_id', sa.String(length=32), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['collection_account_id'], ['collection_accounts.id']),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_pay_ins_user_id'), 'pay_ins', ['user_id'], unique=False)
    op.create_index(op.f('ix_pay_ins_provider_reference'), 'pay_ins', ['provider_reference'], unique=True)

    op.create_table('notifications',
        sa.Column('id', sa.String(length=32), nullable=False),
        sa.Column('user_id', sa.String(length=32), nullable=False),
        sa.Column('type', sa.String(length=40), nullable=False),
        sa.Column('title', sa.String(length=160), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('read', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_notifications_user_id'), 'notifications', ['user_id'], unique=False)


def downgrade() -> None:
    op.drop_index(op.f('ix_notifications_user_id'), table_name='notifications')
    op.drop_table('notifications')
    op.drop_index(op.f('ix_pay_ins_provider_reference'), table_name='pay_ins')
    op.drop_index(op.f('ix_pay_ins_user_id'), table_name='pay_ins')
    op.drop_table('pay_ins')
    op.drop_index(op.f('ix_collection_accounts_account_number'), table_name='collection_accounts')
    op.drop_index(op.f('ix_collection_accounts_user_id'), table_name='collection_accounts')
    op.drop_table('collection_accounts')
    op.drop_index(op.f('ix_password_reset_tokens_token_hash'), table_name='password_reset_tokens')
    op.drop_index(op.f('ix_password_reset_tokens_user_id'), table_name='password_reset_tokens')
    op.drop_table('password_reset_tokens')
    op.drop_index(op.f('ix_sessions_token_hash'), table_name='sessions')
    op.drop_index(op.f('ix_sessions_user_id'), table_name='sessions')
    op.drop_table('sessions')
    op.drop_index(op.f('ix_cycle_runs_payin_id'), table_name='cycle_runs')
    # SQLite supports DROP COLUMN from 3.35; Alembic's batch mode is safer but not needed here.
    op.drop_column('cycle_runs', 'notified')
    op.drop_column('cycle_runs', 'payin_id')
    op.drop_column('cycle_runs', 'trigger')
    op.drop_column('users', 'kyc_tier')
