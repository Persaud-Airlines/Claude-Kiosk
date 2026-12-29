#!/usr/bin/env python3
"""Connect EduSafe to your Stripe account in one step. On Windows use deploy\\windows\\connect-stripe.ps1, which also
restarts the server and checks the connection.

  python scripts/stripe_setup.py
  python scripts/stripe_setup.py --check    # is everything connected? Changes nothing

Asks for your secret key, shows what it is going to do, and after your OK:
  1. creates the monthly and the yearly price (or finds the ones it made before),
  2. creates the webhook that tells EduSafe about payments, with exactly the notifications it needs,
  3. sets up Stripe's customer page (cards, invoices, switching between monthly and yearly, cancelling),
  4. writes the settings to backend/.env.
It is safe to run again: nothing is created twice. Use a test key (sk_test_...) first to try everything without real money.

To change the prices, set SCHOOL_PRICE_MONTH_CENTS and SCHOOL_PRICE_YEAR_CENTS in backend/.env and run this again. New
subscriptions pay the new price. Existing ones keep theirs until you change them in Stripe.
"""
from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import httpx  # noqa: E402
import stripe  # noqa: E402

from app.core.config import Settings, get_settings  # noqa: E402
from app.core.fsutil import restrict_to_owner  # noqa: E402

EVENTS = [
    "checkout.session.completed", "customer.subscription.created", "customer.subscription.updated",
    "customer.subscription.deleted", "invoice.finalized", "invoice.paid", "invoice.payment_failed", "invoice.voided",
    "invoice.marked_uncollectible", "charge.refunded",
]


RETIRED = ("SCHOOL_MONTHLY_PRICE_CENTS=", "STRIPE_PRICE_ID_SCHOOL_MONTHLY=")  # the first price; no longer read


def set_env(values: dict[str, str], path: Path) -> None:
    """Replaces the settings in .env and keeps every other line, except settings that no longer have any effect."""
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [ln for ln in lines if not ln.startswith(RETIRED)]
    left = dict(values)
    for i, line in enumerate(lines):
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in left:
            lines[i] = f"{key}={left.pop(key)}"
    path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in left.items())]) + "\n", encoding="utf-8")
    restrict_to_owner(path)


def find_or_create_prices(client: stripe.StripeClient, currency: str, cents: dict[str, int]) -> tuple[str, dict[str, str]]:
    """(product, {"month": price, "year": price}). Both belong to one product, so that customers can switch between them."""
    keys = {plan: f"edusafe_school_{plan}_{currency}_{amount}" for plan, amount in cents.items()}
    first = f"edusafe_school_monthly_{currency}_1999"  # the price made by the first version of this script: keep its product
    found = client.v1.prices.list(params={"lookup_keys": [*keys.values(), first], "active": True, "limit": 10}).data
    prices = {plan: p.id for plan, key in keys.items() for p in found if p.lookup_key == key}
    if found:
        product = found[0].product if isinstance(found[0].product, str) else found[0].product.id
    else:
        product = client.v1.products.create(params={"name": "EduSafe school subscription",
                                                    "description": "EduSafe service for one school"}).id
    for plan, amount in cents.items():
        if plan not in prices:
            prices[plan] = client.v1.prices.create(params={
                "product": product, "currency": currency, "unit_amount": amount, "recurring": {"interval": plan},
                "tax_behavior": "exclusive",  # if you ever collect HST with Stripe Tax, it is added on top
                "lookup_key": keys[plan], "nickname": "Yearly" if plan == "year" else "Monthly"}).id
    return product, prices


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


def customer_page(client: stripe.StripeClient, product: str, prices: list[str]) -> str:
    """Creates or updates EduSafe's own customer page and returns its id. A page you made in the dashboard is not touched."""
    params = {
        "business_profile": {"headline": "EduSafe by DE-TECH-TIVE TECHNOLOGIES Inc"},
        "features": {
            "invoice_history": {"enabled": True},
            "payment_method_update": {"enabled": True},
            "customer_update": {"enabled": True, "allowed_updates": ["email", "address", "phone", "name", "tax_id"]},
            "subscription_cancel": {"enabled": True, "mode": "at_period_end"},
            # To yearly: at once, and the unused days of the month are taken off. To monthly: when the paid year is over.
            "subscription_update": {
                "enabled": True, "default_allowed_updates": ["price"], "proration_behavior": "always_invoice",
                "products": [{"product": product, "prices": prices, "adjustable_quantity": {"enabled": False}}],
                "schedule_at_period_end": {"conditions": [{"type": "shortening_interval"}]},
            },
        },
        "metadata": {"edusafe": "customer-page"},
    }
    pages = client.v1.billing_portal.configurations
    for page in pages.list(params={"active": True, "limit": 100}).data:
        if (page.to_dict().get("metadata") or {}).get("edusafe") == "customer-page":
            return pages.update(page.id, params=params).id
    return pages.create(params=params).id


