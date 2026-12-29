"""Stripe billing: one subscription per location, paid by its organization.

Who pays: if the organization has an administrator, the organization manages billing for all of its locations through one
Stripe customer. If it has none (an independent school), the school's own administrators do, through the school's customer.
The two are never mixed: opening an organization's Stripe page would show a principal every other school's invoices.

What an unpaid location loses, and when, is decided in services/billing_policy.py.
"""
from __future__ import annotations

import hashlib
import logging
import uuid

import stripe
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.config import get_settings
from ..core.database import get_db
from ..core.deps import ADMIN_ROLES, get_location, require_fleet
from ..models import OrganizationBoard, Role, School, StripeWebhookEvent, SubscriptionStatus, User
from ..schemas import CheckoutRequest, PortalRequest, UrlResponse
from ..services import stripe_gateway
from ..services.billing_policy import price_list, set_subscription_status
from ..services.directory import billing_state
from ..services.payments import (
    apply_subscription,
    find_by_payment_intent,
    find_owner,
    invoice_school_ref,
    invoice_subscription_id,
    record_invoice,
    set_refunded,
)
from ..services.stripe_gateway import object_id

log = logging.getLogger("detechtive.billing")
router = APIRouter(prefix="/api/v1/billing", tags=["billing"])


async def _organization_of(db: AsyncSession, school: School) -> OrganizationBoard | None:
    return await db.get(OrganizationBoard, school.board_id) if school.board_id else None


async def _organization_pays(db: AsyncSession, org: OrganizationBoard | None) -> bool:
    if org is None:
        return False
    return (await db.execute(select(User.id).where(User.organization_id == org.id, User.role == Role.ORG_ADMIN,
                                                   User.is_active.is_(True)).limit(1))).first() is not None


def _school_id(user: User, requested: uuid.UUID | None) -> uuid.UUID:
    if requested or user.school_id:
        return requested or user.school_id
    raise HTTPException(422, "Choose a location")


def _own_customer(school: School, org: OrganizationBoard | None) -> str | None:
    """The school's own Stripe customer, never its organization's."""
    if org and school.stripe_customer_id == org.stripe_customer_id:
        return None
    return school.stripe_customer_id


async def _ensure_customer(db: AsyncSession, owner: OrganizationBoard | School, email: str | None) -> str:
    if owner.stripe_customer_id:
        return owner.stripe_customer_id
    kind = "organization" if isinstance(owner, OrganizationBoard) else "school"
    # Same details -> same customer, even if a first attempt was cut off before we could store it.
    fingerprint = hashlib.sha256(f"{owner.name}|{email}".encode()).hexdigest()[:12]
    customer = await stripe_gateway.create_customer(owner.name, email, {f"{kind}_id": str(owner.id)},
                                                    f"customer-{kind}-{owner.id}-{fingerprint}")
    owner.stripe_customer_id = customer["id"]
    await db.commit()
    return customer["id"]


async def _line_item(plan: str) -> dict:
    """The price prepared in Stripe, as long as it costs exactly what the portal shows. Otherwise the shown amount itself."""
    s = get_settings()
    currency, cents = s.billing_currency.lower(), s.school_price_year_cents if plan == "year" else s.school_price_month_cents
    if price_id := (s.stripe_price_year if plan == "year" else s.stripe_price_month):
        try:
            p = await stripe_gateway.get_price(price_id)
        except stripe.InvalidRequestError:  # deleted, or from the test account while the live key is in use
            p = {}
        if p.get("active") and (p.get("unit_amount"), p.get("currency"), (p.get("recurring") or {}).get("interval")) == (cents, currency, plan):
            return {"price": price_id, "quantity": 1}
        log.warning("Stripe price %s is not %s %s per %s. Run scripts/stripe_setup.py again.", price_id, cents / 100, currency.upper(), plan)
    return {
        "price_data": {
            "currency": currency,
            "unit_amount": cents,
            "recurring": {"interval": plan},
            "product_data": {"name": "EduSafe school subscription"},
        },
        "quantity": 1,
    }


