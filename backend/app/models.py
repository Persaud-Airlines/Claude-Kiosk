"""SQLAlchemy ORM models — normalized, auditable schema."""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator

from .core.database import Base
from .core.security import decrypt_str, encrypt_str, utcnow

DEFAULT_DESTINATIONS = ["Washroom", "Office", "Library", "Guidance", "Water", "Other"]


class EncryptedText(TypeDecorator):
    """Transparently Fernet-encrypts a text column at rest."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt_str(value)

    def process_result_value(self, value, dialect):
        return decrypt_str(value)


class TZDateTime(TypeDecorator):
    """Timezone-aware UTC datetime on every backend (SQLite drops tzinfo)."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is not None and value.tzinfo is None:
            raise ValueError("naive datetime is not allowed; use UTC-aware datetimes")
        return value

    def process_result_value(self, value, dialect):
        from .core.security import as_utc

        return as_utc(value)


class Role(str, enum.Enum):
    SUPERSUDO = "SUPERSUDO"  # platform operator (DE-TECH-TIVE)
    ORG_ADMIN = "ORG_ADMIN"  # organization / school board: its locations, kiosks and billing, never student records
    PRINCIPAL = "PRINCIPAL"
    SCHOOL_ADMIN = "SCHOOL_ADMIN"
    TEACHER = "TEACHER"


class SubscriptionStatus(str, enum.Enum):
    none = "none"
    trialing = "trialing"
    active = "active"
    past_due = "past_due"
    canceled = "canceled"
    unpaid = "unpaid"
    incomplete = "incomplete"


class PairingStatus(str, enum.Enum):
    unpaired = "unpaired"
    paired = "paired"
    revoked = "revoked"


class CommandType(str, enum.Enum):
    RESTART = "RESTART"
    IDENTIFY = "IDENTIFY"  # the kiosk shows its name and serial number so staff can find the right unit
    FACTORY_RESET = "FACTORY_RESET"


class CommandStatus(str, enum.Enum):
    PENDING = "PENDING"  # waiting for the kiosk's next check-in
    DELIVERED = "DELIVERED"  # handed to the kiosk, not confirmed yet
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    EXPIRED = "EXPIRED"
    CANCELLED = "CANCELLED"


class PaymentSource(str, enum.Enum):
    STRIPE = "STRIPE"
    MANUAL = "MANUAL"  # cheque, bank transfer, ... recorded by the platform operator


class PaymentStatus(str, enum.Enum):
    OPEN = "OPEN"
    PAID = "PAID"
    FAILED = "FAILED"
    PARTIALLY_REFUNDED = "PARTIALLY_REFUNDED"
    REFUNDED = "REFUNDED"
    VOID = "VOID"
    UNCOLLECTIBLE = "UNCOLLECTIBLE"


class PaymentMethod(str, enum.Enum):
    STRIPE = "STRIPE"
    CHEQUE = "CHEQUE"
    BANK_TRANSFER = "BANK_TRANSFER"
    CASH = "CASH"
    COMPLIMENTARY = "COMPLIMENTARY"
    OTHER = "OTHER"


class EventType(str, enum.Enum):
    SIGN_OUT = "SIGN_OUT"
    SIGN_IN = "SIGN_IN"


class EntryMethod(str, enum.Enum):
    CARD_OCR = "CARD_OCR"
    MANUAL = "MANUAL"
    STAFF = "STAFF"


class ExemptionCategory(str, enum.Enum):
    MEDICAL = "Medical Accommodation"
    IEP = "IEP / Special Education"
    ADMIN_PASS = "Administrative Pass"
    COUNSELING = "Counseling / Guidance"
    OTHER = "Other"


class FlagType(str, enum.Enum):
    EXCESSIVE_FREQUENCY = "EXCESSIVE_FREQUENCY"
    EXTENDED_DURATION = "EXTENDED_DURATION"
    UNRETURNED_SESSION = "UNRETURNED_SESSION"


class FlagStatus(str, enum.Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"
    SUPPRESSED_BY_EXEMPTION = "SUPPRESSED_BY_EXEMPTION"


def _enum(e: type[enum.Enum], name: str) -> Enum:
    return Enum(e, name=name, values_callable=lambda x: [m.value for m in x], native_enum=False, length=40)


class OrganizationBoard(Base):
    """A customer of the platform: a school board, or a single independent school. Owns one or more locations."""

    __tablename__ = "organizations_boards"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    contact_name: Mapped[str | None] = mapped_column(String(200))
    contact_email: Mapped[str | None] = mapped_column(String(320))
    contact_phone: Mapped[str | None] = mapped_column(String(40))
    notes: Mapped[str | None] = mapped_column(Text)  # the platform operator's private notes
    # The organization pays for its locations: one Stripe customer, one subscription per location.
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), index=True)
    allowed_email_domains: Mapped[list[str]] = mapped_column(JSON, default=list)  # Google sign-in for its admins
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    schools: Mapped[list[School]] = relationship(back_populates="board")


