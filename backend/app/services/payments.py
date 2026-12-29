"""Payment history: Stripe invoices, failures and refunds, plus payments the operator records by hand.

Rule for this module: fetch from Stripe first, then write to the database. A database write that waits for a network
reply would block every other writer on SQLite, including kiosk sign-ins.
"""
from __future__ import annotations

import logging
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import as_utc, utcnow
from ..models import (
    OrganizationBoard,
    Payment,
    PaymentMethod,
    PaymentSource,
    PaymentStatus,
    School,
    SubscriptionStatus,
)
from . import stripe_gateway
from .billing_policy import set_subscription_status
from .stripe_gateway import object_id

log = logging.getLogger("detechtive.payments")

SETTLED = {PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED, PaymentStatus.REFUNDED, PaymentStatus.VOID}
RECEIVED = {PaymentStatus.PAID, PaymentStatus.PARTIALLY_REFUNDED, PaymentStatus.REFUNDED}
OUTSTANDING = {PaymentStatus.OPEN, PaymentStatus.FAILED}

STRIPE_STATUS = {
    "active": SubscriptionStatus.active,
    "trialing": SubscriptionStatus.trialing,
    "past_due": SubscriptionStatus.past_due,
    "canceled": SubscriptionStatus.canceled,
    "unpaid": SubscriptionStatus.unpaid,
    "incomplete": SubscriptionStatus.incomplete,
    "incomplete_expired": SubscriptionStatus.canceled,
    "paused": SubscriptionStatus.past_due,
}


def _ts(value) -> datetime | None:
    return datetime.fromtimestamp(int(value), tz=timezone.utc) if value else None


# ------------------------------------------------------------------ which location does a Stripe object belong to?
@dataclass
class Owner:
    school: School | None = None
    organization: OrganizationBoard | None = None

    @property
    def known(self) -> bool:
        return self.school is not None or self.organization is not None


async def find_owner(
    db: AsyncSession, *, school_id: str | None = None, subscription_id: str | None = None, customer_id: str | None = None
) -> Owner:
    """An organization's customer pays for many locations, so the customer alone is only conclusive when it has one."""
    school: School | None = None
    if school_id:
        try:
            school = await db.get(School, uuid.UUID(school_id))
        except ValueError:
            school = None
    if school is None and subscription_id:
        school = (
            await db.execute(select(School).where(School.stripe_subscription_id == subscription_id).limit(1))
        ).scalar_one_or_none()
    org: OrganizationBoard | None = None
    if school is None and customer_id:
        org = (
            await db.execute(select(OrganizationBoard).where(OrganizationBoard.stripe_customer_id == customer_id).limit(1))
        ).scalar_one_or_none()
        candidates = (
            await db.execute(
                select(School)
                .where(School.board_id == org.id if org else School.stripe_customer_id == customer_id)
                .limit(2)
            )
        ).scalars().all()
        if len(candidates) == 1:
            school = candidates[0]
    if school is not None and school.board_id:
        org = await db.get(OrganizationBoard, school.board_id)
    return Owner(school, org)


def _subscription_details(inv: dict) -> dict:
    return (inv.get("parent") or {}).get("subscription_details") or inv.get("subscription_details") or {}


def invoice_subscription_id(inv: dict) -> str | None:
    return object_id(_subscription_details(inv).get("subscription")) or object_id(inv.get("subscription"))


def invoice_school_ref(inv: dict) -> str | None:
    lines = (inv.get("lines") or {}).get("data") or []
    for meta in [_subscription_details(inv).get("metadata"), inv.get("metadata"), *(ln.get("metadata") for ln in lines)]:
        if meta and meta.get("school_id"):
            return str(meta["school_id"])
    return None


# -------------------------------------------------------------------------------------------------- subscriptions
def _period_end(sub: dict) -> datetime | None:
    if sub.get("current_period_end"):
        return _ts(sub["current_period_end"])
    ends = [i.get("current_period_end") for i in (sub.get("items") or {}).get("data") or [] if i.get("current_period_end")]
    return _ts(max(ends)) if ends else None


