"""Record retention: sign-in history, flags, card-scan results and audit entries are erased automatically.

Each school chooses 90 or 180 days (default 90). Records not tied to a school use the global default.
Student roster entries are kept; only dated activity is erased. Card images are never stored.
Payments are the platform operator's financial history, not school records, and are never erased here.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import utcnow
from ..models import (
    CardScanSession,
    HallPassEvent,
    KioskCommand,
    KioskDevice,
    PairingStatus,
    School,
    SecurityAuditLog,
    StripeWebhookEvent,
    StudentFlag,
)

log = logging.getLogger("detechtive.retention")


async def purge_expired(db: AsyncSession) -> dict[str, int]:
    now = utcnow()
    counts = {"events": 0, "flags": 0, "scans": 0, "audit": 0}
    rows = (await db.execute(select(School.id, School.record_retention_days))).all()
    for school_id, days in rows:
        cutoff = now - timedelta(days=days or get_settings().retention_days)
        counts["events"] += (await db.execute(delete(HallPassEvent).where(
            HallPassEvent.school_id == school_id, HallPassEvent.occurred_at_utc < cutoff))).rowcount or 0
        counts["flags"] += (await db.execute(delete(StudentFlag).where(
            StudentFlag.school_id == school_id, StudentFlag.created_at < cutoff))).rowcount or 0
        counts["audit"] += (await db.execute(delete(SecurityAuditLog).where(
            SecurityAuditLog.school_id == school_id, SecurityAuditLog.created_at < cutoff))).rowcount or 0
        await db.execute(delete(KioskCommand).where(KioskCommand.school_id == school_id, KioskCommand.created_at < cutoff))
        await db.commit()  # one school at a time: a long write would keep kiosks waiting
    # Records that belong to no school use the global default.
    global_cutoff = now - timedelta(days=get_settings().retention_days)
    counts["audit"] += (await db.execute(delete(SecurityAuditLog).where(
        SecurityAuditLog.school_id.is_(None), SecurityAuditLog.created_at < global_cutoff))).rowcount or 0
    await db.execute(delete(StripeWebhookEvent).where(StripeWebhookEvent.received_at < global_cutoff))
    # Kiosks that showed a pairing code but were never paired. They get a new record if they try again.
    await db.execute(delete(KioskDevice).where(
        KioskDevice.school_id.is_(None), KioskDevice.pairing_status != PairingStatus.paired,
        KioskDevice.created_at < now - timedelta(days=7)))
    scan_cutoff = now - timedelta(hours=get_settings().scan_session_ttl_hours)
    counts["scans"] += (await db.execute(delete(CardScanSession).where(
        CardScanSession.created_at < scan_cutoff))).rowcount or 0
    await db.commit()
    if any(counts.values()):
        log.info("retention purge: %s", counts)
    return counts
