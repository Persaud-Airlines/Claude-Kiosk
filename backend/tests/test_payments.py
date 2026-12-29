"""Payment history, coverage, and who may see or manage billing."""
from __future__ import annotations

import csv
import io
import json
import time
import uuid
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core.config import get_settings
from app.core.database import get_sessionmaker
from app.models import School
from app.services import stripe_gateway
from app.services.payments import sync_from_stripe

from .conftest import kh
from .test_flags_security import _stripe_sig
from .test_policies import manual_event, run_db

NOW = int(time.time())
MONTH = 30 * 86400


def hook(client, etype, obj, event_id=None):
    payload = json.dumps({"id": event_id or f"evt_{uuid.uuid4().hex}", "object": "event", "type": etype, "data": {"object": obj}})
    r = client.post("/api/v1/billing/webhook", content=payload, headers={"Stripe-Signature": _stripe_sig(payload)})
    assert r.status_code == 200, r.text
    return r.json()


def invoice(school_id=None, *, status="paid", sub="sub_x", customer="cus_x", amount=4999, legacy=False, **extra):
    """An invoice as Stripe sends it today, or (legacy) the way API versions before 2025 did."""
    iid = extra.pop("id", f"in_{uuid.uuid4().hex[:16]}")
    paid = amount if status == "paid" else 0
    meta = {"school_id": school_id} if school_id else {}
    inv = {"id": iid, "object": "invoice", "status": status, "customer": customer, "currency": "cad", "amount_due": amount, "amount_paid": paid,
           "attempted": True, "number": f"EDU-{iid[-6:]}", "created": NOW, "hosted_invoice_url": f"https://invoice.stripe.com/{iid}",
           "invoice_pdf": f"https://invoice.stripe.com/{iid}/pdf", "status_transitions": {"finalized_at": NOW, "paid_at": NOW if paid else None},
           "lines": {"data": [{"period": {"start": NOW, "end": NOW + MONTH}}]}, **extra}
    if legacy:
        inv |= {"subscription": sub, "payment_intent": f"pi_{iid}", "subscription_details": {"metadata": meta}}
    else:
        inv |= {"parent": {"type": "subscription_details", "subscription_details": {"subscription": sub, "metadata": meta}},
                "payments": {"data": [{"payment": {"type": "payment_intent", "payment_intent": f"pi_{iid}"}}]}}
    return inv


def subscription(school_id, *, sid="sub_x", status="active", customer="cus_x", amount=4999, **extra):
    return {"id": sid, "object": "subscription", "status": status, "customer": customer, "currency": "cad", "created": NOW,
            "metadata": {"school_id": school_id} if school_id else {}, "cancel_at_period_end": False,
            "items": {"data": [{"current_period_end": NOW + MONTH, "quantity": 1,
                                "price": {"unit_amount": amount, "currency": "cad", "recurring": {"interval": "month", "interval_count": 1}}}]}, **extra}


def payments(client, headers, **params):
    return client.get("/api/v1/payments", headers=headers, params=params).json()["items"]


def status_of(client, headers, school):
    return client.get(f"/api/v1/billing/status?school_id={school['id']}", headers=headers).json()


def manual(client, headers, school_ids, **over):
    body = {"school_ids": school_ids, "amount_cents": 49900, "currency": "CAD", "method": "CHEQUE", "reference": "CHQ-1001",
            "received_on": date.today().isoformat(), "covers_from": date.today().isoformat(),
            "covers_until": (date.today() + timedelta(days=364)).isoformat(), **over}
    return client.post("/api/v1/payments/manual", headers=headers, json=body)


