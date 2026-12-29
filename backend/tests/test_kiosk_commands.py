"""Remote commands, names, serial numbers, and what happens when a kiosk is reset, removed or paired again."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import CommandStatus, KioskCommand, KioskDevice

from .conftest import beat, kh, pair_kiosk
from .test_policies import manual_event, run_db


def send(client, headers, kiosk, command):
    return client.post(f"/api/v1/kiosks/{kiosk['_id']}/commands", headers=headers, json={"command": command})


def ack(client, kiosk, command_id, ok=True, message=None):
    return client.post(f"/api/v1/kiosk/commands/{command_id}/ack", headers=kh(kiosk), json={"succeeded": ok, "message": message})


def view(client, headers, kiosk):
    return client.get(f"/api/v1/kiosks/{kiosk['_id']}", headers=headers).json()


def age_command(client, command_id, minutes):
    async def _age(db):
        c = await db.get(KioskCommand, uuid.UUID(command_id))
        c.expires_at = datetime.now(timezone.utc) - timedelta(minutes=minutes)
        await db.commit()
    run_db(client, _age)


def test_restart_is_offered_until_confirmed_and_runs_once(client, school):
    k, p = school["k205"], school["principal"]
    assert beat(client, k).json()["command"] is None
    cmd = send(client, p, k, "RESTART").json()
    assert cmd["status"] == "PENDING" and cmd["requested_by"] == "School"
    assert send(client, p, k, "RESTART").json()["id"] == cmd["id"]  # pressing twice is one command
    first = beat(client, k, uptime_seconds=200).json()["command"]
    assert first == {"id": cmd["id"], "type": "RESTART"}
    assert view(client, p, k)["active_command"]["status"] == "DELIVERED"
    # The kiosk restarts. Its next check-in still sees the command, recognises it, and confirms instead of restarting again.
    assert beat(client, k, uptime_seconds=5, reset_reason="software").json()["command"]["id"] == cmd["id"]
    assert ack(client, k, cmd["id"], message="Restarted").status_code == 200
    assert ack(client, k, cmd["id"]).status_code == 200  # a repeated confirmation is harmless
    assert beat(client, k, uptime_seconds=35).json()["command"] is None
    assert view(client, p, k)["active_command"] is None
    history = client.get(f"/api/v1/kiosks/{k['_id']}/commands", headers=p).json()
    assert [(c["status"], c["result_message"]) for c in history] == [("SUCCEEDED", "Restarted")]
    actions = [e["action"] for e in client.get(f"/api/v1/kiosks/{k['_id']}/log", headers=p).json()]
    assert {"KIOSK_COMMAND", "KIOSK_COMMAND_DONE", "KIOSK_RESTARTED", "PAIR_KIOSK"} <= set(actions)


def test_nothing_is_sent_or_delivered_during_an_emergency(client, school, super_headers, org_admin):
    k, p, sid = school["k205"], school["principal"], school["id"]
    beat(client, k)
    waiting = send(client, p, k, "RESTART").json()
    for kind in ("LOCKDOWN", "FIRE"):
        client.post(f"/api/v1/schools/{sid}/emergency?kind={kind}&active=true", headers=school["teacher"])
        assert beat(client, k).json()["command"] is None, "a kiosk must keep taking sign-ins during an emergency"
        for headers in (p, org_admin, super_headers):
            for command in ("RESTART", "IDENTIFY", "FACTORY_RESET"):
                r = send(client, headers, k, command)
                assert r.status_code == 409 and "emergency" in r.json()["detail"]
            assert client.post(f"/api/v1/locations/{sid}/restart-kiosks", headers=headers).status_code == 409
        client.post(f"/api/v1/schools/{sid}/emergency?kind={kind}&active=false", headers=p)
    assert beat(client, k).json()["command"]["id"] == waiting["id"]


def test_an_old_restart_never_fires_late(client, school):
    k, p = school["k205"], school["principal"]
    beat(client, k)
    cmd = send(client, p, k, "RESTART").json()
    age_command(client, cmd["id"], 1)
    assert beat(client, k).json()["command"] is None
    last = client.get(f"/api/v1/kiosks/{k['_id']}/commands", headers=p).json()[0]
    assert last["status"] == "EXPIRED" and "did not connect" in last["result_message"]


def test_a_waiting_command_can_be_cancelled_but_not_a_delivered_one(client, school):
    k, p = school["k205"], school["principal"]
    beat(client, k)
    cmd = send(client, p, k, "RESTART").json()
    url = f"/api/v1/kiosks/{k['_id']}/commands/{cmd['id']}"
    assert client.delete(url, headers=p).json()["status"] == "CANCELLED"
    assert beat(client, k).json()["command"] is None
    cmd = send(client, p, k, "RESTART").json()
    beat(client, k)
    assert client.delete(f"/api/v1/kiosks/{k['_id']}/commands/{cmd['id']}", headers=p).status_code == 409


def test_who_may_send_commands(client, school, super_headers, org_admin):
    k = school["k205"]
    beat(client, k)
    assert send(client, school["teacher"], k, "RESTART").status_code == 403
    assert send(client, {}, k, "RESTART").status_code == 401
    for headers, label in ((org_admin, "Organization"), (super_headers, "EduSafe support")):
        cmd = send(client, headers, k, "IDENTIFY").json()
        assert cmd["requested_by"] == label
        beat(client, k)
        ack(client, k, cmd["id"])
    # The school can see that someone from outside did something to its kiosk.
    actors = [e["actor"] for e in client.get("/api/v1/audit-logs?action=KIOSK_COMMAND", headers=school["principal"]).json()]
    assert "EduSafe support" in actors and "Olive Organizer (organization)" in actors
    assert send(client, super_headers, k, "FORMAT_DISK").status_code == 422


def test_a_kiosk_cannot_confirm_another_kiosks_command(client, school):
    beat(client, school["k205"])
    cmd = send(client, school["principal"], school["k205"], "FACTORY_RESET").json()
    assert ack(client, school["k112"], cmd["id"]).status_code == 404
    assert client.get("/api/v1/kiosk/config", headers=kh(school["k205"])).status_code == 200


def test_factory_reset_then_pairing_again_keeps_name_and_history(client, school):
    p, rooms, n = school["principal"], school["rooms"], school["n"]
    serial = f"EDU-RESET{n:05d}"
    k = pair_kiosk(client, p, rooms["112"], f"RESETME{n:04d}", serial=serial, name="Science door")
    beat(client, k, serial_number=serial)
    assert manual_event(client, k, "SIGN_OUT", "Reset", "Witness").status_code == 200
    cmd = send(client, p, k, "FACTORY_RESET").json()
    assert send(client, p, k, "RESTART").status_code == 409
    assert beat(client, k).json()["command"]["type"] == "FACTORY_RESET"
    assert client.get("/api/v1/kiosk/config", headers=kh(k)).status_code == 200, "access lasts until the kiosk confirms"
    assert ack(client, k, cmd["id"], message="Erased").status_code == 200
    r = client.get("/api/v1/kiosk/config", headers=kh(k))
    assert r.status_code == 401 and r.json()["detail"] == "device_revoked"
    detail = client.get(f"/api/v1/locations/{school['id']}", headers=p).json()
    waiting = [d for d in detail["unassigned_kiosks"] if d["serial_number"] == serial]
    assert len(waiting) == 1 and waiting[0]["name"] == "Science door" and waiting[0]["pairing_status"] == "unpaired"

    # Same unit, new identity: one record, same name, same history.
    again = pair_kiosk(client, p, rooms["205"], f"RESETME{n:04d}NEW", serial=serial)
    mine = [d for d in client.get(f"/api/v1/kiosks?q={serial.lower()}", headers=p).json()]
    assert len(mine) == 1 and mine[0]["name"] == "Science door" and mine[0]["id"] == again["_id"] and mine[0]["room_number"] == "205"
    log = [e["action"] for e in client.get(f"/api/v1/kiosks/{again['_id']}/log", headers=p).json()]
    assert "KIOSK_COMMAND_DONE" in log
    history = client.get(f"/api/v1/kiosks/{again['_id']}/commands", headers=p).json()
    assert [c["command"] for c in history] == ["FACTORY_RESET"]
    events = client.get(f"/api/v1/schools/{school['id']}/events", headers=p).json()
    assert any(e["scanned_last_name"] == "Witness" for e in events), "sign-in history is untouched"


def test_a_serial_number_never_affects_another_school(client, school, super_headers):
    """Serial numbers are reported by the device, so a fake one must not be able to unpair someone else's kiosk."""
    serial = f"EDU-SPOOF{school['n']:05d}"
    victim = pair_kiosk(client, school["principal"], school["rooms"]["112"], f"VICTIM{school['n']:04d}", serial=serial, name="Real one")
    org = client.post("/api/v1/organizations", headers=super_headers, json={"name": f"Attacker {uuid.uuid4().hex[:6]}"}).json()
    other = client.post(f"/api/v1/organizations/{org['id']}/locations", headers=super_headers, json={"name": "Elsewhere"}).json()
    init = client.post("/api/v1/kiosk/pair/init", json={"device_uid": f"FAKE{school['n']:06d}", "serial_number": serial}).json()
    r = client.post("/api/v1/kiosks/claim", headers=super_headers,
                    json={"pairing_code": init["pairing_code"], "new_room_number": "1", "school_id": other["id"]})
    assert r.status_code == 200
    assert client.get("/api/v1/kiosk/config", headers=kh(victim)).status_code == 200
    assert view(client, school["principal"], victim)["name"] == "Real one"