def _plan(sub: dict) -> tuple[int | None, str | None, str | None]:
    """(cents per month, currency, "month" or "year") of a Stripe subscription."""
    total, currency, plan = 0.0, sub.get("currency"), None
    items = (sub.get("items") or {}).get("data") or []
    for item in items:
        price = item.get("price") or {}
        amount = price.get("unit_amount")
        if amount is None:
            return None, currency, None
        recurring = price.get("recurring") or {}
        plan = recurring["interval"] if recurring.get("interval") in ("month", "year") else plan
        months = {"day": 1 / 30, "week": 7 / 30, "month": 1, "year": 12}.get(recurring.get("interval", "month"), 1)
        total += amount * (item.get("quantity") or 1) / (months * (recurring.get("interval_count") or 1))
        currency = price.get("currency") or currency
    return (round(total) if items else None), currency, plan


def _cancelled_at(sub: dict) -> datetime | None:
    """When a subscription ended because the customer or the operator ended it, and not because payments failed."""
    if sub.get("status") != "canceled" or (sub.get("cancellation_details") or {}).get("reason") != "cancellation_requested":
        return None
    return _ts(sub.get("ended_at") or sub.get("canceled_at")) or utcnow()


def apply_subscription(school: School, sub: dict) -> bool:
    """Copies a Stripe subscription onto the location. Returns False when the event is about a replaced one."""
    new_status = STRIPE_STATUS.get(sub.get("status", ""), school.subscription_status)
    current = school.stripe_subscription_id
    if current and sub.get("id") != current and new_status not in (SubscriptionStatus.active, SubscriptionStatus.trialing):
        return False  # a late "cancelled" for an old subscription must not switch off its replacement
    school.stripe_subscription_id = sub.get("id") or current
    school.stripe_customer_id = object_id(sub.get("customer")) or school.stripe_customer_id
    set_subscription_status(school, new_status, cancelled_at=_cancelled_at(sub))
    school.subscription_current_period_end = _period_end(sub) or school.subscription_current_period_end
    school.cancel_at_period_end = bool(sub.get("cancel_at_period_end"))
    amount, currency, plan = _plan(sub)
    if amount is not None:
        school.monthly_amount_cents, school.billing_interval = amount, plan
    if currency:
        school.billing_currency = currency.lower()
    return True


# ------------------------------------------------------------------------------------------------------- invoices
def _refund_status(paid: int, refunded: int) -> PaymentStatus:
    if refunded <= 0:
        return PaymentStatus.PAID
    return PaymentStatus.REFUNDED if refunded >= paid else PaymentStatus.PARTIALLY_REFUNDED


def _payment_intent(inv: dict) -> str | None:
    for p in ((inv.get("payments") or {}).get("data")) or []:
        if pi := object_id((p.get("payment") or {}).get("payment_intent")):
            return pi
    return object_id(inv.get("payment_intent"))


