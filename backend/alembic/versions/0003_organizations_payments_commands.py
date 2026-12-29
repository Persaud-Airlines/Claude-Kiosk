"""Organizations with their own admins, stored payments, kiosk names / serial numbers and remote commands.

Revision ID: 0003_orgs_payments_commands
Revises: 0002_platform_policies
"""
import uuid
from datetime import datetime, timezone
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0003_orgs_payments_commands"
down_revision: Union[str, None] = "0002_platform_policies"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    with op.batch_alter_table("organizations_boards") as batch:
        batch.add_column(sa.Column("contact_name", sa.String(200), nullable=True))
        batch.add_column(sa.Column("contact_email", sa.String(320), nullable=True))
        batch.add_column(sa.Column("contact_phone", sa.String(40), nullable=True))
        batch.add_column(sa.Column("notes", sa.Text(), nullable=True))
        batch.add_column(sa.Column("stripe_customer_id", sa.String(64), nullable=True))
        batch.add_column(sa.Column("allowed_email_domains", sa.JSON(), nullable=False, server_default="[]"))
        batch.create_index("ix_organizations_boards_stripe_customer_id", ["stripe_customer_id"])

    with op.batch_alter_table("schools") as batch:
        batch.add_column(sa.Column("cancel_at_period_end", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("paid_until", TS, nullable=True))
        batch.add_column(sa.Column("monthly_amount_cents", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("billing_currency", sa.String(3), nullable=True))

    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("organization_id", sa.Uuid(), nullable=True))
        batch.create_foreign_key("fk_users_organization", "organizations_boards", ["organization_id"], ["id"], ondelete="CASCADE")
        batch.create_index("ix_users_organization_id", ["organization_id"])

    with op.batch_alter_table("kiosk_devices") as batch:
        batch.add_column(sa.Column("serial_number", sa.String(40), nullable=True))
        batch.add_column(sa.Column("name", sa.String(60), nullable=True))
        batch.add_column(sa.Column("camera_connected", sa.Boolean(), nullable=True))
        batch.add_column(sa.Column("uptime_seconds", sa.Integer(), nullable=True))
        batch.add_column(sa.Column("reset_reason", sa.String(32), nullable=True))
        batch.add_column(sa.Column("capabilities", sa.JSON(), nullable=False, server_default="[]"))
        batch.create_index("ix_kiosk_devices_serial_number", ["serial_number"])

    with op.batch_alter_table("security_audit_logs") as batch:
        batch.add_column(sa.Column("actor_name", sa.String(200), nullable=True))

    op.create_table(
        "kiosk_commands",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("kiosk_device_id", sa.Uuid(), sa.ForeignKey("kiosk_devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("school_id", sa.Uuid(), sa.ForeignKey("schools.id", ondelete="CASCADE"), nullable=False),
        sa.Column("command", sa.String(40), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("requested_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("requested_by_role", sa.String(40), nullable=False),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("delivered_at", TS, nullable=True),
        sa.Column("completed_at", TS, nullable=True),
        sa.Column("result_message", sa.String(200), nullable=True),
    )
    op.create_index("ix_kiosk_commands_device_status", "kiosk_commands", ["kiosk_device_id", "status"])
    op.create_index("ix_kiosk_commands_school_id", "kiosk_commands", ["school_id"])

    op.create_table(
        "payments",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("organization_id", sa.Uuid(), sa.ForeignKey("organizations_boards.id", ondelete="SET NULL"), nullable=True),
        sa.Column("school_id", sa.Uuid(), sa.ForeignKey("schools.id", ondelete="SET NULL"), nullable=True),
        sa.Column("organization_name", sa.String(200), nullable=True),
        sa.Column("school_name", sa.String(200), nullable=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("status", sa.String(40), nullable=False),
        sa.Column("method", sa.String(40), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount_due_cents", sa.Integer(), nullable=False),
        sa.Column("amount_paid_cents", sa.Integer(), nullable=False),
        sa.Column("amount_refunded_cents", sa.Integer(), nullable=False),
        sa.Column("reference", sa.String(100), nullable=True),
        sa.Column("note", sa.String(500), nullable=True),
        sa.Column("period_start", TS, nullable=True),
        sa.Column("period_end", TS, nullable=True),
        sa.Column("issued_at", TS, nullable=False),
        sa.Column("paid_at", TS, nullable=True),
        sa.Column("next_attempt_at", TS, nullable=True),
        sa.Column("stripe_invoice_id", sa.String(80), nullable=True, unique=True),
        sa.Column("stripe_payment_intent_id", sa.String(80), nullable=True),
        sa.Column("invoice_url", sa.Text(), nullable=True),
        sa.Column("invoice_pdf_url", sa.Text(), nullable=True),
        sa.Column("recorded_by_user_id", sa.Uuid(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", TS, nullable=False),
    )
    op.create_index("ix_payments_org_issued", "payments", ["organization_id", "issued_at"])
    op.create_index("ix_payments_school_issued", "payments", ["school_id", "issued_at"])
    op.create_index("ix_payments_issued_at", "payments", ["issued_at"])
    op.create_index("ix_payments_status", "payments", ["status"])
    op.create_index("ix_payments_stripe_payment_intent_id", "payments", ["stripe_payment_intent_id"])

    _repair_existing_data()


def _repair_existing_data() -> None:
    conn = op.get_bind()
    now = datetime.now(timezone.utc)
    schools = sa.table("schools", sa.column("id", sa.Uuid()), sa.column("name", sa.String()), sa.column("board_id", sa.Uuid()),
                       sa.column("subscription_status", sa.String()), sa.column("subscription_lapsed_at", TS))
    orgs = sa.table("organizations_boards", sa.column("id", sa.Uuid()), sa.column("name", sa.String()),
                    sa.column("allowed_email_domains", sa.JSON()), sa.column("created_at", TS))

    # Unpaid schools get a full 7 days from this update, instead of being locked the moment the server restarts.
    conn.execute(
        schools.update()
        .where(schools.c.subscription_lapsed_at.is_(None), schools.c.subscription_status.not_in(["active", "trialing"]))
        .values(subscription_lapsed_at=now)
    )

    # Every location belongs to an organization. Independent schools become their own organization.
    taken = {name for (name,) in conn.execute(sa.select(orgs.c.name))}
    for school_id, school_name in conn.execute(sa.select(schools.c.id, schools.c.name).where(schools.c.board_id.is_(None))).all():
        name, n = school_name, 2
        while name in taken:
            name, n = f"{school_name[:190]} ({n})", n + 1
        taken.add(name)
        org_id = uuid.uuid4()
        conn.execute(orgs.insert().values(id=org_id, name=name, allowed_email_domains=[], created_at=now))
        conn.execute(schools.update().where(schools.c.id == school_id).values(board_id=org_id))


def downgrade() -> None:
    op.drop_table("payments")
    op.drop_table("kiosk_commands")
    with op.batch_alter_table("security_audit_logs") as batch:
        batch.drop_column("actor_name")
    with op.batch_alter_table("kiosk_devices") as batch:
        batch.drop_index("ix_kiosk_devices_serial_number")
        for col in ("capabilities", "reset_reason", "uptime_seconds", "camera_connected", "name", "serial_number"):
            batch.drop_column(col)
    with op.batch_alter_table("users") as batch:
        batch.drop_index("ix_users_organization_id")
        batch.drop_constraint("fk_users_organization", type_="foreignkey")
        batch.drop_column("organization_id")
    with op.batch_alter_table("schools") as batch:
        for col in ("billing_currency", "monthly_amount_cents", "paid_until", "cancel_at_period_end"):
            batch.drop_column(col)
    with op.batch_alter_table("organizations_boards") as batch:
        batch.drop_index("ix_organizations_boards_stripe_customer_id")
        for col in ("allowed_email_domains", "stripe_customer_id", "notes", "contact_phone", "contact_email", "contact_name"):
            batch.drop_column(col)
