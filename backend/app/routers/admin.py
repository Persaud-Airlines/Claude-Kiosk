"""The platform operator's overview: who pays, what is owed, which kiosks need attention. No student data."""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.config import get_settings
from ..core.database import get_db
from ..core.deps import require_supersudo
from ..core.security import utcnow
from ..models import KioskDevice, OrganizationBoard, PairingStatus, Payment, PaymentStatus, School, SecurityAuditLog, User
from ..schemas import AuditOut, PaymentOut
from ..services import stripe_gateway
from ..services.audit_view import audit_out
from ..services.billing_policy import coverage, monthly_revenue
from ..services.directory import location_views, money
from ..services.fleet import is_online
from ..services.payments import outstanding, received_between

router = APIRouter(prefix="/api/v1/admin", tags=["platform operator"])

# The operator's own actions. A school's audit entries always carry its school_id and are never listed here.
OPERATOR_LOG = (
    "CREATE_ORGANIZATION", "UPDATE_ORGANIZATION", "DELETE_ORGANIZATION", "CREATE_LOCATION", "DELETE_SCHOOL", "CREATE_USER",
    "UPDATE_USER", "DELETE_USER", "PASSWORD_LINK_CREATED", "RECORD_PAYMENT", "VOID_PAYMENT", "SYNC_PAYMENTS",
)


@router.get("/overview")
async def overview(_: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)):
    schools = (await db.execute(select(School).order_by(School.name))).scalars().all()
    devices = (await db.execute(select(KioskDevice).where(
        KioskDevice.pairing_status == PairingStatus.paired, KioskDevice.school_id.is_not(None)))).scalars().all()
    recurring: dict[str, int] = defaultdict(int)
    states: dict[str, int] = {"ACTIVE": 0, "TRIAL": 0, "GRACE": 0, "RESTRICTED": 0}
    for sc in schools:
        currency, cents = monthly_revenue(sc)
        if cents:
            recurring[currency] += cents
        states[coverage(sc).state] += 1
    s = get_settings()
    zone = ZoneInfo(s.business_timezone)
    month = datetime.combine(datetime.now(zone).date().replace(day=1), time.min, tzinfo=zone)
    unpaid = await location_views(db, [sc for sc in schools if coverage(sc).state in ("GRACE", "RESTRICTED")])
    failed = (await db.execute(select(Payment).where(Payment.status == PaymentStatus.FAILED)
                               .order_by(Payment.issued_at.desc()).limit(10))).scalars().all()
    offline: dict = defaultdict(int)
    for d in devices:
        if not is_online(d):
            offline[d.school_id] += 1
    return {
        "organizations": (await db.execute(select(func.count()).select_from(OrganizationBoard))).scalar_one(),
        "locations": len(schools),
        "locations_by_state": states,
        "kiosks_total": len(devices),
        "kiosks_online": sum(1 for d in devices if is_online(d)),
        "recurring_monthly": [m.model_dump() for m in money(recurring)],
        "received_this_month": [m.model_dump() for m in money(await received_between(db, month, utcnow() + timedelta(days=1)))],
        "outstanding": [m.model_dump() for m in money(await outstanding(db))],
        "unpaid_locations": sorted(unpaid, key=lambda x: (x.billing.state != "RESTRICTED", x.billing.days_left, x.name)),
        "failed_payments": [PaymentOut.model_validate(p) for p in failed],
        "offline_kiosks": sorted(({"school_id": str(sc.id), "school_name": sc.name, "offline": offline[sc.id]}
                                  for sc in schools if offline.get(sc.id)), key=lambda x: -x["offline"])[:10],
        "stripe_configured": stripe_gateway.configured(),
        "stripe_setup_outdated": stripe_gateway.configured() and not all(
            (s.stripe_webhook_secret, s.stripe_price_month, s.stripe_price_year, s.stripe_portal_configuration)),
    }


@router.get("/activity", response_model=list[AuditOut])
async def activity(
    limit: int = Query(default=200, ge=1, le=1000), _: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)
):
    """What was created, changed, paid and deleted at platform level, including the records kept after deletions."""
    rows = (await db.execute(
        select(SecurityAuditLog).where(SecurityAuditLog.school_id.is_(None), SecurityAuditLog.action.in_(OPERATOR_LOG))
        .order_by(SecurityAuditLog.created_at.desc()).limit(limit))).scalars().all()
    return await audit_out(db, rows)
