"""The organization > location > room > kiosk hierarchy, as the operator and organizations see it. No student data."""
from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Classroom, KioskCommand, KioskDevice, OrganizationBoard, PairingStatus, Payment, School
from ..schemas import BillingState, LocationDetail, LocationOut, Money, OrganizationOut, RoomWithKiosks
from .billing_policy import coverage, monthly_revenue
from .fleet import command_out, device_views, emergency_of, is_online
from .payments import OUTSTANDING, RECEIVED


def money(totals: dict[str, int]) -> list[Money]:
    return [Money(currency=c, amount_cents=a) for c, a in sorted(totals.items())]


def billing_state(school: School) -> BillingState:
    cov = coverage(school)
    currency, cents = monthly_revenue(school)
    return BillingState(
        state=cov.state, paid_by=cov.paid_by, subscription_status=school.subscription_status,
        covered_until=cov.covered_until, cancels_at_period_end=bool(school.cancel_at_period_end) and cov.paid_by == "stripe",
        restricted_on=cov.restricted_on, days_left=cov.days_left,
        plan=school.billing_interval if cov.paid_by == "stripe" else None, monthly=Money(currency=currency, amount_cents=cents),
    )


async def _devices_by_school(db: AsyncSession, school_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[KioskDevice]]:
    out: dict[uuid.UUID, list[KioskDevice]] = defaultdict(list)
    if school_ids:
        for d in (await db.execute(select(KioskDevice).where(
                KioskDevice.school_id.in_(school_ids), KioskDevice.pairing_status == PairingStatus.paired))).scalars():
            out[d.school_id].append(d)
    return out


async def location_views(db: AsyncSession, schools: Sequence[School]) -> list[LocationOut]:
    ids = [s.id for s in schools]
    devices = await _devices_by_school(db, ids)
    rooms = dict((await db.execute(
        select(Classroom.school_id, func.count()).where(Classroom.school_id.in_(ids)).group_by(Classroom.school_id))).all()) if ids else {}
    org_ids = {s.board_id for s in schools if s.board_id}
    orgs = {o.id: o.name for o in (await db.execute(
        select(OrganizationBoard).where(OrganizationBoard.id.in_(org_ids)))).scalars()} if org_ids else {}
    return [
        LocationOut(
            id=s.id, name=s.name, address=s.address, timezone=s.timezone, organization_id=s.board_id,
            organization_name=orgs.get(s.board_id), emergency=emergency_of(s), billing=billing_state(s),
            rooms_total=rooms.get(s.id, 0), kiosks_total=len(devices[s.id]),
            kiosks_online=sum(1 for d in devices[s.id] if is_online(d)), created_at=s.created_at,
        )
        for s in schools
    ]


async def location_detail(db: AsyncSession, school: School) -> LocationDetail:
    base = (await location_views(db, [school]))[0]
    rooms = (await db.execute(
        select(Classroom).where(Classroom.school_id == school.id).order_by(Classroom.room_number))).scalars().all()
    devices = (await db.execute(
        select(KioskDevice).where(KioskDevice.school_id == school.id).order_by(KioskDevice.name, KioskDevice.created_at))).scalars().all()
    views = await device_views(db, devices)
    commands = (await db.execute(
        select(KioskCommand).where(KioskCommand.school_id == school.id).order_by(KioskCommand.created_at.desc()).limit(20))).scalars().all()
    by_room: dict[uuid.UUID, list] = defaultdict(list)
    for v in views:
        if v.classroom_id and v.pairing_status == PairingStatus.paired:
            by_room[v.classroom_id].append(v)
    placed = {v.id for vs in by_room.values() for v in vs}
    return LocationDetail(
        **base.model_dump(),
        rooms=[RoomWithKiosks(id=r.id, room_number=r.room_number, room_name=r.room_name, kiosks=by_room[r.id]) for r in rooms],
        unassigned_kiosks=[v for v in views if v.id not in placed],
        recent_commands=[command_out(c) for c in commands],
    )


async def organization_views(db: AsyncSession, orgs: Sequence[OrganizationBoard], *, with_notes: bool) -> list[OrganizationOut]:
    ids = [o.id for o in orgs]
    if not ids:
        return []
    by_org: dict[uuid.UUID, list[School]] = defaultdict(list)
    for s in (await db.execute(select(School).where(School.board_id.in_(ids)))).scalars():
        by_org[s.board_id].append(s)
    devices = await _devices_by_school(db, [s.id for schools in by_org.values() for s in schools])
    owed: dict[uuid.UUID, dict[str, int]] = defaultdict(dict)
    for org_id, currency, total in (await db.execute(
        select(Payment.organization_id, Payment.currency, func.sum(Payment.amount_due_cents))
        .where(Payment.organization_id.in_(ids), Payment.status.in_(OUTSTANDING))
        .group_by(Payment.organization_id, Payment.currency))).all():
        owed[org_id][currency] = int(total or 0)
    last_paid = dict((await db.execute(
        select(Payment.organization_id, func.max(Payment.paid_at))
        .where(Payment.organization_id.in_(ids), Payment.status.in_(RECEIVED), Payment.amount_paid_cents > 0)
        .group_by(Payment.organization_id))).all())
    out = []
    for o in orgs:
        states = [coverage(s).state for s in by_org[o.id]]
        monthly: dict[str, int] = defaultdict(int)
        for s in by_org[o.id]:
            currency, cents = monthly_revenue(s)
            if cents:
                monthly[currency] += cents
        kiosks = [d for s in by_org[o.id] for d in devices[s.id]]
        out.append(OrganizationOut(
            id=o.id, name=o.name, contact_name=o.contact_name, contact_email=o.contact_email, contact_phone=o.contact_phone,
            notes=o.notes if with_notes else None, allowed_email_domains=o.allowed_email_domains or [], created_at=o.created_at,
            locations_total=len(states), locations_paid=sum(1 for s in states if s in ("ACTIVE", "TRIAL")),
            locations_grace=states.count("GRACE"), locations_restricted=states.count("RESTRICTED"),
            kiosks_total=len(kiosks), kiosks_online=sum(1 for d in kiosks if is_online(d)),
            monthly=money(monthly), outstanding=money(owed[o.id]), last_payment_at=last_paid.get(o.id),
        ))
    return out
