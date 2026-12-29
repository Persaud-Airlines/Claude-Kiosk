"""Google sign-in for school staff. Google's servers are replaced by fakes; the rest of the flow is real."""
from __future__ import annotations

from urllib.parse import parse_qs, urlparse

import pyotp
import pytest

from app.core.config import get_settings
from app.services import google_oauth



@pytest.fixture
def google(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "google_client_id", "test-client.apps.googleusercontent.com")
    monkeypatch.setattr(s, "google_client_secret", "test-secret")
    import uuid

    state = {"email": None, "sub": f"google-{uuid.uuid4().hex}", "email_verified": True}

    async def fake_exchange(code, verifier):
        assert code == "auth-code"
        assert verifier  # PKCE verifier must be sent
        return {"id_token": "fake-id-token"}

    def fake_verify(id_token, nonce):
        return {"iss": "https://accounts.google.com", "aud": s.google_client_id, "nonce": nonce,
                "sub": state["sub"], "email": state["email"], "email_verified": state["email_verified"]}

    monkeypatch.setattr(google_oauth, "exchange_code", fake_exchange)
    monkeypatch.setattr(google_oauth, "verify_id_token", fake_verify)
    return state


def start(client, next_path="/app/"):
    r = client.get(f"/api/v1/auth/google/start?next={next_path}", follow_redirects=False)
    assert r.status_code == 302
    location = urlparse(r.headers["location"])
    assert location.netloc == "accounts.google.com"
    q = parse_qs(location.query)
    assert q["code_challenge_method"] == ["S256"] and q["response_type"] == ["code"]
    return q["state"][0]


def setup_staff(client, school, domains=("school.test",)):
    r = client.patch(f"/api/v1/schools/{school['id']}", headers=school["principal"],
                     json={"allowed_email_domains": list(domains)})
    assert r.status_code == 200


def test_google_sign_in_issues_a_session_for_a_provisioned_teacher(client, school, google):
    setup_staff(client, school)
    google["email"] = f"teacher{school['n']}@school.test"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/app/"
    assert "dt_refresh" in r.headers.get("set-cookie", "")
    refreshed = client.post("/api/v1/auth/refresh")
    assert refreshed.status_code == 200 and refreshed.json()["user"]["role"] == "TEACHER"


def test_unknown_email_is_refused(client, school, google):
    setup_staff(client, school)
    google["email"] = "stranger@school.test"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert "error=google_account_not_registered" in r.headers["location"]


def test_email_from_another_domain_is_refused(client, school, google):
    setup_staff(client, school, domains=("school.test",))
    # A staff member provisioned with a personal address: Google sign-in must not accept it.
    r = client.post("/api/v1/users", headers=school["principal"], json={
        "email": f"visitor{school['n']}@gmail.com", "full_name": "Visitor Person", "role": "TEACHER",
        "password": "Visitor-Pass-123!"})
    assert r.status_code == 201, r.text
    google["email"] = f"visitor{school['n']}@gmail.com"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert "error=google_domain_not_allowed" in r.headers["location"]


def test_school_without_domains_cannot_use_google(client, school, google):
    google["email"] = f"teacher{school['n']}@school.test"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert "error=google_domain_not_allowed" in r.headers["location"]


def test_state_mismatch_is_refused(client, school, google):
    setup_staff(client, school)
    google["email"] = f"teacher{school['n']}@school.test"
    start(client)
    r = client.get("/api/v1/auth/google/callback?code=auth-code&state=forged", follow_redirects=False)
    assert "error=google_state_mismatch" in r.headers["location"]


def test_callback_without_start_cookie_is_refused(client, school, google):
    r = client.get("/api/v1/auth/google/callback?code=auth-code&state=whatever", follow_redirects=False)
    assert "error=google_session_expired" in r.headers["location"]


def test_platform_operator_cannot_use_google(client, super_headers, google):
    google["email"] = "root@test.local"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert "error=use_password_login" in r.headers["location"]


def test_google_sign_in_with_authenticator_app_still_requires_the_code(client, school, google):
    setup_staff(client, school)
    teacher = school["teacher"]
    secret = client.post("/api/v1/auth/mfa/enroll", headers=teacher).json()["secret"]
    assert client.post("/api/v1/auth/mfa/confirm", headers=teacher, json={"code": pyotp.TOTP(secret).now()}).status_code == 204
    google["email"] = f"teacher{school['n']}@school.test"
    state = start(client)
    r = client.get(f"/api/v1/auth/google/callback?code=auth-code&state={state}", follow_redirects=False)
    assert r.headers["location"] == "/app/login?mfa=1"
    assert "dt_refresh" not in r.headers.get("set-cookie", "")
    done = client.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(secret).now()})
    assert done.status_code == 200 and done.json()["access_token"]


def test_google_sign_in_disabled_without_configuration(client, school, monkeypatch):
    monkeypatch.setattr(get_settings(), "google_client_id", None)
    r = client.get("/api/v1/auth/google/start", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/app/login?error=google_not_configured"
    assert client.get("/api/v1/auth/providers").json() == {"password": True, "google": False}  # so the button is hidden