@pytest.fixture
def stripe_on(monkeypatch):
    """Stripe is configured; every API call is answered from this fake account and recorded."""
    class Fake:
        def __init__(self):
            self.calls, self.subs, self.invoices, self.refunds, self.fail, self.prices = [], {}, {}, [], set(), {}

        def patch(self, name, fn):
            async def call(*a):
                self.calls.append((name, *a))
                if name in self.fail:
                    raise stripe_gateway.stripe.APIConnectionError("Stripe is down")
                return fn(*a)
            monkeypatch.setattr(stripe_gateway, name, call)

    f = Fake()
    monkeypatch.setattr(get_settings(), "stripe_secret_key", "sk_test_fake")
    f.patch("create_customer", lambda name, email, meta, key: {"id": "cus_" + uuid.uuid4().hex[:10]})
    f.patch("create_checkout", lambda params: {"url": "https://checkout.stripe.com/x"})
    f.patch("create_portal", lambda customer, back, configuration: {"url": "https://billing.stripe.com/x"})
    f.patch("get_price", lambda pid: f.prices[pid])
    f.patch("get_subscription", lambda sid: f.subs[sid])
    f.patch("get_invoice", lambda iid: f.invoices[iid])
    f.patch("cancel_subscription", lambda sid: None)
    f.patch("list_subscriptions", lambda c: [s for s in f.subs.values() if s["customer"] == c])
    f.patch("list_invoices", lambda c: [i for i in f.invoices.values() if i["customer"] == c])
    f.patch("list_refunds", lambda since: f.refunds)
    f.patch("invoice_for_payment_intent", lambda pi: next((i for i in f.invoices if pi == f"pi_{i}"), None))
    return f


# ------------------------------------------------------------------------------------------------ Stripe history
@pytest.mark.parametrize("legacy", [False, True])
def test_paid_invoice_is_recorded_for_its_location(client, school, super_headers, legacy):
    inv = invoice(school["id"], legacy=legacy, sub=f"sub_{school['n']}")
    hook(client, "invoice.paid", inv)
    hook(client, "invoice.payment_succeeded", inv)  # Stripe announces the same payment twice
    rows = payments(client, super_headers, school_id=school["id"])
    assert len(rows) == 1
    p = rows[0]
    assert (p["status"], p["amount_paid_cents"], p["currency"], p["source"]) == ("PAID", 4999, "cad", "STRIPE")
    assert (p["school_name"], p["organization_name"]) == (school["name"], f"District Board {school['n']}")
    assert p["reference"] == inv["number"] and p["invoice_url"].startswith("https://") and p["period_end"]
    assert status_of(client, super_headers, school)["state"] == "ACTIVE"


def test_notifications_out_of_order_cannot_undo_a_payment(client, school, super_headers):
    paid = invoice(school["id"])
    hook(client, "invoice.paid", paid)
    hook(client, "invoice.finalized", {**paid, "status": "open", "amount_paid": 0, "attempted": False})
    hook(client, "invoice.payment_failed", {**paid, "status": "open", "amount_paid": 0})
    assert [p["status"] for p in payments(client, super_headers, school_id=school["id"])] == ["PAID"]


def test_failed_then_recovered_payment(client, school, super_headers):
    failed = invoice(school["id"], status="open", next_payment_attempt=NOW + 86400)
    hook(client, "invoice.payment_failed", failed)
    p = payments(client, super_headers, school_id=school["id"])[0]
    assert p["status"] == "FAILED" and p["next_attempt_at"]
    ov = client.get("/api/v1/admin/overview", headers=super_headers).json()
    assert p["id"] in [x["id"] for x in ov["failed_payments"]]
    hook(client, "invoice.paid", {**invoice(school["id"]), "id": failed["id"]})
    p = payments(client, super_headers, school_id=school["id"])
    assert [(x["status"], x["next_attempt_at"]) for x in p] == [("PAID", None)]


def test_refunds_are_taken_off(client, school, super_headers):
    inv = invoice(school["id"])
    hook(client, "invoice.paid", inv)
    summary = lambda: client.get(f"/api/v1/payments/summary?organization_id={school['org_id']}", headers=super_headers).json()  # noqa: E731
    assert summary()["received_this_month"] == [{"currency": "cad", "amount_cents": 4999}]
    hook(client, "charge.refunded", {"id": "ch_1", "payment_intent": f"pi_{inv['id']}", "amount_refunded": 500})
    p = payments(client, super_headers, school_id=school["id"])[0]
    assert (p["status"], p["amount_refunded_cents"]) == ("PARTIALLY_REFUNDED", 500)
    hook(client, "charge.refunded", {"id": "ch_1", "payment_intent": f"pi_{inv['id']}", "amount_refunded": 4999})
    hook(client, "invoice.updated", inv)  # a later copy of the invoice does not hide the refund
    assert payments(client, super_headers, school_id=school["id"])[0]["status"] == "REFUNDED"
    assert summary()["received_this_month"] == [{"currency": "cad", "amount_cents": 0}]