def test_older_firmware(client, school):
    """Firmware before 1.1.0 ignores commands, but erases itself when its access is withdrawn."""
    k, p = school["k205"], school["principal"]
    client.post("/api/v1/kiosk/heartbeat", headers=kh(k), json={"firmware_version": "1.0.0", "offline_queue_depth": 0})
    r = send(client, p, k, "RESTART")
    assert r.status_code == 409 and "1.1.0" in r.json()["detail"]
    r = send(client, p, k, "FACTORY_RESET")
    assert r.status_code == 201 and r.json()["status"] == "SUCCEEDED"
    assert client.get("/api/v1/kiosk/config", headers=kh(k)).status_code == 401


def test_name_room_and_search(client, school, org_admin, super_headers):
    k, p = school["k205"], school["principal"]
    beat(client, k, serial_number=f"EDU-SEARCH{school['n']:04d}")
    r = client.patch(f"/api/v1/kiosks/{k['_id']}", headers=p, json={"name": "  Main entrance "})
    assert r.json()["name"] == "Main entrance" and r.json()["room_number"] == "205"
    assert beat(client, k).json()["device_name"] == "Main entrance"
    r = client.patch(f"/api/v1/kiosks/{k['_id']}", headers=org_admin, json={"classroom_id": school["rooms"]["112"]})
    assert r.json()["room_number"] == "112" and r.json()["name"] == "Main entrance"
    for q in ("main ENTR", f"search{school['n']:04d}", k["_uid"], school["name"].lower()):
        assert k["_id"] in [d["id"] for d in client.get("/api/v1/kiosks", headers=super_headers, params={"q": q}).json()], q
    assert client.get("/api/v1/kiosks", headers=super_headers, params={"q": "100%_nothing"}).json() == []
    online = client.get("/api/v1/kiosks?state=online", headers=p).json()
    assert k["_id"] in [d["id"] for d in online]
    assert client.patch(f"/api/v1/kiosks/{k['_id']}", headers=p, json={"name": ""}).json()["name"] is None
    assert client.patch(f"/api/v1/kiosks/{k['_id']}", headers=school["teacher"], json={"name": "x"}).status_code == 403


