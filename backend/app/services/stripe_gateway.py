"""The only module that talks to Stripe.

Every call runs in a worker thread with a timeout. The Stripe SDK is synchronous: calling it directly from a request
handler would freeze the whole server, kiosks and emergency sign-ins included, whenever Stripe is slow.
Results are returned as plain dicts because the SDK's own objects changed behaviour between major versions.
"""
from __future__ import annotations

import logging
from typing import Any

import stripe
from fastapi import HTTPException, status
from fastapi.concurrency import run_in_threadpool

from ..core.config import get_settings

log = logging.getLogger("detechtive.stripe")
StripeError = stripe.StripeError
_MAX_PAGES = 50  # 5,000 records per list: a safety stop, not an expected size


def configured() -> bool:
    return bool(get_settings().stripe_secret_key)


def _client() -> stripe.StripeClient:
    return stripe.StripeClient(get_settings().stripe_secret_key, http_client=stripe.RequestsClient(timeout=20),
                               max_network_retries=2)


def _plain(obj: Any) -> Any:
    return obj.to_dict() if hasattr(obj, "to_dict") else obj


async def _call(path: str, *args, **kwargs) -> dict:
    """_call("customers.create", params={...}) -> dict"""

    def run() -> dict:
        target: Any = _client().v1
        for part in path.split("."):
            target = getattr(target, part)
        return _plain(target(*args, **kwargs))

    return await run_in_threadpool(run)


async def _list(path: str, params: dict) -> list[dict]:
    rows: list[dict] = []
    params = {"limit": 100, **params}
    for _ in range(_MAX_PAGES):
        page = await _call(f"{path}.list", params=params)
        data = page.get("data") or []
        rows += data
        if not page.get("has_more") or not data:
            break
        params["starting_after"] = data[-1]["id"]
    return rows


def require_configured() -> None:
    if not configured():
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Card payments are not set up on this server yet")


def unavailable(exc: Exception) -> HTTPException:
    log.warning("Stripe request failed: %s", exc)
    return HTTPException(status.HTTP_502_BAD_GATEWAY, "Stripe did not accept the request. Try again in a minute.")


async def create_customer(name: str, email: str | None, metadata: dict[str, str], idempotency_key: str) -> dict:
    params: dict[str, Any] = {"name": name, "metadata": metadata}
    if email:
        params["email"] = email
    return await _call("customers.create", params=params, options={"idempotency_key": idempotency_key})


async def create_checkout(params: dict) -> dict:
    return await _call("checkout.sessions.create", params=params)


async def create_portal(customer_id: str, return_url: str, configuration: str | None = None) -> dict:
    params = {"customer": customer_id, "return_url": return_url}
    if configuration:  # without it Stripe needs a default page, which exists only if someone saved it in the dashboard
        params["configuration"] = configuration
    return await _call("billing_portal.sessions.create", params=params)


async def get_price(price_id: str) -> dict:
    return await _call("prices.retrieve", price_id)


async def get_subscription(subscription_id: str) -> dict:
    return await _call("subscriptions.retrieve", subscription_id)


async def cancel_subscription(subscription_id: str) -> None:
    """Cancels now. A subscription that no longer exists counts as cancelled."""
    try:
        await _call("subscriptions.cancel", subscription_id)
    except stripe.InvalidRequestError as exc:
        if exc.http_status == 404 or "canceled" in str(exc).lower():
            return
        # Someone who chose to go from yearly to monthly has a schedule waiting, and that can own the subscription.
        schedule = object_id((await get_subscription(subscription_id)).get("schedule"))
        if not schedule:
            raise
        await _call("subscription_schedules.cancel", schedule)


async def list_subscriptions(customer_id: str) -> list[dict]:
    return await _list("subscriptions", {"customer": customer_id, "status": "all"})


async def list_invoices(customer_id: str) -> list[dict]:
    return await _list("invoices", {"customer": customer_id, "expand": ["data.payments"]})


async def get_invoice(invoice_id: str) -> dict:
    return await _call("invoices.retrieve", invoice_id, params={"expand": ["payments"]})


async def invoice_for_payment_intent(payment_intent_id: str) -> str | None:
    rows = await _call("invoice_payments.list", params={
        "limit": 1, "payment": {"type": "payment_intent", "payment_intent": payment_intent_id}})
    data = rows.get("data") or []
    return object_id(data[0].get("invoice")) if data else None


async def list_refunds(since: int) -> list[dict]:
    """Refunds created after a Unix timestamp, for the whole Stripe account."""
    return await _list("refunds", {"created": {"gte": since}})


def object_id(value: Any) -> str | None:
    """Stripe fields hold either an id or, when expanded, the whole object."""
    if isinstance(value, dict):
        return value.get("id")
    return value or None
