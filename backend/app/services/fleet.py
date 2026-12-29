"""Kiosks as physical units: health, names, remote commands, and what happens on reset, removal or re-pairing.

How a command travels: a person queues it in the portal, the kiosk receives it in its next heartbeat response, carries
it out and confirms it. Until it is confirmed the server keeps offering it, and the kiosk remembers the last command it
ran, so a lost reply can neither lose a command nor run it twice.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import delete, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import as_utc, utcnow
from ..models import (
    Classroom,
    CommandStatus,
    CommandType,
    HallPassEvent,
    KioskCommand,
    KioskDevice,
    OrganizationBoard,
    PairingStatus,
    RevokedDeviceToken,
    Role,
    School,
    SecurityAuditLog,
    User,
)
from ..schemas import CommandOut, KioskDeviceOut
from .timeutil import emergency_of

ACTIVE = (CommandStatus.PENDING, CommandStatus.DELIVERED)
# A restart ordered now must not fire hours later in the middle of a class. A reset has to reach the kiosk eventually.
TIME_TO_LIVE = {
    CommandType.RESTART: timedelta(minutes=10),
    CommandType.IDENTIFY: timedelta(minutes=2),
    CommandType.FACTORY_RESET: timedelta(days=30),
}
REQUESTED_BY = {
    Role.SUPERSUDO: "EduSafe support",
    Role.ORG_ADMIN: "Organization",
    Role.PRINCIPAL: "School",
    Role.SCHOOL_ADMIN: "School",
}
COMMANDS_SINCE_FIRMWARE = "1.1.0"


def is_online(device: KioskDevice) -> bool:
    if device.last_seen_at is None or device.pairing_status != PairingStatus.paired:
        return False
    return utcnow() - as_utc(device.last_seen_at) < timedelta(seconds=get_settings().kiosk_online_window_seconds)


async def remember_revoked(db: AsyncSession, *conds) -> None:
    """Notes the current access of the matching kiosks as ended. Call before deleting or unbinding them."""
    hashes = (await db.execute(select(KioskDevice.api_token_hash).where(KioskDevice.api_token_hash.is_not(None), *conds))).scalars().all()
    for h in hashes:
        await db.merge(RevokedDeviceToken(token_hash=h, revoked_at=utcnow()))


async def unbind(db: AsyncSession, device: KioskDevice) -> None:
    """Ends the kiosk's access and frees its room. The unit erases itself the next time it contacts the server."""
    await remember_revoked(db, KioskDevice.id == device.id)
    device.pairing_status = PairingStatus.unpaired
    device.api_token_hash = None
    device.pending_token_encrypted = None
    device.pairing_secret_hash = None
    device.classroom_id = None


# --------------------------------------------------------------------------------------------------------- views
def command_out(c: KioskCommand) -> CommandOut:
    out = CommandOut.model_validate(c)
    out.requested_by = REQUESTED_BY.get(c.requested_by_role, "Staff")
    return out


async def device_views(db: AsyncSession, devices: Sequence[KioskDevice]) -> list[KioskDeviceOut]:
    """Device health with its place in the organization > location > room hierarchy. Contains no student data."""
    if not devices:
        return []
    room_ids = {d.classroom_id for d in devices if d.classroom_id}
    school_ids = {d.school_id for d in devices if d.school_id}
    rooms = {r.id: r for r in (await db.execute(select(Classroom).where(Classroom.id.in_(room_ids)))).scalars()}
    schools = {s.id: s for s in (await db.execute(select(School).where(School.id.in_(school_ids)))).scalars()}
    org_ids = {s.board_id for s in schools.values() if s.board_id}
    orgs = {o.id: o for o in (await db.execute(select(OrganizationBoard).where(OrganizationBoard.id.in_(org_ids)))).scalars()}
    now = utcnow()
    active: dict[uuid.UUID, KioskCommand] = {}
    for c in (
        await db.execute(
            select(KioskCommand)
            .where(KioskCommand.kiosk_device_id.in_([d.id for d in devices]), KioskCommand.status.in_(ACTIVE),
                   KioskCommand.expires_at > now)
            .order_by(KioskCommand.created_at)
        )
    ).scalars():
        active.setdefault(c.kiosk_device_id, c)
    out = []
    for d in devices:
        view = KioskDeviceOut.model_validate(d)
        room, school = rooms.get(d.classroom_id), schools.get(d.school_id)
        org = orgs.get(school.board_id) if school else None
        view.online = is_online(d)
        view.room_number, view.room_name = (room.room_number, room.room_name) if room else (None, None)
        view.school_name = school.name if school else None
        view.organization_id, view.organization_name = (org.id, org.name) if org else (None, None)
        view.active_command = command_out(active[d.id]) if d.id in active else None
        out.append(view)
    return out


# ------------------------------------------------------------------------------------------------------ commands
async def expire_stale(db: AsyncSession, device_id: uuid.UUID | None = None) -> None:
    now = utcnow()
    conds = [KioskCommand.status.in_(ACTIVE), KioskCommand.expires_at <= now]
    if device_id is not None:
        conds.append(KioskCommand.kiosk_device_id == device_id)
    for c in (await db.execute(select(KioskCommand).where(*conds))).scalars().all():
        c.result_message = (
            "The kiosk did not connect in time" if c.status == CommandStatus.PENDING else "The kiosk did not confirm it"
        )
        c.status = CommandStatus.EXPIRED
        c.completed_at = now