@router.post("/create-checkout-session", response_model=UrlResponse)
async def create_checkout_session(
    body: CheckoutRequest, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Returns a Stripe page to subscribe one location. The operator can forward the link to the customer."""
    stripe_gateway.require_configured()
    s = get_settings()
    school = await get_location(db, user, _school_id(user, body.school_id))
    org = await _organization_of(db, school)
    org_pays = await _organization_pays(db, org)
    if user.role in ADMIN_ROLES and org_pays:
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"{org.name} manages billing for this school")
    if school.stripe_subscription_id and school.subscription_status in (SubscriptionStatus.active, SubscriptionStatus.trialing):
        raise HTTPException(status.HTTP_409_CONFLICT, "This location already has an active subscription")
    if school.stripe_subscription_id and school.subscription_status in (SubscriptionStatus.past_due, SubscriptionStatus.unpaid):
        raise HTTPException(status.HTTP_409_CONFLICT, "This location already has a subscription with an unpaid invoice. "
                                                      "Update the card under Manage billing instead of subscribing again")
    school_id, school_name = school.id, school.name
    use_org = org is not None and (org_pays or user.role not in ADMIN_ROLES)
    email = user.email if user.role != Role.SUPERSUDO else (org.contact_email if org else None)
    if user.role == Role.SUPERSUDO:
        done = cancelled = s.portal_url("payment-complete")
    elif user.role == Role.ORG_ADMIN:
        done, cancelled = (s.portal_url(f"org/locations/{school_id}?billing={r}") for r in ("success", "cancelled"))
    else:
        done, cancelled = (s.portal_url(f"billing?status={r}") for r in ("success", "cancelled"))
    try:
        if use_org:
            customer_id = await _ensure_customer(db, org, email)
        elif own := _own_customer(school, org):
            customer_id = own
        else:
            school.stripe_customer_id = None
            customer_id = await _ensure_customer(db, school, email)
        session = await stripe_gateway.create_checkout({
            "mode": "subscription",
            "customer": customer_id,
            "client_reference_id": str(school_id),
            "line_items": [await _line_item(body.plan)],
            "metadata": {"school_id": str(school_id)},
            # The name of the school appears on invoices and in the billing page, next to each subscription.
            "subscription_data": {"metadata": {"school_id": str(school_id)}, "description": f"EduSafe for {school_name}"[:500]},
            "allow_promotion_codes": True,
            "success_url": done,
            "cancel_url": cancelled,
        })
    except stripe_gateway.StripeError as exc:
        raise stripe_gateway.unavailable(exc)
    await audit(db, "UPDATE_SUBSCRIPTION", request=request, actor_user_id=user.id, school_id=school_id,
                details={"step": "checkout_started", "plan": body.plan}, commit=True)
    return UrlResponse(url=session["url"])


@router.post("/create-portal-session", response_model=UrlResponse)
async def create_portal_session(
    body: PortalRequest, request: Request, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    """Stripe's own page for cards, invoices, switching between monthly and yearly, and cancelling."""
    stripe_gateway.require_configured()
    s = get_settings()
    if user.role == Role.SUPERSUDO:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Use the Stripe dashboard to manage a customer")
    school = await get_location(db, user, _school_id(user, body.school_id)) if (body.school_id or user.school_id) else None
    if user.role == Role.ORG_ADMIN:
        org = await db.get(OrganizationBoard, user.organization_id)
        customer_id = (school.stripe_customer_id if school else None) or org.stripe_customer_id
        back = s.portal_url("org/billing")
    else:
        customer_id = _own_customer(school, await _organization_of(db, school))
        back = s.portal_url("billing")
    if not customer_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "There is nothing to manage yet. Start a subscription first")
    try:
        page = await stripe_gateway.create_portal(customer_id, back, s.stripe_portal_configuration)
    except stripe_gateway.StripeError as exc:
        raise stripe_gateway.unavailable(exc)
    await audit(db, "OPEN_BILLING_PORTAL", request=request, actor_user_id=user.id, school_id=school.id if school else None, commit=True)
    return UrlResponse(url=page["url"])


@router.get("/status")
async def billing_status(
    school_id: uuid.UUID | None = None, user: User = Depends(require_fleet), db: AsyncSession = Depends(get_db)
):
    school = await get_location(db, user, _school_id(user, school_id))
    org = await _organization_of(db, school)
    org_pays = await _organization_pays(db, org)
    own = _own_customer(school, org)
    return {
        "school_id": str(school.id),
        **billing_state(school).model_dump(),
        "prices": price_list(),
        "stripe_configured": stripe_gateway.configured(),
        "managed_by_organization": org.name if org_pays else None,
        "can_manage": user.role == Role.ORG_ADMIN or (user.role in ADMIN_ROLES and not org_pays),
        "has_customer": bool(school.stripe_customer_id if user.role == Role.ORG_ADMIN else own),
    }


# ----------------------------------------------------------------------------------------------------- webhook
async def _fresh(kind: str, obj: dict) -> dict:
    """The object as it is now. Webhooks can arrive late or out of order, so the event's own copy may be outdated."""
    if not stripe_gateway.configured() or not obj.get("id"):
        return obj
    try:
        return await (stripe_gateway.get_subscription(obj["id"]) if kind == "subscription" else stripe_gateway.get_invoice(obj["id"]))
    except stripe_gateway.StripeError as exc:
        log.warning("could not refresh %s from Stripe, using the event: %s", kind, exc)
        return obj


