"""Pydantic request / response schemas."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from .models import (
    CommandStatus,
    CommandType,
    EntryMethod,
    EventType,
    ExemptionCategory,
    FlagStatus,
    FlagType,
    PairingStatus,
    PaymentMethod,
    PaymentSource,
    PaymentStatus,
    Role,
    SubscriptionStatus,
)

NAME_FIELD = Field(min_length=1, max_length=100)
_EMAIL_RE = re.compile(r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+$")


def _email(v: str) -> str:
    v = v.strip().lower()
    if len(v) > 320 or not _EMAIL_RE.match(v):
        raise ValueError("Invalid email address")
    return v


def _clean_domains(v: list[str] | None) -> list[str] | None:
    if v is None:
        return v
    out = set()
    for d in v:
        d = d.strip().lower().lstrip("@")
        if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", d):
            raise ValueError(f"Invalid email domain: {d!r}")
        out.add(d)
    return sorted(out)


# Permits on-prem domains such as admin@detechtive.local (pydantic's EmailStr rejects special-use TLDs)
EmailStr = Annotated[str, AfterValidator(_email)]


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ------------------------------------------------------------------------------------- auth
class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class MfaVerifyRequest(BaseModel):
    mfa_token: str | None = None  # omitted when the pending sign-in is held in a secure cookie (Google sign-in)
    code: str = Field(min_length=6, max_length=8)


class TokenResponse(BaseModel):
    access_token: str | None = None
    token_type: str = "bearer"
    expires_in: int = 0
    mfa_required: bool = False
    mfa_token: str | None = None
    user: UserOut | None = None


class UserOut(ORM):
    id: uuid.UUID
    email: str
    full_name: str
    role: Role
    school_id: uuid.UUID | None
    organization_id: uuid.UUID | None = None
    mfa_enabled: bool
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=200)
    role: Role
    # Leave out to get a one-time link instead, so the person chooses their own password.
    password: str | None = Field(default=None, min_length=12, max_length=256)
    school_id: uuid.UUID | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, max_length=200)
    role: Role | None = None
    is_active: bool | None = None
    password: str | None = Field(default=None, min_length=12, max_length=256)
    reset_mfa: bool = False  # for a lost phone: the person signs in with their password and sets it up again


class PasswordLink(BaseModel):
    """A one-time link that lets someone choose their own password. Show it once; it is not stored."""
    url: str
    expires_at: datetime


class UserCreated(UserOut):
    password_link: PasswordLink | None = None


class SetPasswordCheck(BaseModel):
    token: str = Field(min_length=20, max_length=4000)


class SetPassword(SetPasswordCheck):
    new_password: str = Field(min_length=12, max_length=256)


class SetPasswordInfo(BaseModel):
    email: str
    full_name: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=12, max_length=256)


class MfaEnrollResponse(BaseModel):
    secret: str
    otpauth_uri: str


class MfaConfirm(BaseModel):
    code: str


# ---------------------------------------------------------------------------- schools / rooms
class SchoolOut(ORM):
    id: uuid.UUID
    board_id: uuid.UUID | None
    name: str
    address: str | None
    timezone: str
    subscription_status: SubscriptionStatus
    subscription_current_period_end: datetime | None
    kiosk_destinations_json: list[str]
    flag_threshold_count: int
    flag_threshold_weekly_count: int
    flag_duration_minutes: int
    lockdown_active: bool
    lockdown_started_at: datetime | None
    fire_active: bool
    fire_started_at: datetime | None
    record_retention_days: int
    allowed_email_domains: list[str]
    subscription_lapsed_at: datetime | None
    created_at: datetime
    billing: BillingState | None = None


class SchoolCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=400)
    timezone: str = "America/Toronto"
    board_id: uuid.UUID | None = None
    board_name: str | None = Field(default=None, max_length=200)
    principal_email: EmailStr | None = None
    principal_name: str | None = None
    principal_password: str | None = Field(default=None, min_length=12, max_length=256)


class SchoolSettingsUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=400)
    timezone: str | None = None
    kiosk_destinations_json: list[str] | None = None
    flag_threshold_count: int | None = Field(default=None, ge=0, le=50)
    flag_threshold_weekly_count: int | None = Field(default=None, ge=0, le=200)
    flag_duration_minutes: int | None = Field(default=None, ge=1, le=240)
    kiosk_admin_pin: str | None = Field(default=None, pattern=r"^\d{4,8}$")
    record_retention_days: Literal[90, 180] | None = None
    allowed_email_domains: list[str] | None = Field(default=None, max_length=10)

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v: list[str] | None):
        return _clean_domains(v)

    @field_validator("kiosk_destinations_json")
    @classmethod
    def _dest(cls, v: list[str] | None):
        if v is None:
            return v
        cleaned = [d.strip()[:24] for d in v if d and d.strip()]
        if not 1 <= len(cleaned) <= 6:
            raise ValueError("Between 1 and 6 destinations are required")
        if len({d.lower() for d in cleaned}) != len(cleaned):
            raise ValueError("Destinations must be unique")
        return cleaned


class ClassroomCreate(BaseModel):
    room_number: str = Field(min_length=1, max_length=40)
    room_name: str | None = Field(default=None, max_length=200)
    assigned_teacher_id: uuid.UUID | None = None


class ClassroomDelete(BaseModel):
    """Deleting a room removes its sign-in history and unpairs its kiosks. Both checks are required."""
    confirm_room_number: str = Field(min_length=1, max_length=40)
    password: str = Field(min_length=1, max_length=256)


class SchoolDelete(BaseModel):
    """Deleting a school erases everything belonging to it. Both checks are required."""
    confirm_school_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class ClassroomUpdate(BaseModel):
    room_number: str | None = Field(default=None, min_length=1, max_length=40)
    room_name: str | None = Field(default=None, max_length=200)
    assigned_teacher_id: uuid.UUID | None = None


class ClassroomOut(ORM):
    id: uuid.UUID
    school_id: uuid.UUID
    room_number: str
    room_name: str | None
    assigned_teacher_id: uuid.UUID | None
    created_at: datetime
    out_count: int = 0
    kiosk_online: bool | None = None


# ----------------------------------------------------------------------------------- kiosk
SERIAL_FIELD = Field(default=None, min_length=6, max_length=40, pattern=r"^[A-Za-z0-9\-]+$")


class PairInitRequest(BaseModel):
    device_uid: str = Field(min_length=8, max_length=64, pattern=r"^[A-Za-z0-9_\-:]+$")
    serial_number: str | None = SERIAL_FIELD
    firmware_version: str | None = Field(default=None, max_length=32)
    locale: str | None = Field(default=None, max_length=8)


class PairInitResponse(BaseModel):
    pairing_code: str
    pairing_secret: str
    expires_at: datetime
    expires_in_seconds: int
    pairing_url: str
    poll_interval_seconds: int = 2


class PairStatusResponse(BaseModel):
    status: str  # pending | paired | expired | revoked
    device_api_token: str | None = None
    school_name: str | None = None
    school_id: uuid.UUID | None = None
    room_number: str | None = None
    room_name: str | None = None
    classroom_id: uuid.UUID | None = None
    timezone: str | None = None
    posix_tz: str | None = None
    destinations: list[str] | None = None


class PairClaimRequest(BaseModel):
    pairing_code: str = Field(min_length=8, max_length=12)
    device_uid: str | None = None
    school_id: uuid.UUID | None = None
    classroom_id: uuid.UUID | None = None
    new_room_number: str | None = Field(default=None, max_length=40)
    new_room_name: str | None = Field(default=None, max_length=200)
    name: str | None = Field(default=None, max_length=60)


class HeartbeatRequest(BaseModel):
    firmware_version: str | None = Field(default=None, max_length=32)
    ip_address: str | None = Field(default=None, max_length=64)
    wifi_rssi: int | None = Field(default=None, ge=-127, le=0)
    offline_queue_depth: int = Field(default=0, ge=0, le=100000)
    # Firmware 1.1.0 and newer:
    serial_number: str | None = SERIAL_FIELD
    uptime_seconds: int | None = Field(default=None, ge=0, le=2_000_000_000)
    reset_reason: str | None = Field(default=None, max_length=32, pattern=r"^[A-Za-z0-9_ \-]*$")
    camera_connected: bool | None = None
    capabilities: list[Annotated[str, Field(max_length=32, pattern=r"^[A-Z_]+$")]] | None = Field(default=None, max_length=16)


class PendingCommand(BaseModel):
    id: uuid.UUID
    type: CommandType


class CommandAck(BaseModel):
    succeeded: bool
    message: str | None = Field(default=None, max_length=200)


class KioskConfig(BaseModel):
    school_name: str
    room_number: str
    room_name: str | None
    timezone: str
    posix_tz: str
    destinations: list[str]
    lockdown_active: bool
    emergency: str = "NONE"  # NONE | LOCKDOWN | FIRE: emergencies show sign-in only
    restricted: bool = False  # subscription lapsed beyond the grace period: normal use disabled
    server_time_utc: datetime
    paired: bool = True
    device_name: str | None = None
    command: PendingCommand | None = None  # heartbeat only


class PinVerifyRequest(BaseModel):
    pin: str = Field(pattern=r"^\d{4,8}$")


class ScanResponse(BaseModel):
    detected: bool
    first_name: str | None = None
    last_name: str | None = None
    student_number: str | None = None
    confidence: float = 0.0
    scan_session_id: uuid.UUID | None = None
    card_found: bool = False
    reason: str | None = None
    roster_match: bool = False


class KioskEventIn(BaseModel):
    event_type: EventType
    destination: str | None = Field(default=None, max_length=60)
    first_name: str = NAME_FIELD
    last_name: str = NAME_FIELD
    scan_session_id: uuid.UUID | None = None
    client_timestamp_utc: datetime | None = None
    client_event_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_\-]+$")
    was_offline_queued: bool = False
    entry_method: EntryMethod = EntryMethod.CARD_OCR
    device_uid: str | None = None
    room_id: uuid.UUID | None = None


class KioskEventResult(BaseModel):
    accepted: bool
    event_id: uuid.UUID | None = None
    duplicate: bool = False
    recorded_at_utc: datetime | None = None
    local_time: str | None = None
    is_lockdown_cross_room: bool = False
    error: str | None = None


class KioskBatchIn(BaseModel):
    events: list[KioskEventIn] = Field(max_length=200)


class CommandOut(ORM):
    id: uuid.UUID
    kiosk_device_id: uuid.UUID
    command: CommandType
    status: CommandStatus
    requested_by: str = ""
    created_at: datetime
    expires_at: datetime
    delivered_at: datetime | None
    completed_at: datetime | None
    result_message: str | None


class CommandRequest(BaseModel):
    command: CommandType


class KioskDeviceOut(ORM):
    """Health and placement of one kiosk. Never contains student or sign-in data."""
    id: uuid.UUID
    device_uid: str
    serial_number: str | None
    name: str | None
    organization_id: uuid.UUID | None = None
    organization_name: str | None = None
    school_id: uuid.UUID | None
    school_name: str | None = None
    classroom_id: uuid.UUID | None
    room_number: str | None = None
    room_name: str | None = None
    pairing_status: PairingStatus
    online: bool = False
    firmware_version: str | None
    last_seen_at: datetime | None
    ip_address: str | None
    wifi_rssi: int | None
    offline_queue_depth: int
    camera_connected: bool | None
    uptime_seconds: int | None
    reset_reason: str | None
    capabilities: list[str]
    paired_at: datetime | None
    active_command: CommandOut | None = None


class KioskUpdate(BaseModel):
    classroom_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=60)


# ---------------------------------------------------------------------------------- events
class EventOut(ORM):
    id: uuid.UUID
    school_id: uuid.UUID
    classroom_id: uuid.UUID
    student_id: uuid.UUID
    scanned_first_name: str
    scanned_last_name: str
    event_type: EventType
    destination: str | None
    entry_method: EntryMethod
    recorded_at_utc: datetime
    client_timestamp_utc: datetime | None
    occurred_at_utc: datetime
    was_offline_queued: bool
    is_lockdown_cross_room: bool
    during_lockdown: bool
    notes: str | None
    room_number: str | None = None
    student_name: str | None = None


class EventPage(BaseModel):
    total: int
    items: list[EventOut]


class StaffEventIn(BaseModel):
    student_id: uuid.UUID
    classroom_id: uuid.UUID
    event_type: EventType
    destination: str | None = Field(default=None, max_length=60)
    notes: str | None = Field(default=None, max_length=500)


class OutNowItem(BaseModel):
    event_id: uuid.UUID
    student_id: uuid.UUID
    first_name: str
    last_name: str
    destination: str | None
    classroom_id: uuid.UUID
    room_number: str | None
    signed_out_at_utc: datetime
    minutes_out: int
    overdue: bool
    has_accommodation: bool


# --------------------------------------------------------------------------------- students
class StudentOut(ORM):
    id: uuid.UUID
    school_id: uuid.UUID
    student_number: str | None
    first_name: str
    last_name: str
    homeroom_classroom_id: uuid.UUID | None
    grade: str | None
    auto_registered: bool
    is_active: bool
    created_at: datetime
    has_accommodation: bool = False


class StudentCreate(BaseModel):
    first_name: str = NAME_FIELD
    last_name: str = NAME_FIELD
    student_number: str | None = Field(default=None, max_length=40)
    homeroom_classroom_id: uuid.UUID | None = None
    grade: str | None = Field(default=None, max_length=20)


class StudentUpdate(BaseModel):
    first_name: str | None = Field(default=None, min_length=1, max_length=100)
    last_name: str | None = Field(default=None, min_length=1, max_length=100)
    student_number: str | None = Field(default=None, max_length=40)
    homeroom_classroom_id: uuid.UUID | None = None
    grade: str | None = Field(default=None, max_length=20)
    is_active: bool | None = None


class RosterImportResult(BaseModel):
    created: int
    updated: int
    skipped: int
    errors: list[str]


class LocateResult(BaseModel):
    student: StudentOut
    state: str  # IN_ROOM | OUT | NO_ACTIVITY
    current_room_number: str | None
    current_room_name: str | None
    current_classroom_id: uuid.UUID | None
    destination: str | None
    last_event_type: EventType | None
    last_event_at_utc: datetime | None
    last_event_local: str | None
    homeroom_number: str | None
    is_cross_room: bool
    before_emergency: bool = False  # an emergency is active and the student has not signed in since it started
    timeline: list[EventOut]


# ------------------------------------------------------------------------ exemptions / flags
class ExemptionCreate(BaseModel):
    student_id: uuid.UUID
    reason_category: ExemptionCategory
    reason_notes: str | None = Field(default=None, max_length=2000)
    applies_to_destinations: list[str] = Field(default_factory=lambda: ["ALL"], min_length=1, max_length=7)
    valid_from: datetime | None = None
    valid_until: datetime | None = None


class ExemptionUpdate(BaseModel):
    is_active: bool | None = None
    valid_until: datetime | None = None
    reason_notes: str | None = Field(default=None, max_length=2000)
    applies_to_destinations: list[str] | None = None


class ExemptionOut(BaseModel):
    """Redacted unless the viewer holds an admin role (category + notes are health information)."""

    id: uuid.UUID
    student_id: uuid.UUID
    applies_to_destinations: list[str]
    valid_from: datetime
    valid_until: datetime | None
    is_active: bool
    created_at: datetime
    redacted: bool
    reason_category: ExemptionCategory | None = None
    reason_notes: str | None = None
    created_by_user_id: uuid.UUID | None = None


class FlagOut(BaseModel):
    id: uuid.UUID
    student_id: uuid.UUID
    student_name: str
    flag_type: FlagType
    trigger_details: str
    is_suppressed_by_exemption: bool
    status: FlagStatus
    reviewed_by_user_id: uuid.UUID | None
    reviewed_at: datetime | None
    created_at: datetime


class FlagUpdate(BaseModel):
    status: FlagStatus


# ------------------------------------------------------------------- organizations, locations, billing
class Money(BaseModel):
    currency: str
    amount_cents: int


Plan = Literal["month", "year"]


class BillingState(BaseModel):
    """Whether a location is covered, in words the portal can show directly."""
    state: Literal["ACTIVE", "TRIAL", "GRACE", "RESTRICTED"]
    paid_by: Literal["stripe", "manual"] | None
    subscription_status: SubscriptionStatus
    covered_until: datetime | None
    cancels_at_period_end: bool
    restricted_on: datetime | None
    days_left: int
    plan: Plan | None = None  # of a Stripe subscription; None for payments recorded by hand
    monthly: Money


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=5000)
    # Optional first administrator; they receive a one-time link to choose their password.
    admin_name: str | None = Field(default=None, max_length=200)
    admin_email: EmailStr | None = None


class OrganizationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    contact_name: str | None = Field(default=None, max_length=200)
    contact_email: EmailStr | None = None
    contact_phone: str | None = Field(default=None, max_length=40)
    notes: str | None = Field(default=None, max_length=5000)
    allowed_email_domains: list[str] | None = Field(default=None, max_length=10)

    @field_validator("allowed_email_domains")
    @classmethod
    def _domains(cls, v: list[str] | None):
        return _clean_domains(v)


class OrganizationOut(BaseModel):
    id: uuid.UUID
    name: str
    contact_name: str | None
    contact_email: str | None
    contact_phone: str | None
    notes: str | None = None  # platform operator only
    allowed_email_domains: list[str]
    created_at: datetime
    locations_total: int = 0
    locations_paid: int = 0
    locations_grace: int = 0
    locations_restricted: int = 0
    kiosks_total: int = 0
    kiosks_online: int = 0
    monthly: list[Money] = []
    outstanding: list[Money] = []
    last_payment_at: datetime | None = None


class OrganizationCreated(OrganizationOut):
    password_link: PasswordLink | None = None


class OrganizationDelete(BaseModel):
    """Deletes the organization and every location in it. Both checks are required."""
    confirm_name: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=1, max_length=256)


class PersonCreate(BaseModel):
    full_name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    role: Role | None = None


class LocationCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=400)
    timezone: str = "America/Toronto"
    principal_name: str | None = Field(default=None, max_length=200)
    principal_email: EmailStr | None = None


class LocationUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=200)
    address: str | None = Field(default=None, max_length=400)
    timezone: str | None = None
    organization_id: uuid.UUID | None = None  # platform operator only


class LocationOut(BaseModel):
    """A school as its organization and the platform operator see it: rooms, kiosks and billing. No student data."""
    id: uuid.UUID
    name: str
    address: str | None
    timezone: str
    organization_id: uuid.UUID | None
    organization_name: str | None
    emergency: Literal["NONE", "LOCKDOWN", "FIRE"]
    billing: BillingState
    rooms_total: int = 0
    kiosks_total: int = 0
    kiosks_online: int = 0
    created_at: datetime


class LocationCreated(LocationOut):
    password_link: PasswordLink | None = None


class RoomWithKiosks(BaseModel):
    id: uuid.UUID
    room_number: str
    room_name: str | None
    kiosks: list[KioskDeviceOut]


class LocationDetail(LocationOut):
    rooms: list[RoomWithKiosks]
    unassigned_kiosks: list[KioskDeviceOut]  # reset or not set up yet
    recent_commands: list[CommandOut]


class PaymentOut(ORM):
    id: uuid.UUID
    organization_id: uuid.UUID | None
    organization_name: str | None
    school_id: uuid.UUID | None
    school_name: str | None
    source: PaymentSource
    status: PaymentStatus
    method: PaymentMethod
    currency: str
    amount_due_cents: int
    amount_paid_cents: int
    amount_refunded_cents: int
    reference: str | None
    note: str | None
    period_start: datetime | None
    period_end: datetime | None
    issued_at: datetime
    paid_at: datetime | None
    next_attempt_at: datetime | None
    invoice_url: str | None
    invoice_pdf_url: str | None


class PaymentPage(BaseModel):
    total: int
    items: list[PaymentOut]


class ManualPaymentCreate(BaseModel):
    """A payment received outside Stripe. One entry is recorded per location, each covering that location."""
    school_ids: list[uuid.UUID] = Field(min_length=1, max_length=200)
    amount_cents: int = Field(ge=0, le=100_000_000)  # per location
    currency: str = Field(pattern=r"^[A-Za-z]{3}$")
    method: PaymentMethod
    reference: str | None = Field(default=None, max_length=100)
    note: str | None = Field(default=None, max_length=500)
    received_on: date
    covers_from: date
    covers_until: date  # inclusive

    @field_validator("method")
    @classmethod
    def _method(cls, v: PaymentMethod):
        if v == PaymentMethod.STRIPE:
            raise ValueError("Stripe payments are recorded automatically")
        return v


class PortalRequest(BaseModel):
    school_id: uuid.UUID | None = None


class CheckoutRequest(PortalRequest):
    plan: Plan = "month"


class UrlResponse(BaseModel):
    url: str


class AuditOut(ORM):
    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor: str = "system"  # name to show
    actor_device_id: uuid.UUID | None
    school_id: uuid.UUID | None
    action: str
    target_resource: str | None
    details: dict | None
    ip_address: str | None
    user_agent: str | None
    created_at: datetime


TokenResponse.model_rebuild()
SchoolOut.model_rebuild()