def test_invoice_paid_outside_stripe_counts_in_full(client, school, super_headers):
    hook(client, "invoice.paid", {**invoice(school["id"]), "amount_paid": 0})
    assert payments(client, super_headers, school_id=school["id"])[0]["amount_paid_cents"] == 4999


def test_unrelated_stripe_customers_are_ignored(client, super_headers):
    before = client.get("/api/v1/payments", headers=super_headers).json()["total"]
    hook(client, "invoice.paid", invoice(None, sub="sub_other_business", customer="cus_other_business"))
    hook(client, "charge.refunded", {"id": "ch_9", "payment_intent": "pi_other", "amount_refunded": 100})
    assert client.get("/api/v1/payments", headers=super_headers).json()["total"] == before


def test_one_customer_paying_for_two_schools_is_never_mixed_up(client, school, super_headers, org_admin):
    """All schools of an organization share one Stripe customer, so the customer id alone proves nothing."""
    second = client.post(f"/api/v1/organizations/{school['org_id']}/locations", headers=org_admin, json={"name": "Second School"}).json()
    cus = f"cus_shared{school['n']}"

    async def _customer(db):
        from app.models import OrganizationBoard
        (await db.get(OrganizationBoard, uuid.UUID(school["org_id"]))).stripe_customer_id = cus
        await db.commit()
    run_db(client, _customer)
    for sid, sub in ((school["id"], "sub_one"), (second["id"], "sub_two")):
        hook(client, "customer.subscription.created", subscription(sid, sid=f"{sub}{school['n']}", customer=cus))
    hook(client, "customer.subscription.deleted", subscription(None, sid=f"sub_two{school['n']}", customer=cus, status="canceled"))
    assert status_of(client, org_admin, school)["state"] == "ACTIVE"
    assert status_of(client, org_admin, second)["subscription_status"] == "canceled"
    # An invoice nobody can place is kept under the organization, and changes no school's status.
    hook(client, "invoice.payment_failed", invoice(None, sub="sub_unknown", customer=cus, status="open"))
    assert status_of(client, org_admin, school)["state"] == "ACTIVE"
    unplaced = [p for p in payments(client, org_admin) if p["school_id"] is None]
    assert len(unplaced) == 1 and unplaced[0]["organization_id"] == school["org_id"]


def test_late_cancellation_of_a_replaced_subscription_changes_nothing(client, school, super_headers):
    hook(client, "customer.subscription.created", subscription(school["id"], sid="sub_old"))
    hook(client, "customer.subscription.updated", subscription(school["id"], sid="sub_new"))
    hook(client, "customer.subscription.deleted", subscription(school["id"], sid="sub_old", status="canceled"))
    assert status_of(client, super_headers, school)["state"] == "ACTIVE"
    hook(client, "customer.subscription.deleted", subscription(school["id"], sid="sub_new", status="canceled"))
    st = status_of(client, super_headers, school)
    assert st["state"] == "GRACE" and st["days_left"] == 7


def test_events_are_checked_against_stripes_current_state(client, school, super_headers, stripe_on):
    """The event says 'active', but by now the subscription has been cancelled."""
    stripe_on.subs["sub_late"] = subscription(school["id"], sid="sub_late", status="canceled")
    hook(client, "customer.subscription.updated", subscription(school["id"], sid="sub_late", status="active"))
    assert status_of(client, super_headers, school)["subscription_status"] == "canceled"
    # When Stripe cannot be reached, the signed event itself is used.
    stripe_on.fail.add("get_subscription")
    hook(client, "customer.subscription.updated", subscription(school["id"], sid="sub_late", status="active"))
    assert status_of(client, super_headers, school)["state"] == "ACTIVE"


