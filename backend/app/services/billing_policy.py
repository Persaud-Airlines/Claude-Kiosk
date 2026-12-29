"""When a location counts as paid, and what happens when it stops paying.

A location is covered while EITHER its Stripe subscription is paid OR it has manual coverage (`paid_until`, set
when the operator records a cheque, bank transfer or complimentary period). When a payment is late, it keeps working for
7 more days. When the customer cancelled, it stops as soon as the paid time is over. Then its kiosks become unavailable,
except for lockdown and fire, which always work: a school can never lose its emergency sign-in because of billing.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from math import ceil
from typing import Literal

from ..core.config import get_settings
from ..core.security import as_utc, utcnow
from ..models import School, SubscriptionStatus

GRACE = timedelta(days=7)
PAID = {SubscriptionStatus.active, SubscriptionStatus.trialing}
State = Literal["ACTIVE", "TRIAL", "GRACE", "RESTRICTED"]


@dataclass(frozen=True)
class Coverage:
    state: State
    paid_by: Literal["stripe", "manual"] | None
    covered_until: datetime | None  # end of the paid period
    restricted_on: datetime | None  # when kiosks become (or became) unavailable
    days_left: int  # days of grace left, rounded up; 0 unless state is GRACE

    @property
    def paid(self) -> bool:
        return self.state in ("ACTIVE", "TRIAL")


def coverage(school: School, now: datetime | None = None) -> Coverage:
    now = now or utcnow()
    manual_until = as_utc(school.paid_until)
    if school.subscription_status in PAID:
        state: State = "TRIAL" if school.subscription_status == SubscriptionStatus.trialing else "ACTIVE"
        return Coverage(state, "stripe", as_utc(school.subscription_current_period_end), None, 0)
    if manual_until and manual_until > now:
        return Coverage("ACTIVE", "manual", manual_until, None, 0)
    # Grace starts when the last coverage ended (or when the school was created, if it never had any).
    ended = as_utc(school.subscription_lapsed_at or school.created_at) or now
    if manual_until and manual_until > ended:
        ended = manual_until
    restricted_on = ended + GRACE
    if now >= restricted_on:
        return Coverage("RESTRICTED", None, None, restricted_on, 0)
    return Coverage("GRACE", None, None, restricted_on, ceil((restricted_on - now) / timedelta(days=1)))


def set_subscription_status(school: School, status: SubscriptionStatus, now: datetime | None = None, *,
                            cancelled_at: datetime | None = None) -> None:
    """Every Stripe status change goes through here so the grace period starts (or stops) at the right moment.

    cancelled_at: when a subscription ended because someone cancelled it. The 7 days are for late payments, so they count as
    used up at that moment. (Not a separate flag: a cheque recorded later has its own 7 days again when it runs out.)
    """
    school.subscription_status = status
    if status in PAID:
        school.subscription_lapsed_at = None
    elif cancelled_at is not None:
        school.subscription_lapsed_at = min(as_utc(school.subscription_lapsed_at) or cancelled_at, cancelled_at - GRACE)
    elif school.subscription_lapsed_at is None:
        school.subscription_lapsed_at = now or utcnow()


def kiosks_restricted(school: School, now: datetime | None = None) -> bool:
    return coverage(school, now).state == "RESTRICTED"


def monthly_revenue(school: School) -> tuple[str, int]:
    """(currency, cents) this location currently brings in per month; 0 when it is not covered."""
    s = get_settings()
    currency = (school.billing_currency or s.billing_currency).lower()
    cov = coverage(school)
    if cov.state != "ACTIVE":
        return currency, 0
    if school.monthly_amount_cents is not None:
        return currency, school.monthly_amount_cents
    return currency, s.school_price_month_cents if cov.paid_by == "stripe" else 0


def price_list() -> dict[str, str | int]:
    """What a school pays, as the portal shows it."""
    s = get_settings()
    return {"currency": s.billing_currency.lower(), "month_cents": s.school_price_month_cents, "year_cents": s.school_price_year_cents}
