#!/usr/bin/env python3
"""Connect EduSafe to your Stripe account in one step.

  python scripts/stripe_setup.py

Asks for your secret key, shows what it is going to do, and after your OK:
  1. creates the monthly price (or finds the one it made before),
  2. creates the webhook that tells EduSafe about payments, with exactly the notifications it needs,
  3. sets up Stripe's customer page (cards, invoices, cancelling),
  4. writes the settings to backend/.env.
It is safe to run again: nothing is created twice. Use a test key (sk_test_...) first to try everything without real money.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import stripe  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.fsutil import restrict_to_owner  # noqa: E402

EVENTS = [
    "checkout.session.completed", "customer.subscription.created", "customer.subscription.updated",
    "customer.subscription.deleted", "invoice.finalized", "invoice.paid", "invoice.payment_failed", "invoice.voided",
    "invoice.marked_uncollectible", "charge.refunded",
]


def set_env(values: dict[str, str], path: Path) -> None:
    """Replaces the settings in .env and keeps every other line."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    left = dict(values)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in left:
            lines[i] = f"{key}={left.pop(key)}"
    path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in left.items())]) + "\n", encoding="utf-8")
    restrict_to_owner(path)


def find_or_create_price(client: stripe.StripeClient, currency: str, cents: int) -> str:
    lookup = f"edusafe_school_monthly_{currency}_{cents}"
    found = client.v1.prices.list(params={"lookup_keys": [lookup], "active": True, "limit": 1}).data
    if found:
        return found[0].id
    product = client.v1.products.create(params={"name": "EduSafe school subscription",
                                                "description": "Unlimited kiosks, staff and students for one school"})
    return client.v1.prices.create(params={"product": product.id, "currency": currency, "unit_amount": cents,
                                           "recurring": {"interval": "month"}, "lookup_key": lookup}).id


def webhook(client: stripe.StripeClient, url: str, have_secret: bool) -> str | None:
    """Returns a new signing secret, None when the existing webhook was kept, or "" if Stripe did not show the secret."""
    for w in client.v1.webhook_endpoints.list(params={"limit": 100}).data:
        if w.url == url:
            if have_secret:
                client.v1.webhook_endpoints.update(w.id, params={"enabled_events": EVENTS})
                return None
            client.v1.webhook_endpoints.delete(w.id)  # Stripe shows a secret only once, so an unknown one is useless
    made = client.v1.webhook_endpoints.create(params={"url": url, "enabled_events": EVENTS, "description": "EduSafe payments"})
    return made.to_dict().get("secret") or ""


def customer_page(client: stripe.StripeClient) -> None:
    if client.v1.billing_portal.configurations.list(params={"active": True, "is_default": True, "limit": 1}).data:
        return
    client.v1.billing_portal.configurations.create(params={
        "business_profile": {"headline": "EduSafe by DE-TECH-TIVE TECHNOLOGIES Inc"},
        "features": {
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            "customer_update": {"enabled": True, "allowed_updates": ["email", "address", "phone", "name", "tax_id"]},
            "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
        },
    })


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--currency", choices=["cad", "usd"], help="asked for when left out")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = ap.parse_args()
    s = get_settings()
    env_path = BACKEND / ".env"
    if not s.public_base_url.startswith("https://"):
        print(f"PUBLIC_BASE_URL is {s.public_base_url}. Stripe can only reach an https address. Install the server first.", file=sys.stderr)
        return 1
    key = s.stripe_secret_key or getpass.getpass("Stripe secret key (sk_live_... or sk_test_..., it is not shown while you type): ").strip()
    if not key.startswith(("sk_", "rk_")):
        print("That is not a secret key. In Stripe: Developers > API keys > Secret key.", file=sys.stderr)
        return 1
    currency = args.currency or (input("Currency, cad or usd [cad]: ").strip().lower() or "cad")
    if currency not in ("cad", "usd"):
        print("Please enter cad or usd.", file=sys.stderr)
        return 1
    client = stripe.StripeClient(key, max_network_retries=2)
    url = f"{s.public_base_url.rstrip('/')}/api/v1/billing/webhook"
    live = key.startswith(("sk_live_", "rk_live_"))
    print(f"\nThis will use your {'LIVE account: real customers and real money' if live else 'TEST account: no real money'}.")
    print(f"  Price:    {s.school_monthly_price_cents / 100:.2f} {currency.upper()} per school and month")
    print(f"  Webhook:  {url}")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        print("Nothing was changed.")
        return 0
    try:
        price = find_or_create_price(client, currency, s.school_monthly_price_cents)
        secret = webhook(client, url, bool(s.stripe_webhook_secret and s.stripe_secret_key == key))
        customer_page(client)
    except stripe.StripeError as exc:
        print(f"\nStripe said no: {exc.user_message or exc}", file=sys.stderr)
        return 1
    values = {"STRIPE_SECRET_KEY": key, "STRIPE_PRICE_ID_SCHOOL_MONTHLY": price, "BILLING_CURRENCY": currency}
    if secret:
        values["STRIPE_WEBHOOK_SECRET"] = secret
    set_env(values, env_path)
    print(f"\nDone. The settings are in {env_path}.")
    if secret == "":
        print("One step is left: Stripe did not show the webhook's signing secret. In Stripe, open Developers > Webhooks,\n"
              f"click {url}, copy the signing secret (whsec_...) and put it into that file as STRIPE_WEBHOOK_SECRET=")
    print("Now restart the server:  powershell -ExecutionPolicy Bypass -File ..\\deploy\\windows\\restart.ps1")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