def test_sync_repairs_missed_notifications(client, school, super_headers, org_admin, stripe_on):
    cus = f"cus_sync{school['n']}"

    async def _customer(db):
        from app.models import OrganizationBoard
        (await db.get(OrganizationBoard, uuid.UUID(school["org_id"]))).stripe_customer_id = cus
        await db.commit()
    run_db(client, _customer)
    stripe_on.subs = {"sub_a": subscription(school["id"], sid="sub_a", status="canceled", customer=cus, created=NOW - 999),
                      "sub_b": subscription(school["id"], sid="sub_b", customer=cus, amount=2500)}
    a, b = invoice(school["id"], sub="sub_a", customer=cus), invoice(school["id"], sub="sub_b", customer=cus, amount=2500)
    stripe_on.invoices = {a["id"]: a, b["id"]: b}
    stripe_on.refunds = [{"id": "re_1", "status": "succeeded", "amount": 4999, "payment_intent": f"pi_{a['id']}"},
                         {"id": "re_2", "status": "failed", "amount": 2500, "payment_intent": f"pi_{b['id']}"}]
    for _ in range(2):  # running it again changes nothing
        r = client.post("/api/v1/payments/sync", headers=super_headers)
        assert r.status_code == 200 and r.json()["errors"] == [], r.text
        got = {p["reference"]: p["status"] for p in payments(client, org_admin)}
        assert got == {a["number"]: "REFUNDED", b["number"]: "PAID"}
    st = status_of(client, org_admin, school)
    assert st["state"] == "ACTIVE" and st["monthly"] == {"currency": "cad", "amount_cents": 2500}
    stripe_on.fail.add("list_invoices")
    assert client.post("/api/v1/payments/sync", headers=super_headers).json()["errors"]
    assert client.post("/api/v1/payments/sync", headers=org_admin).status_code == 403


# ------------------------------------------------------------------------------------------- manual payments
def test_a_cheque_keeps_a_school_running_without_stripe(client, school, super_headers, org_admin):
    async def lapse(db):
        s = await db.get(School, uuid.UUID(school["id"]))
        s.subscription_lapsed_at = datetime.now(timezone.utc) - timedelta(days=30)
        await db.commit()
    run_db(client, lapse)
    assert manual_event(client, school["k205"], "SIGN_IN").status_code == 423
    r = manual(client, super_headers, [school["id"]])
    assert r.status_code == 201, r.text
    assert manual_event(client, school["k205"], "SIGN_IN").status_code == 200
    st = status_of(client, org_admin, school)
    assert (st["state"], st["paid_by"]) == ("ACTIVE", "manual") and st["monthly"]["amount_cents"] in range(4150, 4175)
    # A returned cheque: voiding it takes the coverage away again but keeps the entry.
    pid = r.json()[0]["id"]
    assert client.post(f"/api/v1/payments/{pid}/void", headers=org_admin).status_code == 403
    assert client.post(f"/api/v1/payments/{pid}/void", headers=super_headers).json()["status"] == "VOID"
    assert status_of(client, org_admin, school)["state"] == "RESTRICTED"
    assert manual_event(client, school["k205"], "SIGN_IN").status_code == 423


def test_coverage_ends_with_seven_days_of_grace(client, school, super_headers):
    today = date.today()
    manual(client, super_headers, [school["id"]], covers_from=(today - timedelta(days=60)).isoformat(),
           covers_until=(today - timedelta(days=3)).isoformat())
    st = status_of(client, super_headers, school)
    assert st["state"] == "GRACE" and st["days_left"] in (5, 6, 7)
    manual(client, super_headers, [school["id"]], covers_until=(today + timedelta(days=1)).isoformat())
    assert status_of(client, super_headers, school)["state"] == "ACTIVE"


def test_a_cancelled_subscription_does_not_end_manual_coverage(client, school, super_headers):
    manual(client, super_headers, [school["id"]])
    hook(client, "customer.subscription.deleted", subscription(school["id"], status="canceled"))
    assert status_of(client, super_headers, school)["state"] == "ACTIVE"


def test_one_cheque_for_several_schools_and_input_checks(client, school, super_headers):
    second = client.post(f"/api/v1/organizations/{school['org_id']}/locations", headers=super_headers, json={"name": "Cheque School"}).json()
    r = manual(client, super_headers, [school["id"], second["id"], school["id"]])
    assert [p["school_name"] for p in r.json()] == [school["name"], "Cheque School"]
    assert manual(client, super_headers, [school["id"]], amount_cents=0).status_code == 422
    assert manual(client, super_headers, [school["id"]], amount_cents=0, method="COMPLIMENTARY").status_code == 201
    assert manual(client, super_headers, [school["id"]], method="COMPLIMENTARY").status_code == 422
    assert manual(client, super_headers, [school["id"]], method="STRIPE").status_code == 422
    assert manual(client, super_headers, [school["id"]], covers_until="2020-01-01").status_code == 422
    assert manual(client, super_headers, [school["id"]], covers_until="2126-01-01").status_code == 422
    assert manual(client, super_headers, [str(uuid.uuid4())]).status_code == 404


