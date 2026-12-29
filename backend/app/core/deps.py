"""FastAPI dependencies: authenticated staff users, RBAC, tenant scoping, kiosk devices.

Who can reach what:
  * Student records (students, sign-ins, flags, accommodations, live feed, staff list, audit log): only the school's
    own staff. The platform operator and organization admins are refused, always.
  * Locations, rooms, kiosks and billing: the school's administrators, its organization, and the platform operator.
"""
from __future__ import annotations

import uuid
from datetime import timedelta

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import KioskDevice, OrganizationBoard, PairingStatus, RevokedDeviceToken, Role, School, User
from .config import get_settings
from .database import get_db
from .rate_limit import enforce
from .security import as_utc, decode_token, hash_device_token, utcnow

bearer = HTTPBearer(auto_error=False)

# SUPERSUDO and ORG_ADMIN are deliberately NOT school roles: they never read or change student records.
ADMIN_ROLES = {Role.PRINCIPAL, Role.SCHOOL_ADMIN}
STAFF_ROLES = ADMIN_ROLES | {Role.TEACHER}
# May see locations, rooms and kiosks (each limited to its own scope by get_location).
FLEET_ROLES = ADMIN_ROLES | {Role.SUPERSUDO, Role.ORG_ADMIN}

DEVICE_REVOKED = "device_revoked"  # kiosks erase themselves only when they read exactly this
DEVICE_UNKNOWN = "device_unknown"  # kiosks keep everything, and can be paired again without the school's PIN


async def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: AsyncSession = Depends(get_db),
) -> User:
    if creds is None or creds.scheme.lower() != "bearer":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    return await user_from_access_token(creds.credentials, db)


async def user_from_access_token(token: str, db: AsyncSession) -> User:
    try:
        payload = decode_token(token, "access")
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    user = await db.get(User, user_id)
    if user is None or not user.is_active or payload.get("ver") != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session revoked")
    return user


def require_roles(*roles: Role):
    allowed = set(roles)

    async def _dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Insufficient role")
        return user

    return _dep


require_staff = require_roles(*STAFF_ROLES)
require_admin = require_roles(*ADMIN_ROLES)
require_supersudo = require_roles(Role.SUPERSUDO)
require_org_access = require_roles(Role.SUPERSUDO, Role.ORG_ADMIN)
require_fleet = require_roles(*FLEET_ROLES)


def is_admin(user: User) -> bool:
    return user.role in ADMIN_ROLES


def resolve_school_id(user: User, requested: uuid.UUID | None) -> uuid.UUID:
    """Tenant isolation: school users are hard-pinned to their own school."""
    if user.role not in STAFF_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the school's own staff can access school records")
    if user.school_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "User is not assigned to a school")
    if requested is not None and requested != user.school_id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Cross-school access denied")
    return user.school_id


async def get_location(db: AsyncSession, user: User, school_id: uuid.UUID) -> School:
    """A school whose rooms, kiosks and billing this user may see. Never a permission to read student records."""
    school = await db.get(School, school_id)
    if school is not None:
        if user.role == Role.SUPERSUDO:
            return school
        if user.role == Role.ORG_ADMIN and user.organization_id and school.board_id == user.organization_id:
            return school
        if user.role in ADMIN_ROLES and school.id == user.school_id:
            return school
    # 404 rather than 403 avoids confirming that another tenant's school exists
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Location not found")


async def get_organization(db: AsyncSession, user: User, organization_id: uuid.UUID) -> OrganizationBoard:
    org = await db.get(OrganizationBoard, organization_id)
    if org is not None and (
        user.role == Role.SUPERSUDO or (user.role == Role.ORG_ADMIN and org.id == user.organization_id)
    ):
        return org
    raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")


def ensure_same_school(user: User, school_id: uuid.UUID | None) -> None:
    if user.role not in STAFF_ROLES:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only the school's own staff can access school records")
    if school_id is None or school_id != user.school_id:
        # 404 rather than 403 avoids leaking existence of other tenants' resources
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")


async def get_school_or_404(db: AsyncSession, school_id: uuid.UUID) -> School:
    school = await db.get(School, school_id)
    if school is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "School not found")
    return school


async def get_paired_device(
    request: Request,
    x_device_token: str | None = Header(default=None, alias="X-Device-Token"),
    x_device_uid: str | None = Header(default=None, alias="X-Device-UID"),
    db: AsyncSession = Depends(get_db),
) -> KioskDevice:
    if not x_device_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing device token")
    enforce(request, "kiosk", get_settings().rate_limit_kiosk_per_minute, key_suffix=x_device_token[-16:])
    token_hash = hash_device_token(x_device_token)
    device = (
        await db.execute(select(KioskDevice).where(KioskDevice.api_token_hash == token_hash))
    ).scalar_one_or_none()
    if device is None or device.pairing_status != PairingStatus.paired or device.classroom_id is None:
        # Only access that was ended on purpose. An unknown kiosk (new server, restored backup) keeps its settings and
        # its waiting sign-ins, and carries on by itself once the right database is back.
        revoked = await db.get(RevokedDeviceToken, token_hash)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, DEVICE_REVOKED if revoked else DEVICE_UNKNOWN)
    if x_device_uid and x_device_uid != device.device_uid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Device identity mismatch")
    request.state.previous_seen_at = device.last_seen_at
    # Card frames arrive several times a second; writing each one to the database would only slow down sign-ins.
    if device.last_seen_at is None or utcnow() - as_utc(device.last_seen_at) > timedelta(seconds=10):
        device.last_seen_at = utcnow()
    return device