def test_removed_kiosk_is_gone_at_once_and_its_past_stays_attributed(client, school):
    k, p = school["k112"], school["principal"]
    client.patch(f"/api/v1/kiosks/{k['_id']}", headers=p, json={"name": "Lab kiosk"})
    client.post("/api/v1/kiosk/verify-pin", headers=kh(k), json={"pin": "0000"})
    assert client.delete(f"/api/v1/kiosks/{k['_id']}", headers=p).status_code == 204
    assert client.get("/api/v1/kiosk/config", headers=kh(k)).json()["detail"] == "device_revoked"
    assert k["_uid"] not in client.get(f"/api/v1/locations/{school['id']}", headers=p).text
    failed_pin = client.get("/api/v1/audit-logs?action=KIOSK_PIN_FAILED", headers=p).json()[0]
    assert failed_pin["actor"] == "Kiosk Lab kiosk (removed)"


def test_restart_every_kiosk_of_a_location(client, school, org_admin):
    beat(client, school["k205"])
    client.post("/api/v1/kiosk/heartbeat", headers=kh(school["k112"]), json={"firmware_version": "1.0.0"})  # too old
    r = client.post(f"/api/v1/locations/{school['id']}/restart-kiosks", headers=org_admin)
    assert r.json() == {"queued": 1, "skipped": 1}


