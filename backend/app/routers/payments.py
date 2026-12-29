"""Payment history. The operator sees every organization; an organization sees its own; a school that pays for itself
sees its own."""
from __future__ import annotations

import asyncio
import csv
import io
import uuid
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.config import get_settings
from ..core.database import get_db, get_sessionmaker
from ..core.deps import get_location, get_organization, require_fleet, require_supersudo
from ..models import OrganizationBoard, Payment, PaymentMethod, PaymentSource, PaymentStatus, Role, School, User
from ..schemas import ManualPaymentCreate, PaymentOut, PaymentPage
from ..services import stripe_gateway
from ..services.directory import money
from ..services.payments import outstanding, received_between, refresh_paid_until, sync_from_stripe

router = APIRouter(prefix="/api/v1/payments", tags=["payments"])
_sync_lock = asyncio.Lock()


def _business_zone() -> ZoneInfo:
    return ZoneInfo(get_settings().business_timezone)


def _day_start(d: date) -> datetime:
    return datetime.combine(d, time.min, tzinfo=_business_zone())


async def _scope(db: AsyncSession, user: User, organization_id: uuid.UUID | None, school_id: uuid.UUID | None) -> list:
    """SQL conditions that limit a query to what this user may see."""
    conds = []
    if user.role in (Role.PRINCIPAL, Role.SCHOOL_ADMIN):
        conds.append(Payment.school_id == (await get_location(db, user, school_id or user.school_id)).id)
        return conds
    if user.role == Role.ORG_ADMIN:
        organization_id = organization_id or user.organization_id
    if organization_id is not None:
        conds.append(Payment.organization_id == (await get_organization(db, user, organization_id)).id)
    if school_id is not None:
        conds.append(Payment.school_id == (await get_location(db, user, school_id)).id)
    return conds


def _filters(status_: list[PaymentStatus] | None, since: date | None, until: date | None, q: str | None) -> list:
    conds = []
    if status_:
        conds.append(Payment.status.in_(status_))
    if since:
        conds.append(Payment.issued_at >= _day_start(since))
    if until:
        conds.append(Payment.issued_at < _day_start(until + timedelta(days=1)))
    if q and (needle := q.strip().lower()):
        conds.append(or_(*(func.lower(f).contains(needle, autoescape=True)
                           for f in (Payment.organization_name, Payment.school_name, Payment.reference))))
    return conds


@router.get("", response_model=PaymentPage)
async def list_payments(
    organization_id: uuid.UUID | None = None,
    school_id: uuid.UUID | None = None,
    status_filter: list[PaymentStatus] | None = Query(default=None, alias="status"),
    since: date | None = None,
    until: date | None = None,
    q: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(require_fleet),
    db: AsyncSession = Depends(get_db),
):
    conds = await _scope(db, user, organization_id, school_id) + _filters(status_filter, since, until, q)
    total = (await db.execute(select(func.count()).select_from(Payment).where(*conds))).scalar_one()
    rows = (await db.execute(select(Payment).where(*conds).order_by(Payment.issued_at.desc(), Payment.created_at.desc())
                             .limit(limit).offset(offset))).scalars().all()
    items = [PaymentOut.model_validate(r) for r in rows]
    if user.role != Role.SUPERSUDO:
        for i in items:
            i.note = None  # the operator's private note
    return PaymentPage(total=total, items=items)


@router.get("/summary")
async def payment_summary(
    organization_id: uuid.UUID | None = None, months: int = Query(default=12, ge=1, le=36),
    user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db),
):
    """Received this month, still owed, and received per month. Refunds are already taken off."""
    conds = await _scope(db, user, organization_id, None)
    today = datetime.now(_business_zone()).date()
    first = today.replace(day=1)
    starts = [first]
    for _ in range(months - 1):
        starts.append((starts[-1] - timedelta(days=1)).replace(day=1))
    series = []
    for start in reversed(starts):
        end = (start + timedelta(days=32)).replace(day=1)
        series.append({"month": start.isoformat()[:7],
                       "received": [m.model_dump() for m in money(await received_between(db, _day_start(start), _day_start(end), *conds))]})
    return {
        "received_this_month": series[-1]["received"],
        "outstanding": [m.model_dump() for m in money(await outstanding(db, *conds))],
        "months": series,
        "stripe_configured": stripe_gateway.configured(),
        "currency": get_settings().billing_currency.lower(),
        "price_cents": get_settings().school_monthly_price_cents,
    }


