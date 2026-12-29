"""Test fixtures: isolated SQLite DB per test session, real migrations, TestClient with lifespan."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

_tmp = tempfile.mkdtemp(prefix="detechtive-test-")
# A stand-in for the built portal, so routing can be tested without running the frontend build first.
_dist = Path(_tmp) / "dist"
(_dist / "assets").mkdir(parents=True)
(_dist / "index.html").write_text('<!doctype html><html><body><div id="root"></div></body></html>', encoding="utf-8")
(_dist / "assets" / "app.js").write_text("console.log('portal')", encoding="utf-8")
os.environ.update(
    {
        "ENVIRONMENT": "test",
        "USE_SQLITE": "true",
        "SQLITE_PATH": os.path.join(_tmp, "test.db"),
        "BOOTSTRAP_SUPERSUDO_EMAIL": "root@test.local",
        "BOOTSTRAP_SUPERSUDO_PASSWORD": "Sup3r-Secret-Pass!",
        "STRIPE_WEBHOOK_SECRET": "whsec_test_secret",
        "FRONTEND_BASE_URL": "http://portal.test",
        "SERVE_FRONTEND_DIST": str(_dist),
        "STRIPE_SECRET_KEY": "",
        "GOOGLE_CLIENT_ID": "",
        "GOOGLE_CLIENT_SECRET": "",
        "RATE_LIMIT_AUTH_PER_MINUTE": "1000",
        "ALEMBIC_SKIP_LOGGING": "1",
        "OCR_ENGINE": "tesseract",
    }
)

# Run the suite against PostgreSQL with: TEST_DATABASE_URL=postgresql+asyncpg://... pytest
if os.environ.get("TEST_DATABASE_URL"):
    os.environ.update({"USE_SQLITE": "false", "DATABASE_URL": os.environ["TEST_DATABASE_URL"]})

from fastapi.testclient import TestClient  # noqa: E402

from argon2 import PasswordHasher  # noqa: E402

from app.core import security  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.main import create_app  # noqa: E402

# The real password hasher is slow on purpose. Tests create hundreds of accounts, so they use a light one;
# test_production_password_hashing_is_strong checks the real one.
PRODUCTION_HASHER = security._hasher
security._hasher = PasswordHasher(time_cost=1, memory_cost=64, parallelism=1)

SUPER = ("root@test.local", "Sup3r-Secret-Pass!")
PRINCIPAL_PW = "Principal-Pass-123!"
ORG_PW = "Organization-Pass-123!"
TEACHER_PW = "Teacher-Pass-123!"


@pytest.fixture(scope="session")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


@pytest.fixture(autouse=True)
def _reset_limits():
    limiter.reset()
    yield


@pytest.fixture(autouse=True)
def _never_contact_stripe(monkeypatch):
    """A test that forgets to replace a Stripe call must fail, not reach the real service."""
    from app.services import stripe_gateway

    async def refuse(path, *a, **k):
        raise AssertionError(f"a test tried to call the real Stripe API: {path}")

    monkeypatch.setattr(stripe_gateway, "_call", refuse)


def login(client, email, password) -> dict:
    r = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def accept_link(client, link: dict, password: str) -> None:
    """What a person does with their one-time link: open it, choose a password."""
    assert link["url"].startswith("http://portal.test/app/set-password#token="), link
    token = link["url"].split("#token=", 1)[1]
    assert client.post("/api/v1/auth/set-password/check", json={"token": token}).status_code == 200
    r = client.post("/api/v1/auth/set-password", json={"token": token, "new_password": password})
    assert r.status_code == 204, r.text


@pytest.fixture(scope="session")
def super_headers(client):
    return login(client, *SUPER)


_counter = {"n": 0}


@pytest.fixture
def school(client, super_headers):
    """A fresh school with principal, teacher, two classrooms and a paired kiosk in Room 205."""
    _counter["n"] += 1
    n = _counter["n"]
    r = client.post("/api/v1/organizations", headers=super_headers, json={"name": f"District Board {n}"})
    assert r.status_code == 201, r.text
    org_id = r.json()["id"]
    r = client.post(
        f"/api/v1/organizations/{org_id}/locations",
        headers=super_headers,
        json={
            "name": f"Lakeview Secondary {n}",
            "timezone": "America/Toronto",
            "principal_email": f"principal{n}@school.test",
            "principal_name": "Pat Principal",
        },
    )
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    accept_link(client, r.json()["password_link"], PRINCIPAL_PW)
    ph = login(client, f"principal{n}@school.test", PRINCIPAL_PW)
    r = client.post("/api/v1/users", headers=ph, json={"email": f"teacher{n}@school.test", "full_name": "Terry Teacher",
                                                       "role": "TEACHER", "password": TEACHER_PW})
    assert r.status_code == 201, r.text
    th = login(client, f"teacher{n}@school.test", TEACHER_PW)
    rooms = {}
    for num, name in (("205", "Homeroom 205"), ("112", "Science Lab")):
        r = client.post(f"/api/v1/schools/{sid}/classrooms", headers=ph, json={"room_number": num, "room_name": name})
        assert r.status_code == 201, r.text
        rooms[num] = r.json()["id"]
    kiosk205 = pair_kiosk(client, ph, rooms["205"], f"TESTUID{n:04d}A205")
    kiosk112 = pair_kiosk(client, ph, rooms["112"], f"TESTUID{n:04d}B112")
    return {"id": sid, "org_id": org_id, "name": f"Lakeview Secondary {n}", "principal": ph, "teacher": th, "rooms": rooms,
            "k205": kiosk205, "k112": kiosk112, "n": n}


@pytest.fixture
def org_admin(client, school, super_headers):
    """An administrator of the organization that owns `school`."""
    r = client.post(f"/api/v1/organizations/{school['org_id']}/admins", headers=super_headers,
                    json={"full_name": "Olive Organizer", "email": f"org{school['n']}@board.test"})
    assert r.status_code == 201, r.text
    accept_link(client, r.json()["password_link"], ORG_PW)
    return login(client, f"org{school['n']}@board.test", ORG_PW)


COMMANDS = ["RESTART", "IDENTIFY", "FACTORY_RESET"]


def beat(client, kiosk, **extra):
    """A heartbeat from firmware 1.1.0. Returns the raw response."""
    body = {"firmware_version": "1.1.0", "wifi_rssi": -60, "offline_queue_depth": 0, "uptime_seconds": 100,
            "reset_reason": "power on", "camera_connected": True, "capabilities": COMMANDS, **extra}
    return client.post("/api/v1/kiosk/heartbeat", headers=kh(kiosk), json=body)


def pair_kiosk(client, admin_headers, classroom_id, uid, serial=None, name=None, school_id=None) -> dict:
    r = client.post("/api/v1/kiosk/pair/init", json={"device_uid": uid, "firmware_version": "1.0.0", "serial_number": serial})
    assert r.status_code == 200, r.text
    init = r.json()
    secret = {"X-Pairing-Secret": init["pairing_secret"]}
    assert client.get(f"/api/v1/kiosk/pair/status/{uid}", headers=secret).json()["status"] == "pending"
    r = client.post("/api/v1/kiosks/claim", headers=admin_headers,
                    json={"pairing_code": init["pairing_code"].replace("-", "").lower(), "classroom_id": classroom_id,
                          "name": name, "school_id": school_id})
    assert r.status_code == 200, r.text
    device_id = r.json()["id"]
    r = client.get(f"/api/v1/kiosk/pair/status/{uid}", headers=secret)
    body = r.json()
    assert body["status"] == "paired", body
    return {"X-Device-Token": body["device_api_token"], "X-Device-UID": uid, "_uid": uid, "_id": device_id, "_body": body}


def kh(k: dict) -> dict:
    return {k2: v for k2, v in k.items() if not k2.startswith("_")}