def test_currencies_are_never_added_together(client, school, super_headers):
    manual(client, super_headers, [school["id"]], amount_cents=1000, currency="cad")
    manual(client, super_headers, [school["id"]], amount_cents=2000, currency="usd")
    s = client.get(f"/api/v1/payments/summary?organization_id={school['org_id']}", headers=super_headers).json()
    assert s["received_this_month"] == [{"currency": "cad", "amount_cents": 1000}, {"currency": "usd", "amount_cents": 2000}]
    assert len(s["months"]) == 12 and s["months"][-1]["month"] == datetime.now().strftime("%Y-%m")


# --------------------------------------------------------------------------------------- who sees and who pays
def test_each_audience_sees_only_its_own_payments(client, school, super_headers, org_admin):
    second = client.post(f"/api/v1/organizations/{school['org_id']}/locations", headers=org_admin, json={"name": "Sibling School"}).json()
    other_org = client.post("/api/v1/organizations", headers=super_headers, json={"name": f"Other {uuid.uuid4().hex[:6]}"}).json()
    other = client.post(f"/api/v1/organizations/{other_org['id']}/locations", headers=super_headers, json={"name": "Stranger School"}).json()
    manual(client, super_headers, [school["id"], second["id"], other["id"]], note="private remark")
    names = lambda h: sorted(p["school_name"] for p in payments(client, h) if p["school_name"])  # noqa: E731
    assert names(school["principal"]) == [school["name"]]
    assert names(org_admin) == sorted([school["name"], "Sibling School"])
    assert "Stranger School" in names(super_headers)
    assert client.get("/api/v1/payments", headers=school["teacher"]).status_code == 403
    assert "private remark" not in client.get("/api/v1/payments", headers=org_admin).text
    assert client.get(f"/api/v1/payments?school_id={other['id']}", headers=org_admin).status_code == 404
    text = client.get("/api/v1/payments/export.csv", headers=org_admin).text
    assert "Sibling School" in text and "Stranger School" not in text


def test_csv_export_cannot_run_formulas(client, school, super_headers):
    manual(client, super_headers, [school["id"]], reference='=HYPERLINK("http://evil.test")')
    r = client.get(f"/api/v1/payments/export.csv?school_id={school['id']}", headers=super_headers)
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert rows[0]["Reference"].startswith("'=") and rows[0]["Due"] == "499.00" and rows[0]["Currency"] == "CAD"
    assert "attachment" in r.headers["content-disposition"]


def test_checkout_uses_the_organizations_customer_and_only_once(client, school, org_admin, stripe_on):
    r = client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]})
    assert r.status_code == 200, r.text
    params = next(c for c in stripe_on.calls if c[0] == "create_checkout")[1]
    assert params["subscription_data"]["metadata"] == {"school_id": school["id"]} and school["name"] in params["subscription_data"]["description"]
    assert params["success_url"].startswith("http://portal.test/app/org/locations/")
    client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]})
    customers = {c[1]["customer"] for c in stripe_on.calls if c[0] == "create_checkout"}
    assert len(customers) == 1 and len([c for c in stripe_on.calls if c[0] == "create_customer"]) == 1
    # Already subscribed, or subscribed with an unpaid invoice: never a second subscription.
    for state in ("active", "past_due"):
        stripe_on.subs["sub_1"] = subscription(school["id"], sid="sub_1", status=state)
        hook(client, "customer.subscription.updated", stripe_on.subs["sub_1"])
        assert client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]}).status_code == 409


def test_a_principal_never_reaches_the_organizations_stripe_page(client, school, org_admin, stripe_on):
    """That page lists every school's invoices and can cancel any of them."""
    client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]})
    org_customer = next(c for c in stripe_on.calls if c[0] == "create_checkout")[1]["customer"]
    stripe_on.subs["sub_1"] = subscription(school["id"], sid="sub_1", customer=org_customer)
    hook(client, "customer.subscription.created", stripe_on.subs["sub_1"])
    st = status_of(client, school["principal"], school)
    assert st["managed_by_organization"] == f"District Board {school['n']}" and st["can_manage"] is False and st["has_customer"] is False
    assert client.post("/api/v1/billing/create-portal-session", headers=school["principal"], json={}).status_code == 409
    assert client.post("/api/v1/billing/create-checkout-session", headers=school["principal"], json={}).status_code == 403
    assert client.post("/api/v1/billing/create-portal-session", headers=org_admin, json={}).status_code == 200