class School(Base):
    __tablename__ = "schools"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    board_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations_boards.id", ondelete="SET NULL"))
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(400))
    timezone: Mapped[str] = mapped_column(String(64), default="America/Toronto")
    stripe_customer_id: Mapped[str | None] = mapped_column(String(64), index=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(64), index=True)
    subscription_status: Mapped[SubscriptionStatus] = mapped_column(
        _enum(SubscriptionStatus, "subscription_status"), default=SubscriptionStatus.none
    )
    subscription_current_period_end: Mapped[datetime | None] = mapped_column(TZDateTime)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    # Coverage bought outside Stripe (cheque, bank transfer). Independent of the Stripe status: either one counts.
    paid_until: Mapped[datetime | None] = mapped_column(TZDateTime)
    monthly_amount_cents: Mapped[int | None] = mapped_column(Integer)  # what this location pays, per month (a year / 12)
    billing_interval: Mapped[str | None] = mapped_column(String(8))  # month | year: the plan of its Stripe subscription
    billing_currency: Mapped[str | None] = mapped_column(String(3))
    kiosk_destinations_json: Mapped[list[str]] = mapped_column(JSON, default=lambda: list(DEFAULT_DESTINATIONS))
    flag_threshold_count: Mapped[int] = mapped_column(Integer, default=3)  # sign-outs per day
    flag_threshold_weekly_count: Mapped[int] = mapped_column(Integer, default=8)  # sign-outs per week
    flag_duration_minutes: Mapped[int] = mapped_column(Integer, default=15)
    kiosk_admin_pin_hash: Mapped[str | None] = mapped_column(String(200))
    lockdown_active: Mapped[bool] = mapped_column(Boolean, default=False)
    lockdown_started_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    fire_active: Mapped[bool] = mapped_column(Boolean, default=False)
    fire_started_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    # How long sign-in records are kept before they are erased automatically: 90 or 180 days.
    record_retention_days: Mapped[int] = mapped_column(Integer, default=90)
    # When the subscription stopped being paid. Kiosks become unavailable 7 days after this (see billing_policy).
    subscription_lapsed_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    # Staff may sign in with Google only if their Google account uses one of these domains.
    allowed_email_domains: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    board: Mapped[OrganizationBoard | None] = relationship(back_populates="schools")
    classrooms: Mapped[list[Classroom]] = relationship(back_populates="school", cascade="all, delete-orphan")


