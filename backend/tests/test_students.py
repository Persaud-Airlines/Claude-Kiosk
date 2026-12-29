"""Student list and history."""
from __future__ import annotations

import csv
import io
from datetime import date, timedelta

from .test_policies import manual_event


def test_teachers_can_add_a_student_and_sign_them_in(client, school):
    t = school["teacher"]
    r = client.post("/api/v1/students", headers=t, json={"first_name": "nadia", "last_name": "o'neil", "student_number": "77001"})
    assert r.status_code == 201 and (r.json()["first_name"], r.json()["last_name"]) == ("Nadia", "O'Neil")
    e = client.post("/api/v1/events/staff", headers=t, json={"student_id": r.json()["id"], "classroom_id": school["rooms"]["205"], "event_type": "SIGN_IN"})
    assert e.status_code == 201 and e.json()["entry_method"] == "STAFF"
    r = client.post("/api/v1/students", headers=t, json={"first_name": "Other", "last_name": "Person", "student_number": " 77001 "})
    assert r.status_code == 409 and "Nadia O'Neil" in r.json()["detail"]
    assert client.post("/api/v1/students", headers=t, json={"first_name": "123", "last_name": "???"}).status_code == 422


def test_changing_a_number_to_one_that_is_taken_is_refused(client, school):
    p = school["principal"]
    a = client.post("/api/v1/students", headers=p, json={"first_name": "Al", "last_name": "Pha", "student_number": "A1"}).json()
    b = client.post("/api/v1/students", headers=p, json={"first_name": "Be", "last_name": "Ta", "student_number": "B1"}).json()
    assert client.patch(f"/api/v1/students/{b['id']}", headers=p, json={"student_number": "A1"}).status_code == 409
    assert client.patch(f"/api/v1/students/{a['id']}", headers=p, json={"student_number": "A1", "grade": "9"}).status_code == 200
    assert client.patch(f"/api/v1/students/{a['id']}", headers=p, json={"first_name": None}).json()["first_name"] == "Al"


def test_full_history_of_one_student_with_export(client, school, super_headers, org_admin):
    for i in range(6):
        assert manual_event(client, school["k205"], "SIGN_OUT" if i % 2 == 0 else "SIGN_IN", "Hana", "Story").status_code == 200
    manual_event(client, school["k205"], "SIGN_OUT", "Someone", "Else")
    sid = next(s["id"] for s in client.get("/api/v1/students?q=story", headers=school["principal"]).json())
    page = client.get(f"/api/v1/students/{sid}/events?limit=4", headers=school["teacher"]).json()
    assert page["total"] == 6 and len(page["items"]) == 4
    rest = client.get(f"/api/v1/students/{sid}/events?limit=4&offset=4", headers=school["teacher"]).json()["items"]
    assert len({e["id"] for e in page["items"] + rest}) == 6 and all(e["student_name"] == "Hana Story" for e in rest)
    tomorrow = (date.today() + timedelta(days=2)).isoformat()
    assert client.get(f"/api/v1/students/{sid}/events?since={tomorrow}", headers=school["principal"]).json()["total"] == 0
    r = client.get(f"/api/v1/students/{sid}/events.csv", headers=school["principal"])
    rows = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
    assert len(rows) == 6 and rows[0]["Action"] == "Signed out" and rows[0]["Room"] == "205"
    assert "Story-Hana-history" in r.headers["content-disposition"]
    assert client.get(f"/api/v1/students/{sid}/events.csv", headers=school["teacher"]).status_code == 403
    for headers in (super_headers, org_admin):
        assert client.get(f"/api/v1/students/{sid}/events", headers=headers).status_code == 403
    log = client.get("/api/v1/audit-logs?action=EXPORT_STUDENT_HISTORY", headers=school["principal"]).json()
    assert log and log[0]["details"] == {"rows": 6}
