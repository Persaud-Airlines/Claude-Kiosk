"""A whole school sits behind one public internet address. That must not lock anyone out, least of all in an emergency."""
from __future__ import annotations

from app.core.config import get_settings

from .conftest import TEACHER_PW, login


def test_a_whole_staff_room_can_sign_in_at_once(client, school, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 20)  # the production value
    emails = [f"t{i}-{school['n']}@school.test" for i in range(45)]
    for e in emails:
        r = client.post("/api/v1/users", headers=school["principal"],
                        json={"email": e, "full_name": "T", "role": "TEACHER", "password": TEACHER_PW})
        assert r.status_code == 201
    for e in emails:
        login(client, e, TEACHER_PW)


def test_open_portals_do_not_sign_each_other_out(client, school):
    cookies = []
    for i in range(3):
        login(client, f"principal{school['n']}@school.test", "Principal-Pass-123!")
        cookies.append(client.cookies.get("dt_refresh"))
    codes = [client.post("/api/v1/auth/refresh", cookies={"dt_refresh": c}).status_code for c in cookies * 30]
    assert set(codes) == {200}


def test_twenty_kiosks_can_be_set_up_at_the_same_time(client, school):
    started = []
    for i in range(20):
        r = client.post("/api/v1/kiosk/pair/init", json={"device_uid": f"BULK{school['n']:04d}{i:04d}"})
        assert r.status_code == 200, r.text
        started.append((f"BULK{school['n']:04d}{i:04d}", r.json()["pairing_secret"]))
    for _ in range(10):
        for uid, secret in started:
            assert client.get(f"/api/v1/kiosk/pair/status/{uid}", headers={"X-Pairing-Secret": secret}).json()["status"] == "pending"


def test_guessing_is_still_limited(client, school, monkeypatch):
    monkeypatch.setattr(get_settings(), "rate_limit_auth_per_minute", 20)
    monkeypatch.setattr(get_settings(), "login_max_attempts", 1000)  # look at the rate limit, not the lockout
    codes = [client.post("/api/v1/auth/login", json={"email": f"teacher{school['n']}@school.test", "password": "wrong"}).status_code
             for _ in range(25)]
    assert codes.count(401) <= 20 and codes[-5:] == [429] * 5


def test_two_factor_codes_cannot_be_guessed(client, school):
    import pyotp

    h = school["teacher"]
    secret = client.post("/api/v1/auth/mfa/enroll", headers=h).json()["secret"]
    client.post("/api/v1/auth/mfa/confirm", headers=h, json={"code": pyotp.TOTP(secret).now()})
    token = client.post("/api/v1/auth/login", json={"email": f"teacher{school['n']}@school.test", "password": TEACHER_PW}).json()["mfa_token"]
    codes = [client.post("/api/v1/auth/mfa/verify", json={"mfa_token": token, "code": "000000"}).status_code for _ in range(12)]
    assert codes[:10] == [401] * 10 and codes[10:] == [429, 429]
