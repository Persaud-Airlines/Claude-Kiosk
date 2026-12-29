"""Monthly or yearly plan of a location's Stripe subscription.

Revision ID: 0005_billing_interval
Revises: 0004_revoked_kiosk_tokens
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0005_billing_interval"
down_revision: Union[str, None] = "0004_revoked_kiosk_tokens"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Existing subscriptions get their value from the next notice or the regular check with Stripe.
    with op.batch_alter_table("schools") as batch:
        batch.add_column(sa.Column("billing_interval", sa.String(8), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("schools") as batch:
        batch.drop_column("billing_interval")
