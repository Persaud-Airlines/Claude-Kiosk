"""Permanent deletion of locations and organizations.

Order matters: Stripe subscriptions are cancelled first. If Stripe refuses, nothing is deleted, so nobody can keep being
charged for something that no longer exists. Payments are kept (they are the operator's financial history), with their
own copy of the names. The caller writes the deletion record and commits.
"""
from __future__ import annotations

import uuid
from collections.abc import Sequence

from fastapi import HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.security import verify_password
from ..models import (
    CardScanSession,
    Classroom,
    HallPassEvent,
    KioskCommand,
    KioskDevice,
    School,
    SecurityAuditLog,
    Student,
    StudentFlag,
    StudentFlagExemption,
    SubscriptionStatus,
    User,
)
from . import stripe_gateway
from .fleet import remember_revoked


def confirm_deletion(user: User, typed: str, expected: str, password: str, what: str) -> None:
    """Both safety checks: the exact name, and the person's own password."""
    if typed != expected:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Type the {what} exactly to confirm")
    if not verify_password(password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password is incorrect. If you only sign in with Google, ask an "
                                                       "administrator for a password link first")


async def cancel_subscriptions(schools: Sequence[School]) -> None:
    live = [s for s in schools if s.stripe_subscription_id and s.subscription_status != SubscriptionStatus.canceled]
    if live and not stripe_gateway.configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "There is a Stripe subscription to cancel first, but Stripe is not set up on this server")
    for done, school in enumerate(live):
        try:
            await stripe_gateway.cancel_subscription(school.stripe_subscription_id)
        except stripe_gateway.StripeError:
            raise HTTPException(
                status.HTTP_502_BAD_GATEWAY,
                f"Nothing was deleted: Stripe could not cancel the subscription for {school.name}"
                + (f" ({done} of {len(live)} were cancelled before it)" if done else "") + ". Try again in a minute",
            )


async def erase_school(db: AsyncSession, school: School) -> dict[str, int]:
    """Deletes a location with its rooms, students, history, staff and kiosks. Returns how much was removed."""
    sid: uuid.UUID = school.id
    await remember_revoked(db, KioskDevice.school_id == sid)
    counts: dict[str, int] = {}
    for label, model in (
        ("events", HallPassEvent), ("flags", StudentFlag), ("scans", CardScanSession), ("exemptions", StudentFlagExemption),
        ("audit", SecurityAuditLog), ("commands", KioskCommand), ("kiosks", KioskDevice), ("students", Student),
        ("classrooms", Classroom), ("users", User),
    ):
        counts[label] = (await db.execute(delete(model).where(model.school_id == sid))).rowcount or 0
    await db.execute(delete(School).where(School.id == sid))
    return counts