async def record_invoice(db: AsyncSession, inv: dict) -> Payment | None:
    """Creates or updates the payment row for a Stripe invoice. Invoices of unrelated customers are ignored."""
    status = {
        "paid": PaymentStatus.PAID,
        "void": PaymentStatus.VOID,
        "uncollectible": PaymentStatus.UNCOLLECTIBLE,
        "open": PaymentStatus.FAILED if inv.get("attempted") else PaymentStatus.OPEN,
    }.get(inv.get("status") or "")
    if status is None or not inv.get("id"):
        return None  # drafts are not payments yet

    row = (await db.execute(select(Payment).where(Payment.stripe_invoice_id == inv["id"]))).scalar_one_or_none()
    if row is None:
        owner = await find_owner(db, school_id=invoice_school_ref(inv), subscription_id=invoice_subscription_id(inv),
                                 customer_id=object_id(inv.get("customer")))
        if not owner.known:
            return None
        row = Payment(
            stripe_invoice_id=inv["id"], source=PaymentSource.STRIPE, method=PaymentMethod.STRIPE, status=status,
            organization_id=owner.organization.id if owner.organization else None,
            organization_name=owner.organization.name if owner.organization else None,
            school_id=owner.school.id if owner.school else None,
            school_name=owner.school.name if owner.school else None,
            currency=(inv.get("currency") or "usd").lower(), amount_refunded_cents=0,
        )
        try:
            async with db.begin_nested():
                db.add(row)
        except IntegrityError:  # two webhooks for one invoice at the same moment
            row = (await db.execute(select(Payment).where(Payment.stripe_invoice_id == inv["id"]))).scalar_one()
    elif row.status in SETTLED and status not in SETTLED:
        return row  # webhooks can arrive out of order: an older "open" must not undo a payment

    due = int(inv.get("amount_due") or 0)
    paid = int(inv.get("amount_paid") or 0)
    if status == PaymentStatus.PAID:
        paid = paid or due  # an invoice marked as paid outside Stripe reports 0 collected
        status = _refund_status(paid, row.amount_refunded_cents or 0)
    transitions = inv.get("status_transitions") or {}
    # Switching plans puts a credit for the old plan on the invoice first. What was bought is the line that lasts longest.
    period = max((ln.get("period") or {} for ln in (inv.get("lines") or {}).get("data") or []), key=lambda p: p.get("end") or 0, default={})
    row.status = status
    row.amount_due_cents = due
    row.amount_paid_cents = paid
    row.reference = inv.get("number") or row.reference
    row.issued_at = _ts(transitions.get("finalized_at") or inv.get("created")) or row.issued_at or utcnow()
    row.paid_at = _ts(transitions.get("paid_at")) or (row.paid_at or utcnow() if status in RECEIVED else None)
    row.period_start = _ts(period.get("start")) or row.period_start
    row.period_end = _ts(period.get("end")) or row.period_end
    row.next_attempt_at = _ts(inv.get("next_payment_attempt")) if status in OUTSTANDING else None
    row.stripe_payment_intent_id = _payment_intent(inv) or row.stripe_payment_intent_id
    row.invoice_url = inv.get("hosted_invoice_url") or row.invoice_url
    row.invoice_pdf_url = inv.get("invoice_pdf") or row.invoice_pdf_url
    await db.flush()
    return row


async def set_refunded(db: AsyncSession, row: Payment, refunded_cents: int) -> None:
    row.amount_refunded_cents = max(0, min(refunded_cents, row.amount_paid_cents))
    if row.status in RECEIVED:
        row.status = _refund_status(row.amount_paid_cents, row.amount_refunded_cents)
    await db.flush()


async def find_by_payment_intent(db: AsyncSession, payment_intent_id: str | None) -> Payment | None:
    if not payment_intent_id:
        return None
    return (
        await db.execute(select(Payment).where(Payment.stripe_payment_intent_id == payment_intent_id).limit(1))
    ).scalar_one_or_none()