def test_connection_losses_are_logged(client, school):
    k = school["k205"]
    beat(client, k)

    async def _age(db):
        d = (await db.execute(select(KioskDevice).where(KioskDevice.device_uid == k["_uid"]))).scalar_one()
        d.last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=42)
        await db.commit()
    run_db(client, _age)
    beat(client, k, uptime_seconds=9000)
    log = client.get(f"/api/v1/kiosks/{k['_id']}/log", headers=school["principal"]).json()
    assert any(e["action"] == "KIOSK_RECONNECTED" and e["details"]["offline_minutes"] == 42 for e in log)


def test_only_an_explicit_revocation_tells_a_kiosk_to_erase_itself(client, school):
    """The kiosk wipes itself when it reads 'device_revoked', so no other refusal may use those words."""
    k = kh(school["k205"])
    assert client.get("/api/v1/kiosk/config").json()["detail"] != "device_revoked"
    r = client.get("/api/v1/kiosk/config", headers={**k, "X-Device-UID": "SOMEONE-ELSE"})
    assert r.status_code == 401 and r.json()["detail"] != "device_revoked"
    # A server that has lost its data does not know any kiosk. It must not wipe them all.
    r = client.get("/api/v1/kiosk/config", headers={**k, "X-Device-Token": "dtk_unknown"})
    assert r.status_code == 401 and r.json()["detail"] == "device_unknown"


def test_kiosks_survive_a_lost_or_restored_database(client, school):
    """The kiosk's record is gone, but nobody removed it: it waits, and works again when the record is back."""
    k = school["k205"]

    async def _set_token(db, value):
        d = (await db.execute(select(KioskDevice).where(KioskDevice.device_uid == k["_uid"]))).scalar_one()
        old, d.api_token_hash = d.api_token_hash, value
        await db.commit()
        return old
    saved = run_db(client, lambda db: _set_token(db, None))
    assert client.get("/api/v1/kiosk/config", headers=kh(k)).json()["detail"] == "device_unknown"
    run_db(client, lambda db: _set_token(db, saved))
    assert beat(client, k).status_code == 200


def test_every_way_of_ending_access_tells_the_kiosk(client, school, super_headers):
    from .conftest import PRINCIPAL_PW, SUPER

    p, said = school["principal"], {}
    detail = lambda kiosk: client.get("/api/v1/kiosk/config", headers=kh(kiosk)).json().get("detail")  # noqa: E731
    a = pair_kiosk(client, p, school["rooms"]["112"], f"WAYS{school['n']:04d}A")
    client.post(f"/api/v1/kiosks/{a['_id']}/revoke", headers=p)
    said["revoked"] = detail(a)
    client.delete(f"/api/v1/kiosks/{school['k112']['_id']}", headers=p)
    said["removed"] = detail(school["k112"])
    client.request("DELETE", f"/api/v1/schools/classrooms/{school['rooms']['205']}", headers=p,
                   json={"confirm_room_number": "205", "password": PRINCIPAL_PW})
    said["room deleted"] = detail(school["k205"])
    b = pair_kiosk(client, p, school["rooms"]["112"], f"WAYS{school['n']:04d}B")
    client.request("DELETE", f"/api/v1/locations/{school['id']}", headers=super_headers,
                   json={"confirm_school_name": school["name"], "password": SUPER[1]})
    said["school deleted"] = detail(b)
    assert set(said.values()) == {"device_revoked"}, said


def test_command_statuses_are_stored_as_text(client, school):
    beat(client, school["k205"])
    cmd = send(client, school["principal"], school["k205"], "RESTART").json()

    async def _read(db):
        return (await db.get(KioskCommand, uuid.UUID(cmd["id"]))).status
    assert run_db(client, _read) == CommandStatus.PENDING