async def _active_commands(db: AsyncSession, device_id: uuid.UUID) -> list[KioskCommand]:
    await expire_stale(db, device_id)
    return list(
        (
            await db.execute(
                select(KioskCommand)
                .where(KioskCommand.kiosk_device_id == device_id, KioskCommand.status.in_(ACTIVE))
                .order_by(KioskCommand.created_at)
            )
        ).scalars()
    )


def _conflict(message: str) -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, message)


async def queue_command(
    db: AsyncSession, device: KioskDevice, school: School, command: CommandType, user: User
) -> KioskCommand:
    if device.pairing_status != PairingStatus.paired:
        raise _conflict("This kiosk is not paired, so it cannot receive commands")
    if emergency_of(school) != "NONE":
        raise _conflict(f"{school.name} has an active emergency. Kiosk commands are blocked until it ends, "
                        "so students can keep signing in")
    active = await _active_commands(db, device.id)
    for c in active:
        if c.command == command:
            return c  # pressing the button twice is one command
    if any(c.command == CommandType.FACTORY_RESET for c in active):
        raise _conflict("A factory reset is already waiting for this kiosk")
    now = utcnow()
    supported = command.value in (device.capabilities or [])
    if not supported and command != CommandType.FACTORY_RESET:
        raise _conflict(f"This kiosk's software ({device.firmware_version or 'unknown'}) cannot do this yet. "
                        f"It needs version {COMMANDS_SINCE_FIRMWARE} or newer")
    if command == CommandType.FACTORY_RESET:
        for c in active:
            c.status, c.completed_at, c.result_message = CommandStatus.CANCELLED, now, "Replaced by a factory reset"
    cmd = KioskCommand(
        kiosk_device_id=device.id, school_id=school.id, command=command, status=CommandStatus.PENDING,
        requested_by_user_id=user.id, requested_by_role=user.role, expires_at=now + TIME_TO_LIVE[command],
    )
    if command == CommandType.FACTORY_RESET and not supported:
        # Older software cannot confirm commands, but it does erase itself when its access is withdrawn.
        await unbind(db, device)
        cmd.status, cmd.completed_at = CommandStatus.SUCCEEDED, now
        cmd.result_message = "Access withdrawn. The kiosk erases itself the next time it connects"
    db.add(cmd)
    await db.flush()
    return cmd


async def next_command(db: AsyncSession, device: KioskDevice, school: School) -> KioskCommand | None:
    """The command to hand to a kiosk that just checked in. Nothing is delivered during an emergency."""
    active = await _active_commands(db, device.id)
    if not active or emergency_of(school) != "NONE":
        return None
    cmd = active[0]
    if cmd.status == CommandStatus.PENDING:
        cmd.status, cmd.delivered_at = CommandStatus.DELIVERED, utcnow()
    return cmd


async def acknowledge(
    db: AsyncSession, device: KioskDevice, command_id: uuid.UUID, succeeded: bool, message: str | None
) -> KioskCommand | None:
    cmd = await db.get(KioskCommand, command_id)
    if cmd is None or cmd.kiosk_device_id != device.id:
        return None
    if cmd.status in (CommandStatus.SUCCEEDED, CommandStatus.FAILED):
        return cmd  # repeated confirmation after a lost reply
    # A confirmation that arrives after expiry or cancellation still describes what really happened.
    cmd.status = CommandStatus.SUCCEEDED if succeeded else CommandStatus.FAILED
    cmd.completed_at = utcnow()
    cmd.result_message = (message or "").strip()[:200] or None
    if succeeded and cmd.command == CommandType.FACTORY_RESET:
        await unbind(db, device)
    return cmd


async def cancel_command(db: AsyncSession, device: KioskDevice, command_id: uuid.UUID) -> KioskCommand:
    cmd = await db.get(KioskCommand, command_id)
    if cmd is None or cmd.kiosk_device_id != device.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if cmd.status != CommandStatus.PENDING:
        raise _conflict("The kiosk has already received this command")
    cmd.status, cmd.completed_at = CommandStatus.CANCELLED, utcnow()
    return cmd


# ---------------------------------------------------------------------------------------- one unit, several lives
async def adopt_earlier_records(db: AsyncSession, device: KioskDevice) -> int:
    """A factory reset gives a kiosk a new identity, but its serial number stays. When the same unit is paired again,
    its earlier records in this school are folded into the new one, so it keeps its name and history.

    Records in other schools are left alone: the serial number is reported by the device itself, so it must never let
    one school affect another school's kiosks.
    """
    if not device.serial_number or device.school_id is None:
        return 0
    earlier = (
        await db.execute(
            select(KioskDevice)
            .where(KioskDevice.serial_number == device.serial_number, KioskDevice.id != device.id,
                   or_(KioskDevice.school_id == device.school_id, KioskDevice.school_id.is_(None)))
            .order_by(KioskDevice.created_at.desc())
        )
    ).scalars().all()
    for old in earlier:
        if old.school_id == device.school_id:
            device.name = device.name or old.name
            await db.execute(update(KioskCommand).where(KioskCommand.kiosk_device_id == old.id).values(kiosk_device_id=device.id))
            await db.execute(update(HallPassEvent).where(HallPassEvent.kiosk_device_id == old.id).values(kiosk_device_id=device.id))
            await db.execute(update(SecurityAuditLog).where(SecurityAuditLog.actor_device_id == old.id).values(actor_device_id=device.id))
        await db.execute(delete(KioskDevice).where(KioskDevice.id == old.id))
    return len(earlier)
