"""Managing kiosks: pair, name, move, command, remove.

Open to the school's administrators, its organization and the platform operator, each within their own scope.
Everything returned here is device health; there is no student or sign-in data.
"""
from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.database import get_db
from ..core.deps import get_location, get_organization, require_admin, require_fleet
from ..core.rate_limit import enforce
from ..core.security import generate_device_token, hash_device_token, normalize_pairing_code, utcnow
from ..models import (
    Classroom,
    KioskCommand,
    KioskDevice,
    OrganizationBoard,
    PairingStatus,
    Role,
    School,
    SecurityAuditLog,
    User,
)
from ..schemas import AuditOut, CommandOut, CommandRequest, KioskDeviceOut, KioskUpdate, PairClaimRequest
from ..services.audit_view import audit_out, keep_actor_name
from ..services.fleet import adopt_earlier_records, cancel_command, command_out, device_views, expire_stale, is_online, queue_command, remember_revoked, unbind

router = APIRouter(prefix="/api/v1/kiosks", tags=["kiosks"])


async def _device(db: AsyncSession, user: User, device_id: uuid.UUID) -> tuple[KioskDevice, School]:
    device = await db.get(KioskDevice, device_id)
    if device is None or device.school_id is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Kiosk not found")
    return device, await get_location(db, user, device.school_id)


async def _view(db: AsyncSession, device: KioskDevice) -> KioskDeviceOut:
    return (await device_views(db, [device]))[0]


def _label(d: KioskDevice) -> str:
    return d.name or d.serial_number or d.device_uid


