"""Record retention: sign-in history, flags, card-scan results and audit entries are erased automatically.

Each school chooses 90 or 180 days (default 90). Records not tied to a school use the global default.
Student roster entries are kept; only dated activity is erased. Card images are never stored.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.security import utcnow
from ..models import CardScanSession, HallPassEvent, School, SecurityAuditLog, StudentFlag

log = logging.getLogger("detechtive.retention")


async def purge_expired(db: AsyncSession) -> dict[str, int]:
    now = utcnow()
    counts = {"events": 0, "flags": 0, "scans": 0, "audit": 0}
    rows = (await db.execute(select(School.id, School.record_retention_days))).all()
    for school_id, days in rows:
        cutoff = now - timedelta(days=days or get_settings().data_retention_days)
        counts["events"] += (await db.execute(delete(HallPassEvent).where(
            HallPassEvent.school_id == school_id, HallPassEvent.occurred_at_utc < cutoff))).rowcount or 0
        counts["flags"] += (await db.execute(delete(StudentFlag).where(
            StudentFlag.school_id == school_id, StudentFlag.created_at < cutoff))).rowcount or 0
        counts["audit"] += (await db.execute(delete(SecurityAuditLog).where(
            SecurityAuditLog.school_id == school_id, SecurityAuditLog.created_at < cutoff))).rowcount or 0
    # Records whose school has been deleted (school_id is NULL) use the global default.
    global_cutoff = now - timedelta(days=get_settings().data_retention_days)
    counts["audit"] += (await db.execute(delete(SecurityAuditLog).where(
        SecurityAuditLog.school_id.is_(None), SecurityAuditLog.created_at < global_cutoff))).rowcount or 0
    scan_cutoff = now - timedelta(hours=get_settings().scan_session_ttl_hours)
    counts["scans"] += (await db.execute(delete(CardScanSession).where(
        CardScanSession.created_at < scan_cutoff))).rowcount or 0
    await db.commit()
    if any(counts.values()):
        log.info("retention purge: %s", counts)
    return counts