@router.post("/webhook")
async def stripe_webhook(
    request: Request, stripe_signature: str | None = Header(default=None, alias="Stripe-Signature"), db: AsyncSession = Depends(get_db)
):
    s = get_settings()
    if not s.stripe_webhook_secret:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Webhook secret not configured")
    try:
        event = stripe.Webhook.construct_event(await request.body(), stripe_signature or "", s.stripe_webhook_secret)
    except (ValueError, stripe.SignatureVerificationError):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid signature")
    event = event.to_dict() if hasattr(event, "to_dict") else dict(event)
    if await db.get(StripeWebhookEvent, event["id"]):
        return {"received": True, "duplicate": True}
    etype: str = event["type"]
    obj: dict = event["data"]["object"]

    # 1. Ask Stripe for anything we need. No database write is open yet, so kiosks are not kept waiting.
    await db.rollback()
    subscription = invoice = None
    refund_invoice: dict | None = None
    configured = stripe_gateway.configured()
    if etype == "checkout.session.completed":
        if configured and object_id(obj.get("subscription")):
            subscription = await _fresh("subscription", {"id": object_id(obj["subscription"])})
            if "status" not in subscription:
                subscription = None
    elif etype.startswith("customer.subscription."):
        subscription = await _fresh("subscription", obj)
    elif etype.startswith("invoice."):
        invoice = await _fresh("invoice", obj)
        if configured and (sub_id := invoice_subscription_id(invoice)):
            subscription = await _fresh("subscription", {"id": sub_id})
            if "status" not in subscription:
                subscription = None
    elif etype == "charge.refunded":
        if configured and object_id(obj.get("payment_intent")) and not await find_by_payment_intent(db, object_id(obj["payment_intent"])):
            try:
                if inv_id := await stripe_gateway.invoice_for_payment_intent(object_id(obj["payment_intent"])):
                    refund_invoice = await stripe_gateway.get_invoice(inv_id)
            except stripe_gateway.StripeError as exc:
                log.warning("could not look up the refunded invoice: %s", exc)
        await db.rollback()

    # 2. Write everything in one short transaction. The event id makes a repeated delivery harmless.
    try:
        async with db.begin_nested():
            db.add(StripeWebhookEvent(id=event["id"], event_type=etype))
    except IntegrityError:
        return {"received": True, "duplicate": True}
    school: School | None = None
    if etype == "checkout.session.completed":
        ref = (obj.get("metadata") or {}).get("school_id") or obj.get("client_reference_id")
        school = (await find_owner(db, school_id=ref, customer_id=object_id(obj.get("customer")))).school
        if school and not subscription:
            school.stripe_customer_id = object_id(obj.get("customer")) or school.stripe_customer_id
            school.stripe_subscription_id = object_id(obj.get("subscription")) or school.stripe_subscription_id
            if obj.get("payment_status") in ("paid", "no_payment_required"):
                set_subscription_status(school, SubscriptionStatus.active)
    elif etype.startswith("customer.subscription."):
        school = (await find_owner(db, school_id=(obj.get("metadata") or {}).get("school_id"), subscription_id=obj.get("id"),
                                   customer_id=object_id(obj.get("customer")))).school
        if etype == "customer.subscription.deleted" and subscription:
            subscription = {**subscription, "status": "canceled"}
    elif invoice is not None:
        await record_invoice(db, invoice)
        school = (await find_owner(db, school_id=invoice_school_ref(invoice), subscription_id=invoice_subscription_id(invoice),
                                   customer_id=object_id(invoice.get("customer")))).school
        sub_id = invoice_subscription_id(invoice)
        if school and not school.stripe_subscription_id:
            school.stripe_subscription_id = sub_id  # the invoice can arrive before the "subscription created" notice
        if school and not subscription and sub_id in (None, school.stripe_subscription_id):
            if etype in ("invoice.paid", "invoice.payment_succeeded"):
                set_subscription_status(school, SubscriptionStatus.active)
            elif etype == "invoice.payment_failed":
                set_subscription_status(school, SubscriptionStatus.past_due)
    elif etype == "charge.refunded":
        row = await find_by_payment_intent(db, object_id(obj.get("payment_intent")))
        if row is None and refund_invoice:
            row = await record_invoice(db, refund_invoice)
        if row:
            await set_refunded(db, row, int(obj.get("amount_refunded") or 0))
    changed = apply_subscription(school, subscription) if school and subscription else bool(school)
    if school and changed:
        await audit(db, "UPDATE_SUBSCRIPTION", school_id=school.id, target=f"stripe:{event['id']}",
                    details={"type": etype, "status": school.subscription_status.value})
    await db.commit()
    return {"received": True}
