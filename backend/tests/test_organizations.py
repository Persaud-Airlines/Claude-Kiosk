"""Organizations, their locations, and the people who run them."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from app.core.security import create_token

from .conftest import ORG_PW, PRINCIPAL_PW, SUPER, accept_link, kh, login, pair_kiosk

SUPER_PW = SUPER[1]


@pytest.fixture
def rival(client, super_headers):
    """A second organization with one school, its own administrator and principal."""
    tag = uuid.uuid4().hex[:6]
    org = client.post("/api/v1/organizations", headers=super_headers, json={
        "name": f"Rival Board {tag}", "admin_name": "Rita Rival", "admin_email": f"rita-{tag}@rival.test"}).json()
    accept_link(client, org["password_link"], ORG_PW)
    loc = client.post(f"/api/v1/organizations/{org['id']}/locations", headers=super_headers, json={
        "name": f"Rival School {tag}", "principal_name": "Ron", "principal_email": f"ron-{tag}@rival.test"}).json()
    accept_link(client, loc["password_link"], PRINCIPAL_PW)
    return {"org": org["id"], "school": loc["id"], "admin": login(client, f"rita-{tag}@rival.test", ORG_PW),
            "principal": login(client, f"ron-{tag}@rival.test", PRINCIPAL_PW), "principal_email": f"ron-{tag}@rival.test"}


def test_hierarchy_organization_location_room_kiosk(client, school, super_headers, org_admin):
    for headers in (super_headers, org_admin):
        orgs = client.get("/api/v1/organizations", headers=headers).json()
        mine = next(o for o in orgs if o["id"] == school["org_id"])
        assert (mine["locations_total"], mine["kiosks_total"], mine["locations_grace"]) == (1, 2, 1)
        locs = client.get(f"/api/v1/locations?organization_id={school['org_id']}", headers=headers).json()
        assert [x["id"] for x in locs] == [school["id"]] and locs[0]["rooms_total"] == 2
        detail = client.get(f"/api/v1/locations/{school['id']}", headers=headers).json()
        rooms = {r["room_number"]: r for r in detail["rooms"]}
        assert set(rooms) == {"205", "112"}
        assert [k["device_uid"] for k in rooms["205"]["kiosks"]] == [school["k205"]["_uid"]]
        assert detail["unassigned_kiosks"] == []
    # The principal can open their own location too, and nobody else's.
    assert client.get(f"/api/v1/locations/{school['id']}", headers=school["principal"]).status_code == 200
    assert client.get(f"/api/v1/locations/{school['id']}", headers=school["teacher"]).status_code == 403


def test_an_organization_cannot_reach_another(client, school, org_admin, rival):
    kiosk = school["k205"]["_id"]
    for headers in (rival["admin"], rival["principal"]):
        for method, path, body in (
            ("GET", f"/api/v1/locations/{school['id']}", None),
            ("GET", f"/api/v1/kiosks/{kiosk}", None),
            ("GET", f"/api/v1/kiosks?school_id={school['id']}", None),
            ("PATCH", f"/api/v1/kiosks/{kiosk}", {"name": "stolen"}),
            ("POST", f"/api/v1/kiosks/{kiosk}/commands", {"command": "FACTORY_RESET"}),
            ("DELETE", f"/api/v1/kiosks/{kiosk}", None),
            ("POST", f"/api/v1/locations/{school['id']}/restart-kiosks", None),
            ("GET", f"/api/v1/billing/status?school_id={school['id']}", None),
            ("GET", f"/api/v1/payments?school_id={school['id']}", None),
        ):
            r = client.request(method, path, headers=headers, json=body)
            assert r.status_code == 404, (path, r.status_code, r.text)
    for method, path, body in (
        ("GET", f"/api/v1/organizations/{school['org_id']}", None),
        ("PATCH", f"/api/v1/organizations/{school['org_id']}", {"name": "Hijacked"}),
        ("GET", f"/api/v1/organizations/{school['org_id']}/admins", None),
        ("POST", f"/api/v1/organizations/{school['org_id']}/admins", {"full_name": "Eve", "email": "eve@evil.test"}),
        ("POST", f"/api/v1/organizations/{school['org_id']}/locations", {"name": "Fake School"}),
        ("PATCH", f"/api/v1/locations/{school['id']}", {"name": "Hijacked"}),
        ("GET", f"/api/v1/locations/{school['id']}/admins", None),
        ("POST", f"/api/v1/locations/{school['id']}/admins", {"full_name": "Eve", "email": "eve@evil.test"}),
        ("DELETE", f"/api/v1/locations/{school['id']}", {"confirm_school_name": school["name"], "password": ORG_PW}),
        ("GET", f"/api/v1/payments?organization_id={school['org_id']}", None),
    ):
        r = client.request(method, path, headers=rival["admin"], json=body)
        assert r.status_code == 404, (path, r.status_code, r.text)
    assert [o["id"] for o in client.get("/api/v1/organizations", headers=rival["admin"]).json()] == [rival["org"]]
    assert [x["id"] for x in client.get("/api/v1/locations", headers=rival["admin"]).json()] == [rival["school"]]
    assert client.get("/api/v1/kiosks", headers=rival["admin"]).json() == []
    assert client.get(f"/api/v1/locations/{school['id']}", headers=org_admin).json()["name"] == school["name"]


def test_only_the_operator_manages_organizations(client, school, org_admin):
    for headers in (org_admin, school["principal"], school["teacher"]):
        assert client.post("/api/v1/organizations", headers=headers, json={"name": "New Board"}).status_code == 403
        assert client.get("/api/v1/admin/overview", headers=headers).status_code == 403
        assert client.get("/api/v1/admin/activity", headers=headers).status_code == 403
        assert client.request("DELETE", f"/api/v1/organizations/{school['org_id']}", headers=headers,
                              json={"confirm_name": f"District Board {school['n']}", "password": ORG_PW}).status_code == 403


def test_organization_adds_and_edits_locations(client, school, org_admin, super_headers, rival):
    url = f"/api/v1/organizations/{school['org_id']}/locations"
    r = client.post(url, headers=org_admin, json={"name": "Hillside Elementary", "address": "1 Hill Rd", "timezone": "America/Vancouver",
                                                  "principal_name": "Hana", "principal_email": f"hana{school['n']}@board.test"})
    assert r.status_code == 201, r.text
    new = r.json()
    assert new["billing"]["state"] == "GRACE" and new["billing"]["days_left"] == 7 and new["organization_id"] == school["org_id"]
    accept_link(client, new["password_link"], PRINCIPAL_PW)
    login(client, f"hana{school['n']}@board.test", PRINCIPAL_PW)
    assert client.post(url, headers=org_admin, json={"name": "X School", "timezone": "Mars/Base"}).status_code == 422
    assert client.post(url, headers=org_admin, json={"name": "X School", "principal_name": "No Email"}).status_code == 422
    r = client.patch(f"/api/v1/locations/{new['id']}", headers=org_admin, json={"name": "Hillside Public School"})
    assert r.status_code == 200 and r.json()["name"] == "Hillside Public School"
    # Moving a school to a different organization is the operator's decision.
    assert client.patch(f"/api/v1/locations/{new['id']}", headers=org_admin, json={"organization_id": rival["org"]}).status_code == 403
    r = client.patch(f"/api/v1/locations/{new['id']}", headers=super_headers, json={"organization_id": rival["org"]})
    assert r.status_code == 200 and r.json()["organization_id"] == rival["org"]
    assert client.get(f"/api/v1/locations/{new['id']}", headers=org_admin).status_code == 404


def test_operator_notes_stay_private(client, school, super_headers, org_admin):
    url = f"/api/v1/organizations/{school['org_id']}"
    client.patch(url, headers=super_headers, json={"notes": "Pays late, call Dana first"})
    assert client.get(url, headers=org_admin).json()["notes"] is None
    r = client.patch(url, headers=org_admin, json={"contact_phone": "905-555-0100", "notes": "overwritten"})
    assert r.status_code == 200 and "Dana" not in r.text
    assert client.get(url, headers=super_headers).json()["notes"] == "Pays late, call Dana first"


def test_organization_names_are_unique(client, school, super_headers):
    r = client.post("/api/v1/organizations", headers=super_headers, json={"name": f"district board {school['n']}"})
    assert r.status_code == 409


def test_password_links_work_once_and_only_the_newest(client, school, org_admin):
    people = client.get(f"/api/v1/locations/{school['id']}/admins", headers=org_admin).json()
    principal = next(p for p in people if p["role"] == "PRINCIPAL")
    first = client.post(f"/api/v1/users/{principal['id']}/password-link", headers=org_admin).json()
    second = client.post(f"/api/v1/users/{principal['id']}/password-link", headers=org_admin).json()
    old_token = first["url"].split("#token=")[1]
    assert client.post("/api/v1/auth/set-password", json={"token": old_token, "new_password": "Another-Pass-123!"}).status_code == 410
    accept_link(client, second, "Replaced-Pass-123!")
    login(client, principal["email"], "Replaced-Pass-123!")
    token = second["url"].split("#token=")[1]
    assert client.post("/api/v1/auth/set-password", json={"token": token, "new_password": "Third-Pass-123!"}).status_code == 410
    # The old session ended, a weak password is refused, and other kinds of token are not accepted.
    assert client.get("/api/v1/auth/me", headers=school["principal"]).status_code == 401
    third = client.post(f"/api/v1/users/{principal['id']}/password-link", headers=org_admin).json()["url"].split("#token=")[1]
    assert client.post("/api/v1/auth/set-password", json={"token": third, "new_password": "aaaaaaaaaaaa"}).status_code == 422
    expired = create_token(principal["id"], "set_password", timedelta(seconds=-5), {"ver": 999})
    access = org_admin["Authorization"].split()[1]
    for bad in (expired, access, "x" * 40):
        assert client.post("/api/v1/auth/set-password", json={"token": bad, "new_password": "Fourth-Pass-123!"}).status_code == 410


def test_people_can_only_be_managed_from_above_and_within(client, school, org_admin, rival, super_headers):
    teacher = next(u for u in client.get("/api/v1/users", headers=school["principal"]).json() if u["role"] == "TEACHER")
    me = client.get("/api/v1/auth/me", headers=org_admin).json()
    principal = client.get("/api/v1/auth/me", headers=school["principal"]).json()
    link = lambda uid, h: client.post(f"/api/v1/users/{uid}/password-link", headers=h).status_code  # noqa: E731
    assert link(teacher["id"], org_admin) == 404  # an organization does not manage (or see) teachers
    assert link(principal["id"], rival["admin"]) == 404
    assert link(principal["id"], rival["principal"]) == 404
    assert link(me["id"], school["principal"]) == 404  # nobody manages upwards
    assert link(me["id"], org_admin) == 403  # nor hands themselves a link that skips the current password
    assert link(principal["id"], super_headers) == 404  # the operator goes through the school, which logs it
    assert link(me["id"], super_headers) == 200
    # Roles cannot be used to climb out of a school.
    for role in ("ORG_ADMIN", "SUPERSUDO"):
        assert client.patch(f"/api/v1/users/{teacher['id']}", headers=school["principal"], json={"role": role}).status_code == 403
        assert client.post("/api/v1/users", headers=school["principal"],
                           json={"email": "z@z.test", "full_name": "Z", "role": role}).status_code == 403
        assert client.patch(f"/api/v1/users/{principal['id']}", headers=rival["admin"], json={"role": role}).status_code == 404


def test_operator_gets_a_locked_out_principal_back_in_and_the_school_can_see_it(client, school, super_headers):
    email = f"principal{school['n']}@school.test"
    r = client.post(f"/api/v1/locations/{school['id']}/admins", headers=super_headers, json={"full_name": "ignored", "email": email})
    assert r.status_code == 201 and r.json()["full_name"] == "Pat Principal"
    accept_link(client, r.json()["password_link"], "Recovered-Pass-123!")
    headers = login(client, email, "Recovered-Pass-123!")
    log = client.get("/api/v1/audit-logs?action=PASSWORD_LINK_CREATED", headers=headers).json()
    assert log and log[0]["actor"] == "EduSafe support"
    # Someone who works at a different school is not silently taken over.
    r = client.post(f"/api/v1/locations/{school['id']}/admins", headers=super_headers,
                    json={"full_name": "T", "email": f"teacher{school['n']}@school.test"})
    assert r.status_code == 409


def test_deleted_staff_disappear_but_their_actions_stay_attributed(client, school):
    r = client.post("/api/v1/users", headers=school["principal"], json={
        "email": f"admin{school['n']}@school.test", "full_name": "Ada Admin", "role": "SCHOOL_ADMIN", "password": "School-Admin-123!"})
    ada = r.json()
    ah = login(client, ada["email"], "School-Admin-123!")
    assert client.patch(f"/api/v1/schools/{school['id']}", headers=ah, json={"address": "2 New St"}).status_code == 200
    assert client.delete(f"/api/v1/users/{ada['id']}", headers=ah).status_code == 400  # not yourself
    assert client.delete(f"/api/v1/users/{ada['id']}", headers=school["teacher"]).status_code == 403
    assert client.delete(f"/api/v1/users/{ada['id']}", headers=school["principal"]).status_code == 204
    assert client.get("/api/v1/auth/me", headers=ah).status_code == 401
    assert ada["id"] not in [u["id"] for u in client.get("/api/v1/users", headers=school["principal"]).json()]
    log = client.get("/api/v1/audit-logs?action=UPDATE_SCHOOL_SETTINGS", headers=school["principal"]).json()
    assert log[0]["actor"] == "Ada Admin (removed)"


def test_two_factor_can_be_reset_for_a_lost_phone(client, school, org_admin):
    import pyotp

    secret = client.post("/api/v1/auth/mfa/enroll", headers=school["principal"]).json()["secret"]
    client.post("/api/v1/auth/mfa/confirm", headers=school["principal"], json={"code": pyotp.TOTP(secret).now()})
    creds = {"email": f"principal{school['n']}@school.test", "password": PRINCIPAL_PW}
    assert client.post("/api/v1/auth/login", json=creds).json()["mfa_required"] is True
    me = client.get("/api/v1/auth/me", headers=school["principal"]).json()
    assert client.patch(f"/api/v1/users/{me['id']}", headers=school["principal"], json={"reset_mfa": True}).status_code == 400
    assert client.patch(f"/api/v1/users/{me['id']}", headers=org_admin, json={"reset_mfa": True}).status_code == 200
    assert client.post("/api/v1/auth/login", json=creds).json()["access_token"]


def test_deleting_an_organization_removes_everything_but_keeps_payments_and_a_record(client, school, super_headers, org_admin):
    pay = client.post("/api/v1/payments/manual", headers=super_headers, json={
        "school_ids": [school["id"]], "amount_cents": 23988, "currency": "cad", "method": "CHEQUE", "reference": "CHQ-77",
        "received_on": "2026-11-01", "covers_from": "2026-11-01", "covers_until": "2027-10-31"}).json()[0]
    url, name = f"/api/v1/organizations/{school['org_id']}", f"District Board {school['n']}"
    assert client.request("DELETE", url, headers=super_headers, json={"confirm_name": "District", "password": SUPER_PW}).status_code == 422
    assert client.request("DELETE", url, headers=super_headers, json={"confirm_name": name, "password": "wrong"}).status_code == 403
    assert client.request("DELETE", url, headers=super_headers, json={"confirm_name": name, "password": SUPER_PW}).status_code == 204
    assert client.get(url, headers=super_headers).status_code == 404
    assert client.get(f"/api/v1/locations/{school['id']}", headers=super_headers).status_code == 404
    for headers in (org_admin, school["principal"], school["teacher"]):
        assert client.get("/api/v1/auth/me", headers=headers).status_code == 401
    r = client.get("/api/v1/kiosk/config", headers=kh(school["k205"]))
    assert r.status_code == 401 and r.json()["detail"] == "device_revoked"
    kept = next(p for p in client.get("/api/v1/payments?q=chq-77", headers=super_headers).json()["items"] if p["id"] == pay["id"])
    assert (kept["organization_name"], kept["school_name"], kept["organization_id"]) == (name, school["name"], None)
    log = client.get("/api/v1/admin/activity", headers=super_headers).json()
    entry = next(e for e in log if e["action"] == "DELETE_ORGANIZATION" and e["details"]["name"] == name)
    assert entry["details"]["locations"] == [school["name"]] and entry["details"]["kiosks"] == 2


def test_organization_admin_can_pair_a_kiosk_into_a_new_room(client, school, org_admin):
    r = client.post("/api/v1/kiosk/pair/init", json={"device_uid": f"ORGPAIR{school['n']:04d}"}).json()
    assert "/app/pair?code=" in r["pairing_url"]
    body = {"pairing_code": r["pairing_code"], "new_room_number": "301", "name": "Third floor"}
    assert client.post("/api/v1/kiosks/claim", headers=org_admin, json=body).status_code == 422  # which location?
    r = client.post("/api/v1/kiosks/claim", headers=org_admin, json={**body, "school_id": school["id"]})
    assert r.status_code == 200 and r.json()["room_number"] == "301" and r.json()["name"] == "Third floor"


def test_kiosk_in_another_organization_cannot_be_claimed(client, school, rival):
    pair_kiosk(client, school["principal"], school["rooms"]["205"], f"CLAIMED{school['n']:04d}")
    r = client.post("/api/v1/kiosk/pair/init", json={"device_uid": f"CLAIMED{school['n']:04d}"}).json()
    r = client.post("/api/v1/kiosks/claim", headers=rival["admin"],
                    json={"pairing_code": r["pairing_code"], "new_room_number": "1", "school_id": rival["school"]})
    assert r.status_code == 409