def test_an_independent_school_pays_for_itself(client, school, stripe_on):
    assert status_of(client, school["principal"], school)["can_manage"] is True
    r = client.post("/api/v1/billing/create-checkout-session", headers=school["principal"], json={})
    assert r.status_code == 200
    kind = next(c for c in stripe_on.calls if c[0] == "create_customer")[3]
    assert kind == {"school_id": school["id"]}
    assert client.post("/api/v1/billing/create-portal-session", headers=school["principal"], json={}).status_code == 200
    assert client.post("/api/v1/billing/create-checkout-session", headers=school["teacher"], json={}).status_code == 403


def test_operator_can_make_a_payment_link_for_a_customer(client, school, super_headers, stripe_on):
    r = client.post("/api/v1/billing/create-checkout-session", headers=super_headers, json={"school_id": school["id"]})
    assert r.status_code == 200
    params = next(c for c in stripe_on.calls if c[0] == "create_checkout")[1]
    assert params["success_url"] == "http://portal.test/app/payment-complete"


def test_stripe_trouble_is_reported_not_hidden(client, school, org_admin, super_headers, stripe_on):
    stripe_on.fail.add("create_checkout")
    assert client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]}).status_code == 502
    # A location is never deleted while its subscription could not be cancelled.
    stripe_on.subs["sub_1"] = subscription(school["id"], sid="sub_1")
    hook(client, "customer.subscription.created", stripe_on.subs["sub_1"])
    stripe_on.fail.add("cancel_subscription")
    from .conftest import SUPER
    body = {"confirm_school_name": school["name"], "password": SUPER[1]}
    r = client.request("DELETE", f"/api/v1/locations/{school['id']}", headers=super_headers, json=body)
    assert r.status_code == 502 and "Nothing was deleted" in r.json()["detail"]
    assert client.get("/api/v1/kiosk/config", headers=kh(school["k205"])).status_code == 200
    stripe_on.fail.clear()
    assert client.request("DELETE", f"/api/v1/locations/{school['id']}", headers=super_headers, json=body).status_code == 204
    assert ("cancel_subscription", "sub_1") in stripe_on.calls


def test_without_stripe_keys_nothing_breaks(client, school, org_admin, super_headers):
    assert client.post("/api/v1/billing/create-checkout-session", headers=org_admin, json={"school_id": school["id"]}).status_code == 503
    assert client.post("/api/v1/payments/sync", headers=super_headers).status_code == 503
    result = client.portal.call(lambda: sync_from_stripe(get_sessionmaker()))
    assert result.invoices == 0


def test_days_left_are_counted_the_way_people_do():
    from datetime import datetime, timedelta, timezone

    from app.models import School, SubscriptionStatus
    from app.services.billing_policy import coverage

    end = datetime(2027, 1, 10, 12, tzinfo=timezone.utc)
    s = School(name="x", subscription_status=SubscriptionStatus.canceled, subscription_lapsed_at=end, created_at=end)
    after = lambda **kw: coverage(s, end + timedelta(**kw))  # noqa: E731
    assert [after(seconds=0).days_left, after(microseconds=1).days_left, after(days=1).days_left, after(days=6, hours=23).days_left] == [7, 7, 6, 1]
    assert (after(days=7).state, after(days=7).days_left) == ("RESTRICTED", 0)


# ----------------------------------------------------------------------------------------------- cancelling
def cancelled(sub, *, ended, reason="cancellation_requested"):
    return {**sub, "status": "canceled", "ended_at": ended, "canceled_at": ended, "cancellation_details": {"reason": reason}}


def kiosks_off(client, school):
    return client.get("/api/v1/kiosk/config", headers=kh(school["k205"])).json()["restricted"]