class Classroom(Base):
    __tablename__ = "classrooms"
    __table_args__ = (UniqueConstraint("school_id", "room_number", name="uq_classroom_room"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    room_number: Mapped[str] = mapped_column(String(40))
    room_name: Mapped[str | None] = mapped_column(String(200))
    assigned_teacher_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    school: Mapped[School] = relationship(back_populates="classrooms")


class User(Base):
    __tablename__ = "users"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    password_hash: Mapped[str] = mapped_column(String(200))
    full_name: Mapped[str] = mapped_column(String(200))
    role: Mapped[Role] = mapped_column(_enum(Role, "user_role"))
    school_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(  # ORG_ADMIN accounts only
        ForeignKey("organizations_boards.id", ondelete="CASCADE"), index=True
    )
    mfa_secret: Mapped[str | None] = mapped_column(EncryptedText)
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    google_subject: Mapped[str | None] = mapped_column(String(255), unique=True)  # Google account id (sub)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)
    failed_login_count: Mapped[int] = mapped_column(Integer, default=0)
    locked_until: Mapped[datetime | None] = mapped_column(TZDateTime)
    last_login_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class KioskDevice(Base):
    __tablename__ = "kiosk_devices"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    # Random identity created at setup; a factory reset makes a new one.
    device_uid: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Burned into the chip at the factory, so it stays the same for the life of the unit (e.g. EDU-44BD8DF754D8).
    serial_number: Mapped[str | None] = mapped_column(String(40), index=True)
    name: Mapped[str | None] = mapped_column(String(60))  # chosen by staff, e.g. "Front hallway"
    school_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schools.id", ondelete="SET NULL"), index=True)
    classroom_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("classrooms.id", ondelete="SET NULL"))
    pairing_code: Mapped[str | None] = mapped_column(String(9), index=True)
    pairing_code_expires_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    pairing_status: Mapped[PairingStatus] = mapped_column(
        _enum(PairingStatus, "pairing_status"), default=PairingStatus.unpaired
    )
    pairing_secret_hash: Mapped[str | None] = mapped_column(String(64))
    # One-time delivery of the plaintext token to the polling kiosk; cleared once delivered.
    pending_token_encrypted: Mapped[str | None] = mapped_column(EncryptedText)
    api_token_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    firmware_version: Mapped[str | None] = mapped_column(String(32))
    last_seen_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    wifi_rssi: Mapped[int | None] = mapped_column(Integer)
    offline_queue_depth: Mapped[int] = mapped_column(Integer, default=0)
    camera_connected: Mapped[bool | None] = mapped_column(Boolean)
    uptime_seconds: Mapped[int | None] = mapped_column(Integer)
    reset_reason: Mapped[str | None] = mapped_column(String(32))  # why it last started (power on, crash, ...)
    capabilities: Mapped[list[str]] = mapped_column(JSON, default=list)  # remote commands this firmware understands
    paired_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    paired_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    classroom: Mapped[Classroom | None] = relationship()
    school: Mapped[School | None] = relationship()


class RevokedDeviceToken(Base):
    """Access that was deliberately ended. Only these kiosks are told to erase themselves.

    A kiosk the server simply does not know (a new server PC, a restored backup) must keep its settings: otherwise a
    disaster on the server would wipe every kiosk in every school. Holds no personal data and is kept for good, because a
    removed kiosk may be switched on again years later.
    """

    __tablename__ = "revoked_device_tokens"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    revoked_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class KioskCommand(Base):
    """A remote command for one kiosk. Handed over in the heartbeat response and confirmed by the kiosk."""

    __tablename__ = "kiosk_commands"
    __table_args__ = (Index("ix_kiosk_commands_device_status", "kiosk_device_id", "status"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kiosk_device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kiosk_devices.id", ondelete="CASCADE"))
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    command: Mapped[CommandType] = mapped_column(_enum(CommandType, "command_type"))
    status: Mapped[CommandStatus] = mapped_column(_enum(CommandStatus, "command_status"), default=CommandStatus.PENDING)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    requested_by_role: Mapped[Role] = mapped_column(_enum(Role, "user_role"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(TZDateTime)
    delivered_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    completed_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    result_message: Mapped[str | None] = mapped_column(String(200))


class Student(Base):
    __tablename__ = "students"
    __table_args__ = (
        Index("ix_students_school_name", "school_id", "normalized_name"),
        UniqueConstraint("school_id", "student_number", name="uq_student_number"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    student_number: Mapped[str | None] = mapped_column(String(40))
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    normalized_name: Mapped[str] = mapped_column(String(220))
    homeroom_classroom_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("classrooms.id", ondelete="SET NULL"))
    grade: Mapped[str | None] = mapped_column(String(20))
    auto_registered: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    homeroom: Mapped[Classroom | None] = relationship()


class CardScanSession(Base):
    """Result of an OCR pass. The image itself is never persisted (data minimization)."""

    __tablename__ = "card_scan_sessions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kiosk_device_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("kiosk_devices.id", ondelete="CASCADE"), index=True)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"))
    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    student_number: Mapped[str | None] = mapped_column(String(40))
    matched_student_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("students.id", ondelete="SET NULL"))
    confidence: Mapped[float] = mapped_column(Float)
    engine: Mapped[str] = mapped_column(String(32))
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class HallPassEvent(Base):
    """Immutable audit log of every sign-in / sign-out (no UPDATE/DELETE API is exposed)."""

    __tablename__ = "hall_pass_events"
    __table_args__ = (
        Index("ix_events_school_time", "school_id", "occurred_at_utc"),
        Index("ix_events_student_time", "student_id", "occurred_at_utc"),
        Index("ix_events_classroom_time", "classroom_id", "occurred_at_utc"),
        UniqueConstraint("kiosk_device_id", "client_event_id", name="uq_event_client_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"))
    classroom_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("classrooms.id", ondelete="CASCADE"))
    kiosk_device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("kiosk_devices.id", ondelete="SET NULL"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"))
    scan_session_id: Mapped[uuid.UUID | None] = mapped_column(Uuid)
    client_event_id: Mapped[str | None] = mapped_column(String(64))  # idempotency key for offline replay
    scanned_first_name: Mapped[str] = mapped_column(String(100))
    scanned_last_name: Mapped[str] = mapped_column(String(100))
    event_type: Mapped[EventType] = mapped_column(_enum(EventType, "event_type"))
    destination: Mapped[str | None] = mapped_column(String(60))
    entry_method: Mapped[EntryMethod] = mapped_column(_enum(EntryMethod, "entry_method"), default=EntryMethod.CARD_OCR)
    recorded_at_utc: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
    client_timestamp_utc: Mapped[datetime | None] = mapped_column(TZDateTime)
    # Validated time the student actually acted (kiosk NTP clock for offline replays, else server time)
    occurred_at_utc: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
    was_offline_queued: Mapped[bool] = mapped_column(Boolean, default=False)
    is_lockdown_cross_room: Mapped[bool] = mapped_column(Boolean, default=False)
    during_lockdown: Mapped[bool] = mapped_column(Boolean, default=False)
    notes: Mapped[str | None] = mapped_column(String(500))

    student: Mapped[Student] = relationship()
    classroom: Mapped[Classroom] = relationship()



class StudentFlagExemption(Base):
    __tablename__ = "student_flag_exemptions"
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"), index=True)
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reason_category: Mapped[ExemptionCategory] = mapped_column(_enum(ExemptionCategory, "exemption_category"))
    reason_notes: Mapped[str | None] = mapped_column(EncryptedText)
    applies_to_destinations: Mapped[list[str]] = mapped_column(JSON, default=lambda: ["ALL"])
    valid_from: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
    valid_until: Mapped[datetime | None] = mapped_column(TZDateTime)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class StudentFlag(Base):
    __tablename__ = "student_flags"
    __table_args__ = (Index("ix_flags_school_status", "school_id", "status"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    school_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("schools.id", ondelete="CASCADE"))
    student_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("students.id", ondelete="CASCADE"), index=True)
    flag_type: Mapped[FlagType] = mapped_column(_enum(FlagType, "flag_type"))
    trigger_details: Mapped[str] = mapped_column(String(500))
    dedupe_key: Mapped[str] = mapped_column(String(200), unique=True)
    related_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("hall_pass_events.id", ondelete="SET NULL"))
    is_suppressed_by_exemption: Mapped[bool] = mapped_column(Boolean, default=False)
    exemption_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("student_flag_exemptions.id", ondelete="SET NULL")
    )
    status: Mapped[FlagStatus] = mapped_column(_enum(FlagStatus, "flag_status"), default=FlagStatus.OPEN)
    reviewed_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    reviewed_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)

    student: Mapped[Student] = relationship()


