"""The emergency roll-call. A student shown as accounted for must really have signed in after the emergency started."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import update

from app.models import HallPassEvent

from .conftest import kh
from .test_policies import manual_event, run_db


def roll(client, school):
    return client.get(f"/api/v1/schools/{school['id']}/roll-call", headers=school["teacher"]).json()


def emergency(client, school, kind, active):
    r = client.post(f"/api/v1/schools/{school['id']}/emergency?kind={kind}&active={str(active).lower()}", headers=school["principal"])
    assert r.status_code == 200


def an_hour_ago(client, last_name):
    """Moves a student's sign-in to earlier today (or just before now, right after midnight)."""
    async def _move(db):
        await db.execute(update(HallPassEvent).where(HallPassEvent.scanned_last_name == last_name)
                         .values(occurred_at_utc=datetime.now(timezone.utc) - timedelta(seconds=30)))
        await db.commit()
    run_db(client, _move)


@pytest.mark.parametrize("kind", ["LOCKDOWN", "FIRE"])
def test_only_sign_ins_after_the_start_count(client, school, kind):
    early, late = "Earlybird", "Latecomer"
    manual_event(client, school["k205"], "SIGN_IN", "Ann", early)
    an_hour_ago(client, early)
    find = lambda: client.get(f"/api/v1/schools/{school['id']}/locate?q=earlybird", headers=school["teacher"]).json()[0]  # noqa: E731
    assert find()["before_emergency"] is False
    emergency(client, school, kind, True)
    assert find()["before_emergency"] is True, "the locator must not call an old location confirmed"
    data = roll(client, school)
    assert data["emergency"] == kind
    assert data["accounted_count"] == 0, "signed in before the emergency: nobody knows where this student is now"
    assert early in [s["last_name"] for s in data["unaccounted"]]
    manual_event(client, school["k112"], "SIGN_IN", "Bob", late)
    data = roll(client, school)
    assert data["accounted_count"] == 1
    room = next(r for r in data["rooms"] if r["room_number"] == "112")
    assert [s["last_name"] for s in room["students"]] == [late]
    emergency(client, school, kind, False)
    assert roll(client, school)["emergency"] == "NONE"


def test_a_second_emergency_starts_a_new_count(client, school):
    emergency(client, school, "LOCKDOWN", True)
    manual_event(client, school["k205"], "SIGN_IN", "Cy", "Twice")
    assert roll(client, school)["accounted_count"] == 1
    an_hour_ago(client, "Twice")
    emergency(client, school, "FIRE", True)
    assert roll(client, school)["accounted_count"] == 0, "after an evacuation everyone has to be counted again"


def test_events_during_a_fire_are_marked(client, school):
    emergency(client, school, "FIRE", True)
    manual_event(client, school["k205"], "SIGN_IN", "Di", "Marked")
    events = client.get(f"/api/v1/schools/{school['id']}/events", headers=school["teacher"]).json()
    assert next(e for e in events if e["scanned_last_name"] == "Marked")["during_lockdown"] is True


def test_sign_outs_from_an_offline_kiosk_are_known_during_a_lockdown(client, school):
    """The kiosk had no Wi-Fi when students left for the washroom. Then a lockdown starts and the kiosk reconnects."""
    k, now = school["k205"], datetime.now(timezone.utc)

    def event(kind, first, at, n):
        return {"event_type": kind, "destination": "Washroom" if kind == "SIGN_OUT" else None, "first_name": first, "last_name": "Offline",
                "entry_method": "MANUAL", "was_offline_queued": True, "client_timestamp_utc": at.isoformat(), "client_event_id": f"off-{school['n']}-{n}"}

    emergency(client, school, "LOCKDOWN", True)
    left = ["Ada", "Ben", "Cleo", "Dev", "Eva", "Finn", "Gus", "Hana", "Ivo", "Jude", "Kai", "Lena", "Milo", "Nora", "Otto", "Pia", "Quin", "Rosa", "Sam", "Tess"]
    queue = [event("SIGN_OUT", name, now - timedelta(seconds=90 - i), i) for i, name in enumerate(left)]
    queue.append(event("SIGN_IN", "Uma", datetime.now(timezone.utc) + timedelta(seconds=1), 20))
    r = client.post("/api/v1/kiosk/events/batch", headers=kh(k), json={"events": queue})
    assert r.status_code == 200 and all(e["accepted"] for e in r.json()), "nothing may wait on the kiosk until the lockdown is over"
    found = client.get(f"/api/v1/schools/{school['id']}/locate?q=cleo", headers=school["teacher"]).json()[0]
    assert (found["state"], found["destination"], found["before_emergency"]) == ("OUT", "Washroom", True)
    data = roll(client, school)
    assert data["accounted_count"] == 1 and data["out_of_room_count"] == 20
    events = client.get(f"/api/v1/schools/{school['id']}/events", headers=school["teacher"]).json()
    marked = {e["scanned_first_name"]: e["during_lockdown"] for e in events}
    assert marked["Uma"] is True and marked["Tess"] is False
    live = manual_event(client, k, "SIGN_OUT", "Fay", "Refused")
    assert live.status_code == 422 and live.json()["detail"] == "emergency_sign_in_only"