def test_cancelling_in_stripe_switches_the_kiosks_off(client, school, super_headers):
    sub = subscription(school["id"], sid=f"sub_c{school['n']}")
    hook(client, "customer.subscription.created", sub)
    # Cancelled on Stripe's page: paid until the end of the period, so nothing changes yet.
    hook(client, "customer.subscription.updated", {**sub, "cancel_at_period_end": True})
    st = status_of(client, super_headers, school)
    assert (st["state"], st["cancels_at_period_end"]) == ("ACTIVE", True) and kiosks_off(client, school) is False
    # The paid time is over. No extra 7 days: those are for late payments.
    end = cancelled(sub, ended=NOW - 60)
    hook(client, "customer.subscription.deleted", end)
    st = status_of(client, super_headers, school)
    assert (st["state"], st["days_left"], st["subscription_status"]) == ("RESTRICTED", 0, "canceled")
    assert datetime.fromisoformat(st["restricted_on"]).timestamp() == NOW - 60
    assert kiosks_off(client, school) and manual_event(client, school["k205"], "SIGN_IN").status_code == 423
    hook(client, "customer.subscription.updated", end)  # the regular check with Stripe sees it again: same date
    assert status_of(client, super_headers, school)["restricted_on"] == st["restricted_on"]
    # Emergencies still work, and a new subscription switches everything back on.
    client.post(f"/api/v1/schools/{school['id']}/emergency?kind=LOCKDOWN&active=true", headers=school["teacher"])
    assert manual_event(client, school["k205"], "SIGN_IN").status_code == 200
    client.post(f"/api/v1/schools/{school['id']}/emergency?kind=LOCKDOWN&active=false", headers=school["principal"])
    hook(client, "customer.subscription.created", subscription(school["id"], sid=f"sub_d{school['n']}"))
    assert status_of(client, super_headers, school)["state"] == "ACTIVE" and kiosks_off(client, school) is False


def test_late_payments_keep_their_seven_days(client, school, super_headers):
    """Stripe gives up after several failed attempts and ends the subscription itself. That is not a cancellation."""
    sub = subscription(school["id"], sid=f"sub_l{school['n']}")
    hook(client, "customer.subscription.created", sub)
    hook(client, "customer.subscription.updated", {**sub, "status": "past_due"})
    hook(client, "customer.subscription.deleted", cancelled(sub, ended=NOW, reason="payment_failed"))
    st = status_of(client, super_headers, school)
    assert (st["state"], st["days_left"]) == ("GRACE", 7) and kiosks_off(client, school) is False


def test_a_cheque_after_a_cancellation_has_its_own_grace(client, school, super_headers):
    sub = subscription(school["id"], sid=f"sub_q{school['n']}")
    hook(client, "customer.subscription.created", sub)
    hook(client, "customer.subscription.deleted", cancelled(sub, ended=NOW - 60 * 86400))
    today = date.today()
    r = manual(client, super_headers, [school["id"]], covers_from=(today - timedelta(days=40)).isoformat(), covers_until=(today - timedelta(days=2)).isoformat())
    assert r.status_code == 201
    st = status_of(client, super_headers, school)
    assert st["state"] == "GRACE" and st["days_left"] in (5, 6), "the cheque ran out two days ago"


# ------------------------------------------------------------------------------------------- monthly and yearly plan
def checkout(client, headers, school, stripe_on, **body):
    r = client.post("/api/v1/billing/create-checkout-session", headers=headers, json={"school_id": school["id"], **body})
    assert r.status_code == 200, r.text
    return next(params for name, *params in reversed(stripe_on.calls) if name == "create_checkout")[0]["line_items"][0]


def test_a_school_pays_by_the_month_or_by_the_year(client, school, super_headers, stripe_on):
    prices = status_of(client, super_headers, school)["prices"]
    assert (prices["month_cents"], prices["year_cents"]) == (4999, 49900)
    for body, cents, interval in (({}, 4999, "month"), ({"plan": "month"}, 4999, "month"), ({"plan": "year"}, 49900, "year")):
        item = checkout(client, super_headers, school, stripe_on, **body)["price_data"]
        assert (item["unit_amount"], item["recurring"]) == (cents, {"interval": interval})
    r = client.post("/api/v1/billing/create-checkout-session", headers=super_headers, json={"school_id": school["id"], "plan": "week"})
    assert r.status_code == 422


def test_nobody_is_charged_another_price_than_the_portal_shows(client, school, super_headers, stripe_on, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "stripe_price_year", "price_year")
    right = {"active": True, "unit_amount": 49900, "currency": s.billing_currency, "recurring": {"interval": "year"}}
    stripe_on.prices["price_year"] = right
    assert checkout(client, super_headers, school, stripe_on, plan="year")["price"] == "price_year"
    for wrong in ({"unit_amount": 19900}, {"currency": "eur"}, {"active": False}, {"recurring": {"interval": "month"}}):
        stripe_on.prices["price_year"] = {**right, **wrong}
        assert checkout(client, super_headers, school, stripe_on, plan="year")["price_data"]["unit_amount"] == 49900, wrong

    async def gone(_pid):
        raise stripe_gateway.stripe.InvalidRequestError("No such price", "price")
    monkeypatch.setattr(stripe_gateway, "get_price", gone)
    assert checkout(client, super_headers, school, stripe_on, plan="year")["price_data"]["unit_amount"] == 49900


