"""Platform policies: record retention, emergency fire mode, subscription grace, Google sign-in domains.

Revision ID: 0002_platform_policies
Revises: 0001_initial
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0002_platform_policies"
down_revision: Union[str, None] = "0001_initial"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("schools") as batch:
        batch.add_column(sa.Column("fire_active", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("fire_started_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("record_retention_days", sa.Integer(), nullable=False, server_default="90"))
        batch.add_column(sa.Column("subscription_lapsed_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("allowed_email_domains", sa.JSON(), nullable=False, server_default="[]"))
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("google_subject", sa.String(length=255), nullable=True))
        batch.create_unique_constraint("uq_users_google_subject", ["google_subject"])


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_constraint("uq_users_google_subject", type_="unique")
        batch.drop_column("google_subject")
    with op.batch_alter_table("schools") as batch:
        batch.drop_column("allowed_email_domains")
        batch.drop_column("subscription_lapsed_at")
        batch.drop_column("record_retention_days")
        batch.drop_column("fire_started_at")
        batch.drop_column("fire_active")