class SecurityAuditLog(Base):
    __tablename__ = "security_audit_logs"
    __table_args__ = (Index("ix_audit_school_time", "school_id", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    actor_device_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("kiosk_devices.id", ondelete="SET NULL"))
    # Filled in when the account or kiosk is deleted, so its past entries stay attributable.
    actor_name: Mapped[str | None] = mapped_column(String(200))
    school_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schools.id", ondelete="SET NULL"))
    action: Mapped[str] = mapped_column(String(64), index=True)
    target_resource: Mapped[str | None] = mapped_column(String(300))
    details: Mapped[dict | None] = mapped_column(JSON)
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(300))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class StripeWebhookEvent(Base):
    """Idempotency ledger for Stripe webhook deliveries."""

    __tablename__ = "stripe_webhook_events"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    event_type: Mapped[str] = mapped_column(String(80))
    received_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)


class Payment(Base):
    """One invoice or payment for one location.

    This is the platform operator's financial history. It keeps its own copy of the organization and location
    names and is never erased by record retention or by deleting a school.
    """

    __tablename__ = "payments"
    __table_args__ = (
        Index("ix_payments_org_issued", "organization_id", "issued_at"),
        Index("ix_payments_school_issued", "school_id", "issued_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    organization_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations_boards.id", ondelete="SET NULL"))
    school_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("schools.id", ondelete="SET NULL"))
    organization_name: Mapped[str | None] = mapped_column(String(200))
    school_name: Mapped[str | None] = mapped_column(String(200))
    source: Mapped[PaymentSource] = mapped_column(_enum(PaymentSource, "payment_source"))
    status: Mapped[PaymentStatus] = mapped_column(_enum(PaymentStatus, "payment_status"), index=True)
    method: Mapped[PaymentMethod] = mapped_column(_enum(PaymentMethod, "payment_method"))
    currency: Mapped[str] = mapped_column(String(3))
    amount_due_cents: Mapped[int] = mapped_column(Integer, default=0)
    amount_paid_cents: Mapped[int] = mapped_column(Integer, default=0)
    amount_refunded_cents: Mapped[int] = mapped_column(Integer, default=0)
    reference: Mapped[str | None] = mapped_column(String(100))  # invoice number, or cheque / transfer reference
    note: Mapped[str | None] = mapped_column(String(500))
    period_start: Mapped[datetime | None] = mapped_column(TZDateTime)
    period_end: Mapped[datetime | None] = mapped_column(TZDateTime)
    issued_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow, index=True)
    paid_at: Mapped[datetime | None] = mapped_column(TZDateTime)
    next_attempt_at: Mapped[datetime | None] = mapped_column(TZDateTime)  # when Stripe retries a failed payment
    stripe_invoice_id: Mapped[str | None] = mapped_column(String(80), unique=True)
    stripe_payment_intent_id: Mapped[str | None] = mapped_column(String(80), index=True)
    invoice_url: Mapped[str | None] = mapped_column(Text)
    invoice_pdf_url: Mapped[str | None] = mapped_column(Text)
    recorded_by_user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(TZDateTime, default=utcnow)