def test_a_yearly_subscription(client, school, super_headers):
    sub = subscription(school["id"], sid=f"sub_y{school['n']}", amount=49900)
    item = sub["items"]["data"][0]
    item["price"]["recurring"] = {"interval": "year", "interval_count": 1}
    item["current_period_end"] = NOW + 365 * 86400
    hook(client, "customer.subscription.created", sub)
    st = status_of(client, super_headers, school)
    assert (st["state"], st["plan"]) == ("ACTIVE", "year")
    assert st["monthly"] == {"currency": "cad", "amount_cents": 4158}, "counts as a twelfth in the monthly figures"
    assert datetime.fromisoformat(st["covered_until"]) > datetime.now(timezone.utc) + timedelta(days=360)
    item["price"].update(unit_amount=4999, recurring={"interval": "month", "interval_count": 1})
    hook(client, "customer.subscription.updated", sub)
    st = status_of(client, super_headers, school)
    assert (st["plan"], st["monthly"]["amount_cents"]) == ("month", 4999)


def test_switching_to_yearly_shows_the_year_that_was_bought(client, school, super_headers):
    year_end = NOW + 365 * 86400
    inv = invoice(school["id"], amount=47500, sub=f"sub_s{school['n']}")
    inv["lines"]["data"] = [{"amount": -2400, "period": {"start": NOW, "end": NOW + 14 * 86400}},  # credit for the unused days
                            {"amount": 49900, "period": {"start": NOW, "end": year_end}}]
    hook(client, "invoice.paid", inv)
    row = payments(client, super_headers, school_id=school["id"])[0]
    assert datetime.fromisoformat(row["period_end"]).timestamp() == year_end and row["amount_paid_cents"] == 47500


def test_the_customer_page_is_the_one_made_for_edusafe(client, school, stripe_on, monkeypatch):
    monkeypatch.setattr(get_settings(), "stripe_portal_configuration", "bpc_edusafe")
    checkout(client, school["principal"], school, stripe_on)  # creates the customer
    assert client.post("/api/v1/billing/create-portal-session", headers=school["principal"], json={}).status_code == 200
    assert next(c for c in stripe_on.calls if c[0] == "create_portal")[3] == "bpc_edusafe"


def test_cancelling_a_subscription_with_a_planned_change(monkeypatch):
    """After "switch to monthly when my year is over", Stripe keeps the subscription in a schedule."""
    import asyncio

    calls = []

    async def fake(path, *args, **_kw):
        calls.append((path, *args))
        if path == "subscriptions.cancel":
            raise stripe_gateway.stripe.InvalidRequestError("The subscription is managed by a schedule", "id", http_status=400)
        return {"id": "sub_1", "schedule": "sub_sched_1"} if path == "subscriptions.retrieve" else {}

    monkeypatch.setattr(stripe_gateway, "_call", fake)
    asyncio.run(stripe_gateway.cancel_subscription("sub_1"))
    assert calls[-1] == ("subscription_schedules.cancel", "sub_sched_1")


def test_the_first_price_in_an_old_settings_file_no_longer_counts(tmp_path):
    from app.core.config import Settings

    env = tmp_path / ".env"
    env.write_text("SCHOOL_MONTHLY_PRICE_CENTS=1999\nSTRIPE_PRICE_ID_SCHOOL_MONTHLY=price_old\n", encoding="utf-8")
    s = Settings(_env_file=env)
    assert (s.school_price_month_cents, s.school_price_year_cents, s.stripe_price_month) == (4999, 49900, None)


def test_the_website_shows_the_real_prices():
    from app.core.config import BACKEND_DIR, Settings

    page = (BACKEND_DIR.parent / "site" / "index.html").read_text(encoding="utf-8")
    fields = Settings.model_fields
    for cents in (fields["school_price_month_cents"].default, fields["school_price_year_cents"].default):
        assert (f"${cents / 100:.2f}" if cents % 100 else f"${cents // 100}") in page
    assert "19.99" not in page
