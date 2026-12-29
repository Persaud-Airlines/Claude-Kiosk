"""Retention, unpaid-school lockout, emergency (lockdown / fire) sign-in only, and confirmed deletions."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.core.database import get_sessionmaker
from app.models import EventType, HallPassEvent, School, SecurityAuditLog, Student
from app.services.retention import purge_expired

from .conftest import PRINCIPAL_PW, kh, pair_kiosk

SUPER_PW = "Sup3r-Secret-Pass!"


def run_db(client, fn):
    async def _run():
        async with get_sessionmaker()() as db:
            return await fn(db)
    return client.portal.call(_run)


def manual_event(client, kiosk, event_type, first="Pat", last="Pupil", dest="Library"):
    """A typed name on a kiosk that is online, sent the way the firmware sends it."""
    body = {"event_type": event_type, "destination": dest if event_type == "SIGN_OUT" else None,
            "first_name": first, "last_name": last, "entry_method": "MANUAL", "was_offline_queued": False,
            "client_timestamp_utc": datetime.now(timezone.utc).isoformat(), "client_event_id": uuid.uuid4().hex}
    return client.post("/api/v1/kiosk/events", headers=kh(kiosk), json=body)


def test_retention_erases_only_records_past_the_school_period(client, school):
    sid = uuid.UUID(school["id"])
    room_id = uuid.UUID(school["rooms"]["205"])
    now = datetime.now(timezone.utc)

    async def seed(db):
        st = Student(school_id=sid, first_name="Old", last_name="Record", normalized_name="old record")
        db.add(st)
        await db.flush()
        for when in (now - timedelta(days=100), now - timedelta(days=10)):
            db.add(HallPassEvent(school_id=sid, classroom_id=room_id, student_id=st.id, scanned_first_name="Old",
                                 scanned_last_name="Record", event_type=EventType.SIGN_OUT, destination="Library",
                                 occurred_at_utc=when, recorded_at_utc=when))
        await db.commit()

    run_db(client, seed)
    counts = run_db(client, purge_expired)
    assert counts["events"] == 1  # only the 100-day-old record; the 10-day-old one stays

    async def remaining(db):
        return (await db.execute(select(HallPassEvent).where(HallPassEvent.school_id == sid))).scalars().all()

    left = run_db(client, remaining)
    assert len(left) == 1


def test_retention_setting_accepts_only_90_or_180(client, school):
    sid = school["id"]
    r = client.patch(f"/api/v1/schools/{sid}", headers=school["principal"], json={"record_retention_days": 180})
    assert r.status_code == 200 and r.json()["record_retention_days"] == 180
    assert client.patch(f"/api/v1/schools/{sid}", headers=school["principal"],
                        json={"record_retention_days": 45}).status_code == 422


def test_email_domains_are_normalised_and_validated(client, school):
    sid = school["id"]
    r = client.patch(f"/api/v1/schools/{sid}", headers=school["principal"],
                     json={"allowed_email_domains": ["@Lakeview.EDU.ca ", "lakeview.edu.ca"]})
    assert r.status_code == 200 and r.json()["allowed_email_domains"] == ["lakeview.edu.ca"]
    assert client.patch(f"/api/v1/schools/{sid}", headers=school["principal"],
                        json={"allowed_email_domains": ["not a domain"]}).status_code == 422


def test_unpaid_school_kiosks_unavailable_but_emergencies_still_work(client, school, super_headers):
    sid = school["id"]
    k = school["k205"]

    async def lapse(db):
        s = await db.get(School, uuid.UUID(sid))
        s.subscription_lapsed_at = datetime.now(timezone.utc) - timedelta(days=8)
        await db.commit()

    run_db(client, lapse)
    cfg = client.get("/api/v1/kiosk/config", headers=kh(k)).json()
    assert cfg["restricted"] is True and cfg["emergency"] == "NONE"
    r = manual_event(client, k, "SIGN_IN")
    assert r.status_code == 423 and r.json()["detail"] == "kiosk_unavailable"
    assert client.post("/api/v1/kiosk/scan-card", headers={**kh(k), "Content-Type": "image/jpeg"},
                       content=b"x" * 300).status_code == 423
    status = client.get(f"/api/v1/billing/status?school_id={sid}", headers=super_headers).json()
    assert status["state"] == "RESTRICTED" and status["days_left"] == 0

    # A fire emergency keeps kiosks working for sign-in only.
    assert client.post(f"/api/v1/schools/{sid}/emergency?kind=FIRE&active=true",
                       headers=school["teacher"]).status_code == 200
    cfg = client.get("/api/v1/kiosk/config", headers=kh(k)).json()
    assert cfg["emergency"] == "FIRE" and cfg["restricted"] is True
    assert manual_event(client, k, "SIGN_IN").status_code == 200
    out = manual_event(client, k, "SIGN_OUT")
    assert out.status_code == 422 and out.json()["detail"] == "emergency_sign_in_only"

    # Ending the fire returns the restricted school to "unavailable".
    assert client.post(f"/api/v1/schools/{sid}/emergency?kind=FIRE&active=false",
                       headers=school["principal"]).status_code == 200
    assert manual_event(client, k, "SIGN_IN").status_code == 423


def test_new_school_gets_seven_days_before_restriction(client, school, super_headers):
    status = client.get(f"/api/v1/billing/status?school_id={school['id']}", headers=super_headers).json()
    assert status["state"] == "GRACE"
    assert status["days_left"] == 7


def test_teachers_cannot_end_an_emergency(client, school):
    sid = school["id"]
    client.post(f"/api/v1/schools/{sid}/emergency?kind=FIRE&active=true", headers=school["teacher"])
    r = client.post(f"/api/v1/schools/{sid}/emergency?kind=FIRE&active=false", headers=school["teacher"])
    assert r.status_code == 403


def test_classroom_deletion_needs_room_number_and_password(client, school):
    rid = school["rooms"]["205"]
    assert manual_event(client, school["k205"], "SIGN_OUT").status_code == 200  # some history to remove
    url = f"/api/v1/schools/classrooms/{rid}"
    assert client.request("DELETE", url, headers=school["principal"],
                          json={"confirm_room_number": "999", "password": PRINCIPAL_PW}).status_code == 422
    assert client.request("DELETE", url, headers=school["principal"],
                          json={"confirm_room_number": "205", "password": "wrong-password-here"}).status_code == 403
    assert client.request("DELETE", url, headers=school["principal"],
                          json={"confirm_room_number": "205", "password": PRINCIPAL_PW}).status_code == 204

    rooms = client.get(f"/api/v1/schools/{school['id']}/classrooms", headers=school["principal"]).json()
    assert "205" not in [r["room_number"] for r in rooms]
    assert client.get("/api/v1/kiosk/config", headers=kh(school["k205"])).status_code == 401

    async def tombstone(db):
        return (await db.execute(select(SecurityAuditLog).where(SecurityAuditLog.action == "DELETE_CLASSROOM"))).scalars().all()

    rows = run_db(client, tombstone)
    assert any(r.details and r.details.get("room_number") == "205" and r.details.get("events_deleted", 0) >= 1 for r in rows)


def test_school_deletion_needs_name_and_password(client, super_headers):
    org = client.post("/api/v1/organizations", headers=super_headers, json={"name": "Doomed Board"}).json()
    other = client.post(f"/api/v1/organizations/{org['id']}/locations", headers=super_headers, json={"name": "Doomed School Ltd"}).json()
    url = f"/api/v1/locations/{other['id']}"
    assert client.request("DELETE", url, headers=super_headers,
                          json={"confirm_school_name": "Doomed", "password": SUPER_PW}).status_code == 422
    assert client.request("DELETE", url, headers=super_headers,
                          json={"confirm_school_name": "Doomed School Ltd", "password": "nope-nope-nope"}).status_code == 403
    assert client.request("DELETE", url, headers=super_headers,
                          json={"confirm_school_name": "Doomed School Ltd", "password": SUPER_PW}).status_code == 204
    assert other["id"] not in [s["id"] for s in client.get("/api/v1/locations", headers=super_headers).json()]
    log = client.get("/api/v1/admin/activity", headers=super_headers).json()
    assert any(e["action"] == "DELETE_SCHOOL" and e["details"]["school_name"] == "Doomed School Ltd" for e in log)

    async def tombstone(db):
        return (await db.execute(select(SecurityAuditLog).where(SecurityAuditLog.action == "DELETE_SCHOOL"))).scalars().all()

    assert any(r.details and r.details.get("school_name") == "Doomed School Ltd" for r in run_db(client, tombstone))


def test_deleted_kiosk_disappears_and_stops_working(client, school):
    k = pair_kiosk(client, school["principal"], school["rooms"]["112"], f"DELKIOSK{school['n']:03d}")
    devices = client.get("/api/v1/kiosks", headers=school["principal"]).json()
    dev = next(d for d in devices if d["device_uid"] == k["_uid"])
    assert client.delete(f"/api/v1/kiosks/{dev['id']}", headers=school["principal"]).status_code == 204
    assert all(d["id"] != dev["id"] for d in client.get("/api/v1/kiosks", headers=school["principal"]).json())
    assert client.get("/api/v1/kiosk/config", headers=kh(k)).status_code == 401