# ------------------------------------------------------------------------------------------------ manual payments
async def refresh_paid_until(db: AsyncSession, school: School) -> None:
    """Manual coverage lasts until the latest end date among this location's valid manual payments."""
    latest = (
        await db.execute(
            select(Payment)
            .where(Payment.school_id == school.id, Payment.source == PaymentSource.MANUAL,
                   Payment.status == PaymentStatus.PAID, Payment.period_end.is_not(None))
            .order_by(Payment.period_end.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    school.paid_until = latest.period_end if latest else None
    if latest and school.subscription_status not in (SubscriptionStatus.active, SubscriptionStatus.trialing):
        start = as_utc(latest.period_start) or as_utc(latest.issued_at)
        months = max(1.0, (as_utc(latest.period_end) - start).days / 30.4375)
        school.monthly_amount_cents = round(latest.amount_paid_cents / months)
        school.billing_currency = latest.currency


# ------------------------------------------------------------------------------------------- catching up with Stripe
@dataclass
class SyncResult:
    customers: int = 0
    invoices: int = 0
    subscriptions: int = 0
    refunds: int = 0
    errors: list[str] = field(default_factory=list)


async def sync_from_stripe(sessionmaker) -> SyncResult:
    """Repairs anything a missed webhook left behind (for example while the server PC was switched off)."""
    result = SyncResult()
    if not stripe_gateway.configured():
        return result
    async with sessionmaker() as db:
        customers = {c for (c,) in (await db.execute(
            select(OrganizationBoard.stripe_customer_id).where(OrganizationBoard.stripe_customer_id.is_not(None)))).all()}
        customers |= {c for (c,) in (await db.execute(
            select(School.stripe_customer_id).where(School.stripe_customer_id.is_not(None)))).all()}

    for customer_id in sorted(customers):
        try:
            subscriptions = await stripe_gateway.list_subscriptions(customer_id)
            invoices = await stripe_gateway.list_invoices(customer_id)
        except stripe_gateway.StripeError as exc:
            log.warning("sync: customer %s failed: %s", customer_id, exc)
            result.errors.append(f"One Stripe customer could not be read ({type(exc).__name__})")
            continue
        async with sessionmaker() as db:
            per_school: dict[uuid.UUID, tuple[School, list[dict]]] = {}
            for sub in subscriptions:
                owner = await find_owner(db, school_id=(sub.get("metadata") or {}).get("school_id"),
                                         subscription_id=sub.get("id"), customer_id=customer_id)
                if owner.school:
                    per_school.setdefault(owner.school.id, (owner.school, []))[1].append(sub)
            for school, subs in per_school.values():
                # A paid subscription wins; otherwise the newest one describes the current state.
                best = max(subs, key=lambda x: (x.get("status") in ("active", "trialing"), x.get("created") or 0))
                school.stripe_subscription_id = best["id"]
                apply_subscription(school, best)
                result.subscriptions += 1
            for inv in invoices:
                if await record_invoice(db, inv):
                    result.invoices += 1
            await db.commit()
        result.customers += 1

    if customers:
        try:
            refunds = await stripe_gateway.list_refunds(int((utcnow() - timedelta(days=400)).timestamp()))
        except stripe_gateway.StripeError as exc:
            log.warning("sync: refunds failed: %s", exc)
            result.errors.append("Refunds could not be read")
            refunds = []
        totals: dict[str, int] = defaultdict(int)
        for r in refunds:
            if r.get("status") in ("succeeded", "pending") and object_id(r.get("payment_intent")):
                totals[object_id(r["payment_intent"])] += int(r.get("amount") or 0)
        async with sessionmaker() as db:
            for pi, amount in totals.items():
                if row := await find_by_payment_intent(db, pi):
                    await set_refunded(db, row, amount)
                    result.refunds += 1
            await db.commit()
    return result


async def received_between(db: AsyncSession, start: datetime, end: datetime, *conds) -> dict[str, int]:
    """Money actually kept (paid minus refunded) per currency."""
    rows = await db.execute(
        select(Payment.currency, func.sum(Payment.amount_paid_cents - Payment.amount_refunded_cents))
        .where(Payment.status.in_(RECEIVED), Payment.paid_at >= start, Payment.paid_at < end, *conds)
        .group_by(Payment.currency)
    )
    return {c: int(total or 0) for c, total in rows.all()}


async def outstanding(db: AsyncSession, *conds) -> dict[str, int]:
    rows = await db.execute(
        select(Payment.currency, func.sum(Payment.amount_due_cents))
        .where(Payment.status.in_(OUTSTANDING), *conds)
        .group_by(Payment.currency)
    )
    return {c: int(total or 0) for c, total in rows.all()}
