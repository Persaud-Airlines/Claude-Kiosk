"""Neither the platform operator nor an organization may see student records: students, sign-ins, staff, audit logs."""
from __future__ import annotations

import pytest
from starlette.websockets import WebSocketDisconnect

SCHOOL_RECORDS = [
    "/api/v1/schools/{sid}/classrooms",
    "/api/v1/schools/{sid}/dashboard",
    "/api/v1/schools/{sid}/events",
    "/api/v1/schools/{sid}/out-now",
    "/api/v1/schools/{sid}/roll-call",
    "/api/v1/schools/{sid}/locate?q=ab",
    "/api/v1/students?school_id={sid}",
    "/api/v1/flags?school_id={sid}",
    "/api/v1/audit-logs?school_id={sid}",
    "/api/v1/users?school_id={sid}",
    "/api/v1/schools/current?school_id={sid}",
    "/api/v1/classrooms/{room}/events",
    "/api/v1/schools/{sid}/stats/students",
    "/api/v1/kiosks/{kiosk}/log",
]


@pytest.mark.parametrize("path", SCHOOL_RECORDS)
def test_operator_and_organization_blocked_from_school_records(client, school, super_headers, org_admin, path):
    url = path.format(sid=school["id"], room=school["rooms"]["205"], kiosk=school["k205"]["_id"])
    assert client.get(url, headers=school["principal"]).status_code == 200, "the school itself can read this"
    for who, headers in (("operator", super_headers), ("organization", org_admin)):
        r = client.get(url, headers=headers)
        assert r.status_code in (403, 404), (who, path, r.status_code, r.text)


def test_what_they_do_see_contains_no_student_or_staff_data(client, school, super_headers, org_admin):
    r = client.post("/api/v1/kiosk/events", headers={k: v for k, v in school["k205"].items() if not k.startswith("_")},
                    json={"event_type": "SIGN_OUT", "destination": "Library", "first_name": "Zebediah", "last_name": "Quillfeather",
                          "entry_method": "MANUAL"})
    assert r.status_code == 200, r.text
    for headers in (super_headers, org_admin):
        for path in (f"/api/v1/locations/{school['id']}", f"/api/v1/kiosks?school_id={school['id']}", "/api/v1/locations",
                     "/api/v1/organizations", "/api/v1/payments", f"/api/v1/billing/status?school_id={school['id']}"):
            r = client.get(path, headers=headers)
            assert r.status_code == 200, (path, r.text)
            for secret in ("Zebediah", "Quillfeather", "Terry Teacher", "student", "destination"):
                assert secret.lower() not in r.text.lower(), (path, secret)
    overview = client.get("/api/v1/admin/overview", headers=super_headers)
    assert overview.status_code == 200 and "Quillfeather" not in overview.text
    # The operator does not see who works at a school either.
    assert client.get(f"/api/v1/locations/{school['id']}/admins", headers=super_headers).status_code == 403


def test_operator_and_organization_cannot_open_live_feed(client, school, super_headers, org_admin):
    for headers in (super_headers, org_admin):
        with client.websocket_connect(f"/api/v1/ws/schools/{school['id']}") as ws:
            ws.send_text('{"token": "%s"}' % headers["Authorization"].split(" ", 1)[1])
            with pytest.raises(WebSocketDisconnect) as exc:
                ws.receive_text()
            assert exc.value.code == 4401


def test_operator_and_organization_cannot_change_school_records(client, school, super_headers, org_admin):
    for headers in (super_headers, org_admin):
        for method, path, body in (
            ("POST", "/api/v1/students", {"first_name": "A", "last_name": "B"}),
            ("POST", f"/api/v1/schools/{school['id']}/emergency?kind=FIRE&active=true", None),
            ("PATCH", f"/api/v1/schools/{school['id']}", {"flag_threshold_count": 9}),
            ("POST", "/api/v1/users", {"email": "x@y.test", "full_name": "X", "role": "TEACHER"}),
        ):
            r = client.request(method, path, headers=headers, json=body)
            assert r.status_code in (403, 404), (path, r.status_code, r.text)