def check(client: stripe.StripeClient, s: Settings, url: str) -> int:
    """Asks Stripe and this server whether card payments, cancellations and refunds will arrive. Changes nothing."""
    problems = 0

    def report(ok: bool, good: str, otherwise: str) -> None:
        nonlocal problems
        problems += not ok
        print(f"  {'OK     ' if ok else 'PROBLEM'}  {good if ok else otherwise}")

    currency = s.billing_currency.lower()
    for plan, price_id, cents in (("month", s.stripe_price_month, s.school_price_month_cents), ("year", s.stripe_price_year, s.school_price_year_cents)):
        p = {}
        if price_id:
            try:
                p = client.v1.prices.retrieve(price_id).to_dict()
            except stripe.InvalidRequestError:
                pass
        right = (True, cents, currency, plan) == (p.get("active"), p.get("unit_amount"), p.get("currency"), (p.get("recurring") or {}).get("interval"))
        report(right, f"Price: {cents / 100:.2f} {currency.upper()} a {plan}", f"The price per {plan} is missing in Stripe or has another amount.")
    mine = [w.to_dict() for w in client.v1.webhook_endpoints.list(params={"limit": 100}).data if w.url == url]
    heard = bool(mine) and mine[0].get("status") == "enabled" and set(EVENTS) <= set(mine[0].get("enabled_events") or [])
    report(heard, "Stripe reports payments, cancellations and refunds to this server", "Stripe does not report to this server yet.")
    try:
        code = httpx.post(url, content=b"{}", timeout=20).status_code
    except httpx.HTTPError as exc:
        code = type(exc).__name__
    # An unsigned message must be refused with 400. That proves the way from the internet to this server, and that it checks.
    report(code == 400, f"{url} is reachable and refuses forged messages",
           "The server has no webhook secret yet. Restart it, then check again." if code == 503 else f"{url} does not answer as expected ({code}). Is the tunnel running?")
    print("Everything is connected." if not problems else "Run this script again without --check. If a problem stays, send these lines to support.")
    return 1 if problems else 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--currency", choices=["cad", "usd"], help="default: BILLING_CURRENCY in backend/.env, or cad")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--check", action="store_true", help="only check the connection")
    args = ap.parse_args()
    s = get_settings()
    env_path = BACKEND / ".env"
    if not s.public_base_url.startswith("https://"):
        print(f"PUBLIC_BASE_URL is {s.public_base_url}. Stripe can only reach an https address. Install the server first.", file=sys.stderr)
        return 1
    url = f"{s.public_base_url.rstrip('/')}/api/v1/billing/webhook"
    if args.check:
        if not s.stripe_secret_key:
            print("Card payments are off: no Stripe key is set up on this server.", file=sys.stderr)
            return 1
        try:
            return check(stripe.StripeClient(s.stripe_secret_key, max_network_retries=2), s, url)
        except stripe.StripeError as exc:
            print(f"Stripe said no: {exc.user_message or exc}", file=sys.stderr)
            return 1
    key = s.stripe_secret_key or getpass.getpass("Stripe secret key (sk_live_... or sk_test_..., it is not shown while you type): ").strip()
    if not key.startswith(("sk_", "rk_")):
        print("That is not a secret key. In Stripe: Developers > API keys > Secret key.", file=sys.stderr)
        return 1
    currency = args.currency or s.billing_currency.lower()
    client = stripe.StripeClient(key, max_network_retries=2)
    live = key.startswith(("sk_live_", "rk_live_"))
    print(f"\nThis will use your {'LIVE account: real customers and real money' if live else 'TEST account: no real money'}.")
    cents = {"month": s.school_price_month_cents, "year": s.school_price_year_cents}
    for plan, amount in cents.items():
        print(f"  Price:    {amount / 100:.2f} {currency.upper()} per school and {plan}")
    print(f"  Webhook:  {url}")
    if not args.yes and input("Continue? [y/N] ").strip().lower() != "y":
        print("Nothing was changed.")
        return 2
    try:
        product, prices = find_or_create_prices(client, currency, cents)
        secret = webhook(client, url, bool(s.stripe_webhook_secret and s.stripe_secret_key == key))
        page = customer_page(client, product, [prices["month"], prices["year"]])
    except stripe.StripeError as exc:
        print(f"\nStripe said no: {exc.user_message or exc}", file=sys.stderr)
        return 1
    values = {"STRIPE_SECRET_KEY": key, "STRIPE_PRICE_MONTH": prices["month"], "STRIPE_PRICE_YEAR": prices["year"],
              "STRIPE_PORTAL_CONFIGURATION": page, "BILLING_CURRENCY": currency}
    if secret:
        values["STRIPE_WEBHOOK_SECRET"] = secret
    set_env(values, env_path)
    print(f"\nDone. The settings are in {env_path}.")
    if secret == "":
        print("One step is left: Stripe did not show the webhook's signing secret. In Stripe, open Developers > Webhooks,\n"
              f"click {url}, copy the signing secret (whsec_...) and put it into that file as STRIPE_WEBHOOK_SECRET=")
    print("They count after the next restart of the server.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