def _cell(value) -> str:
    """Spreadsheet programs run cells that start with these characters as formulas."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


@router.get("/export.csv")
async def export_payments(
    organization_id: uuid.UUID | None = None, school_id: uuid.UUID | None = None,
    status_filter: list[PaymentStatus] | None = Query(default=None, alias="status"),
    since: date | None = None, until: date | None = None, q: str | None = Query(default=None, max_length=100),
    user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db),
):
    conds = await _scope(db, user, organization_id, school_id) + _filters(status_filter, since, until, q)
    rows = (await db.execute(select(Payment).where(*conds).order_by(Payment.issued_at.desc()))).scalars()
    zone = _business_zone()

    def day(value: datetime | None) -> str:
        return value.astimezone(zone).date().isoformat() if value else ""

    def amount(cents: int) -> str:
        return f"{cents / 100:.2f}"

    buf = io.StringIO()
    out = csv.writer(buf)
    out.writerow(["Issued", "Paid", "Organization", "Location", "Status", "Method", "Reference", "Currency", "Due", "Paid amount",
                  "Refunded", "Covers from", "Covers until"])
    for p in rows:
        out.writerow([day(p.issued_at), day(p.paid_at), _cell(p.organization_name), _cell(p.school_name), p.status.value,
                      p.method.value, _cell(p.reference), p.currency.upper(), amount(p.amount_due_cents),
                      amount(p.amount_paid_cents), amount(p.amount_refunded_cents), day(p.period_start), day(p.period_end)])
    # The byte-order mark makes Excel read accented names correctly.
    return Response("\ufeff" + buf.getvalue(), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="edusafe-payments-{date.today().isoformat()}.csv"'})


# ------------------------------------------------------------------------------------------------ operator only
@router.post("/manual", response_model=list[PaymentOut], status_code=201)
async def record_manual_payment(
    body: ManualPaymentCreate, request: Request, user: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)
):
    """Records a cheque, bank transfer or complimentary period. Each location is covered until the end of the last day."""
    if body.covers_until < body.covers_from:
        raise HTTPException(422, "The last covered day is before the first one")
    if (body.covers_until - body.covers_from).days > 366 * 3:
        raise HTTPException(422, "A payment can cover at most three years. Check the dates")
    if body.amount_cents == 0 and body.method != PaymentMethod.COMPLIMENTARY:
        raise HTTPException(422, "Enter the amount received, or choose Complimentary for a free period")
    if body.amount_cents and body.method == PaymentMethod.COMPLIMENTARY:
        raise HTTPException(422, "A complimentary period has no amount")
    rows = []
    for school_id in dict.fromkeys(body.school_ids):
        school = await get_location(db, user, school_id)
        org = await db.get(OrganizationBoard, school.board_id) if school.board_id else None
        row = Payment(
            organization_id=org.id if org else None, organization_name=org.name if org else None,
            school_id=school.id, school_name=school.name, source=PaymentSource.MANUAL, status=PaymentStatus.PAID,
            method=body.method, currency=body.currency.lower(), amount_due_cents=body.amount_cents,
            amount_paid_cents=body.amount_cents, amount_refunded_cents=0, reference=(body.reference or "").strip() or None,
            note=(body.note or "").strip() or None, issued_at=_day_start(body.received_on), paid_at=_day_start(body.received_on),
            period_start=_day_start(body.covers_from), period_end=_day_start(body.covers_until + timedelta(days=1)),
            recorded_by_user_id=user.id,
        )
        db.add(row)
        await db.flush()
        await refresh_paid_until(db, school)
        rows.append(row)
    await audit(db, "RECORD_PAYMENT", request=request, actor_user_id=user.id, target=f"payment:{rows[0].id}",
                details={"locations": [r.school_name for r in rows], "method": body.method.value,
                         "amount_cents_each": body.amount_cents, "currency": body.currency.lower(),
                         "covers_until": body.covers_until.isoformat()})
    await db.commit()
    return rows


@router.post("/{payment_id}/void", response_model=PaymentOut)
async def void_manual_payment(
    payment_id: uuid.UUID, request: Request, user: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)
):
    """Takes back a payment recorded by mistake or a returned cheque. It stays in the history as VOID."""
    row = await db.get(Payment, payment_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found")
    if row.source != PaymentSource.MANUAL:
        raise HTTPException(status.HTTP_409_CONFLICT, "Refund or void Stripe payments in the Stripe dashboard; they update here by themselves")
    if row.status != PaymentStatus.VOID:
        row.status = PaymentStatus.VOID
        await db.flush()
        if row.school_id and (school := await db.get(School, row.school_id)):
            await refresh_paid_until(db, school)
        await audit(db, "VOID_PAYMENT", request=request, actor_user_id=user.id, target=f"payment:{row.id}",
                    details={"location": row.school_name, "amount_cents": row.amount_paid_cents, "currency": row.currency})
        await db.commit()
    return row


@router.post("/sync")
async def sync_now(request: Request, user: User = Depends(require_supersudo), db: AsyncSession = Depends(get_db)):
    """Reads everything again from Stripe. Also runs by itself every few hours, to repair missed notifications."""
    stripe_gateway.require_configured()
    if _sync_lock.locked():
        raise HTTPException(status.HTTP_409_CONFLICT, "A sync is already running")
    async with _sync_lock:
        result = await sync_from_stripe(get_sessionmaker())
    await audit(db, "SYNC_PAYMENTS", request=request, actor_user_id=user.id,
                details={"customers": result.customers, "invoices": result.invoices}, commit=True)
    return {"customers": result.customers, "invoices": result.invoices, "subscriptions": result.subscriptions,
            "refunds": result.refunds, "errors": result.errors}