@router.post("/claim", response_model=KioskDeviceOut)
async def claim_pairing_code(
    body: PairClaimRequest, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Someone enters the XXXX-XXXX code shown on the kiosk and chooses its room."""
    enforce(request, "pair-claim", 15, key_suffix=str(user.id))
    school_id = body.school_id or user.school_id
    if school_id is None:
        raise HTTPException(422, "Choose the location this kiosk belongs to")
    school = await get_location(db, user, school_id)
    code = normalize_pairing_code(body.pairing_code)
    if not code:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Pairing code must be 8 characters (XXXX-XXXX)")
    q = select(KioskDevice).where(KioskDevice.pairing_code == code, KioskDevice.pairing_code_expires_at > utcnow())
    if body.device_uid:
        q = q.where(KioskDevice.device_uid == body.device_uid)
    device = (await db.execute(q.limit(1))).scalar_one_or_none()
    if device is None:
        await audit(db, "PAIR_KIOSK_FAILED", request=request, actor_user_id=user.id, school_id=school.id,
                    target=f"code:{code}", commit=True)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Pairing code not found or expired")
    if device.school_id and device.school_id != school.id and device.pairing_status == PairingStatus.paired:
        raise HTTPException(status.HTTP_409_CONFLICT, "This kiosk belongs to another location; remove it there first")

    if body.classroom_id:
        room = await db.get(Classroom, body.classroom_id)
        if room is None or room.school_id != school.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found")
    elif body.new_room_number and body.new_room_number.strip():
        number = body.new_room_number.strip()
        room = (await db.execute(select(Classroom).where(
            Classroom.school_id == school.id, Classroom.room_number == number))).scalar_one_or_none()
        if room is None:
            room = Classroom(school_id=school.id, room_number=number, room_name=(body.new_room_name or "").strip() or None)
            db.add(room)
            await db.flush()
    else:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Choose a room or enter a new room number")

    token = generate_device_token()
    device.school_id = school.id
    device.classroom_id = room.id
    device.api_token_hash = hash_device_token(token)
    device.pending_token_encrypted = token
    device.pairing_status = PairingStatus.paired
    device.pairing_code = None
    device.pairing_code_expires_at = None
    device.paired_at = utcnow()
    device.paired_by_user_id = user.id
    device.name = (body.name or "").strip() or None
    await db.flush()
    returning = await adopt_earlier_records(db, device)
    await audit(db, "PAIR_KIOSK", request=request, actor_user_id=user.id, actor_device_id=device.id, school_id=school.id,
                target=f"device:{device.device_uid}",
                details={"room": room.room_number, "serial_number": device.serial_number, "paired_again": bool(returning)})
    await db.commit()
    return await _view(db, device)


@router.get("", response_model=list[KioskDeviceOut])
async def list_kiosks(
    school_id: uuid.UUID | None = None,
    organization_id: uuid.UUID | None = None,
    q: str | None = Query(default=None, max_length=100),
    state: Literal["online", "offline", "unpaired"] | None = None,
    limit: int = Query(default=500, ge=1, le=2000),
    user: User = Depends(require_fleet),
    db: AsyncSession = Depends(get_db),
):
    """Search by name, serial number, room or location. Without filters: every kiosk the user is responsible for."""
    stmt = (
        select(KioskDevice)
        .join(School, School.id == KioskDevice.school_id)
        .outerjoin(Classroom, Classroom.id == KioskDevice.classroom_id)
        .outerjoin(OrganizationBoard, OrganizationBoard.id == School.board_id)
    )
    if user.role in (Role.PRINCIPAL, Role.SCHOOL_ADMIN) and school_id is None:
        school_id = user.school_id
    if school_id is not None:
        stmt = stmt.where(School.id == (await get_location(db, user, school_id)).id)
    elif user.role == Role.ORG_ADMIN:
        stmt = stmt.where(School.board_id == user.organization_id)
    if organization_id is not None:
        if user.role not in (Role.SUPERSUDO, Role.ORG_ADMIN):
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
        stmt = stmt.where(School.board_id == (await get_organization(db, user, organization_id)).id)
    if q and (needle := q.strip().lower()):
        fields = (KioskDevice.name, KioskDevice.serial_number, KioskDevice.device_uid, Classroom.room_number, School.name,
                  OrganizationBoard.name)
        stmt = stmt.where(or_(*(func.lower(f).contains(needle, autoescape=True) for f in fields)))
    if state == "unpaired":
        stmt = stmt.where(KioskDevice.pairing_status != PairingStatus.paired)
    elif state:
        stmt = stmt.where(KioskDevice.pairing_status == PairingStatus.paired)
    rows = list((await db.execute(stmt.order_by(School.name, Classroom.room_number, KioskDevice.name))).scalars())
    if state in ("online", "offline"):
        rows = [d for d in rows if is_online(d) == (state == "online")]
    return await device_views(db, rows[:limit])


@router.get("/{device_id}", response_model=KioskDeviceOut)
async def read_kiosk(device_id: uuid.UUID, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)):
    device, _ = await _device(db, user, device_id)
    return await _view(db, device)


@router.patch("/{device_id}", response_model=KioskDeviceOut)
async def update_kiosk(
    device_id: uuid.UUID, body: KioskUpdate, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Rename a kiosk or move it to another room of the same location. The kiosk picks it up within 30 seconds."""
    device, school = await _device(db, user, device_id)
    data = body.model_dump(exclude_unset=True)
    details: dict[str, str | None] = {}
    if "name" in data:
        device.name = (data["name"] or "").strip() or None
        details["name"] = device.name
    if data.get("classroom_id"):
        if device.pairing_status != PairingStatus.paired:
            raise HTTPException(status.HTTP_409_CONFLICT, "This kiosk is not paired. Pair it again to give it a room")
        room = await db.get(Classroom, data["classroom_id"])
        if room is None or room.school_id != school.id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Room not found")
        device.classroom_id = room.id
        details["room"] = room.room_number
    if details:
        await audit(db, "UPDATE_KIOSK", request=request, actor_user_id=user.id, school_id=school.id,
                    target=f"device:{device.device_uid}", details=details)
    await db.commit()
    return await _view(db, device)


# ------------------------------------------------------------------------------------------------------ commands
@router.post("/{device_id}/commands", response_model=CommandOut, status_code=201)
async def send_command(
    device_id: uuid.UUID, body: CommandRequest, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """RESTART, IDENTIFY or FACTORY_RESET. Refused while the school has a lockdown or fire emergency."""
    enforce(request, "kiosk-command", 60, key_suffix=str(user.id))
    device, school = await _device(db, user, device_id)
    cmd = await queue_command(db, device, school, body.command, user)
    await audit(db, "KIOSK_COMMAND", request=request, actor_user_id=user.id, school_id=school.id,
                target=f"device:{device.device_uid}", details={"command": body.command.value, "kiosk": _label(device)})
    await db.commit()
    return command_out(cmd)


@router.get("/{device_id}/commands", response_model=list[CommandOut])
async def list_commands(device_id: uuid.UUID, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)):
    device, _ = await _device(db, user, device_id)
    await expire_stale(db, device.id)
    await db.commit()
    rows = (await db.execute(select(KioskCommand).where(KioskCommand.kiosk_device_id == device.id)
                             .order_by(KioskCommand.created_at.desc()).limit(50))).scalars()
    return [command_out(c) for c in rows]


@router.delete("/{device_id}/commands/{command_id}", response_model=CommandOut)
async def withdraw_command(
    device_id: uuid.UUID, command_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Cancels a command the kiosk has not received yet."""
    device, school = await _device(db, user, device_id)
    cmd = await cancel_command(db, device, command_id)
    await audit(db, "KIOSK_COMMAND_CANCELLED", request=request, actor_user_id=user.id, school_id=school.id,
                target=f"device:{device.device_uid}", details={"command": cmd.command.value, "kiosk": _label(device)})
    await db.commit()
    return command_out(cmd)


@router.get("/{device_id}/log", response_model=list[AuditOut])
async def device_log(
    device_id: uuid.UUID, limit: int = Query(default=100, ge=1, le=500),
    user: User = Depends(require_admin), db: AsyncSession = Depends(get_db),
):
    """Everything that happened to one kiosk: pairing, commands, restarts, connection losses, PIN attempts."""
    device, school = await _device(db, user, device_id)
    rows = (await db.execute(
        select(SecurityAuditLog)
        .where(SecurityAuditLog.school_id == school.id,
               or_(SecurityAuditLog.actor_device_id == device.id, SecurityAuditLog.target_resource == f"device:{device.device_uid}"))
        .order_by(SecurityAuditLog.created_at.desc()).limit(limit))).scalars().all()
    return await audit_out(db, rows)


# ------------------------------------------------------------------------------------------------ ending access
@router.post("/{device_id}/revoke", response_model=KioskDeviceOut)
async def revoke_kiosk(
    device_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Withdraws access at once (for a lost unit) but keeps the record. The kiosk erases itself when it next connects."""
    device, school = await _device(db, user, device_id)
    await unbind(db, device)
    device.pairing_status = PairingStatus.revoked
    await audit(db, "REVOKE_KIOSK", request=request, actor_user_id=user.id, school_id=school.id,
                target=f"device:{device.device_uid}", details={"kiosk": _label(device)})
    await db.commit()
    return await _view(db, device)


@router.delete("/{device_id}", status_code=204)
async def delete_kiosk(
    device_id: uuid.UUID, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Removes the kiosk from the location at once. The unit erases itself the next time it connects."""
    device, school = await _device(db, user, device_id)
    await audit(db, "DELETE_KIOSK", request=request, actor_user_id=user.id, school_id=school.id,
                target=f"device:{device.device_uid}",
                details={"kiosk": _label(device), "serial_number": device.serial_number,
                         "unsent_sign_ins": device.offline_queue_depth})
    await remember_revoked(db, KioskDevice.id == device.id)
    await keep_actor_name(db, f"Kiosk {_label(device)}", device_id=device.id)
    await db.delete(device)
    await db.commit()
