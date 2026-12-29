"""Audit entries with readable names instead of ids."""
from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import KioskDevice, Role, SecurityAuditLog, User
from ..schemas import AuditOut


async def keep_actor_name(db: AsyncSession, name: str, *, user_id: uuid.UUID | None = None, device_id: uuid.UUID | None = None) -> None:
    """Call before deleting an account or kiosk: its past audit entries keep showing who did them."""
    cond = SecurityAuditLog.actor_user_id == user_id if user_id else SecurityAuditLog.actor_device_id == device_id
    await db.execute(update(SecurityAuditLog).where(cond).values(actor_name=f"{name} (removed)"[:200]))


async def audit_out(db: AsyncSession, rows: Sequence[SecurityAuditLog]) -> list[AuditOut]:
    user_ids = {r.actor_user_id for r in rows if r.actor_user_id}
    device_ids = {r.actor_device_id for r in rows if r.actor_device_id}
    users = {u.id: u for u in (await db.execute(select(User).where(User.id.in_(user_ids)))).scalars()} if user_ids else {}
    devices = {d.id: d for d in (await db.execute(select(KioskDevice).where(KioskDevice.id.in_(device_ids)))).scalars()} if device_ids else {}
    out = []
    for r in rows:
        item = AuditOut.model_validate(r)
        if u := users.get(r.actor_user_id):
            suffix = {Role.SUPERSUDO: "", Role.ORG_ADMIN: " (organization)"}.get(u.role, "")
            item.actor = "EduSafe support" if u.role == Role.SUPERSUDO else u.full_name + suffix
        elif d := devices.get(r.actor_device_id):
            item.actor = f"Kiosk {d.name or d.serial_number or d.device_uid}"
        elif r.actor_name:
            item.actor = r.actor_name
        out.append(item)
    return out
