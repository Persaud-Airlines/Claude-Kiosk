"""Remember which kiosks were revoked, so that an unknown kiosk is never told to erase itself.

Revision ID: 0004_revoked_kiosk_tokens
Revises: 0003_orgs_payments_commands
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004_revoked_kiosk_tokens"
down_revision: Union[str, None] = "0003_orgs_payments_commands"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "revoked_device_tokens",
        sa.Column("token_hash", sa.String(64), primary_key=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("revoked_device_tokens")
