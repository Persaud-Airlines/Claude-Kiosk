"""Subscription grace policy.

A school that stops paying keeps working for 7 days. After that its kiosks become unavailable, except for
emergency functions (lockdown and fire), which always keep working so a school can never lose its
emergency sign-in because of billing.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from ..core.security import as_utc, utcnow
from ..models import School, SubscriptionStatus

GRACE = timedelta(days=7)
PAID = {SubscriptionStatus.active, SubscriptionStatus.trialing}


def is_paid(school: School) -> bool:
    return school.subscription_status in PAID


def set_subscription_status(school: School, status: SubscriptionStatus, now: datetime | None = None) -> None:
    """Every status change goes through here so the grace period starts (or stops) at the right moment."""
    now = now or utcnow()
    school.subscription_status = status
    if status in PAID:
        school.subscription_lapsed_at = None
    elif school.subscription_lapsed_at is None:
        school.subscription_lapsed_at = now


def restricted_from(school: School) -> datetime:
    base = school.subscription_lapsed_at or school.created_at or utcnow()
    return as_utc(base) + GRACE


def kiosks_restricted(school: School, now: datetime | None = None) -> bool:
    now = now or utcnow()
    return (not is_paid(school)) and now >= restricted_from(school)


def days_until_restricted(school: School, now: datetime | None = None) -> int:
    """Whole days of grace left (0 when paid or already restricted)."""
    now = now or utcnow()
    if is_paid(school) or now >= restricted_from(school):
        return 0
    return max(0, (restricted_from(school) - now).days + 1)
