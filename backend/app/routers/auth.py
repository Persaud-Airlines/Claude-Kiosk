"""Staff authentication: Argon2id passwords, JWT access + rotating refresh cookie, TOTP MFA, lockout."""
from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import timedelta

import httpx
import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..core.audit import audit
from ..core.config import get_settings
from ..core.database import get_db
from ..core.deps import get_current_user
from ..core.rate_limit import ADDRESS_CEILING, enforce, enforce_each
from ..core.security import (
    as_utc,
    create_token,
    decode_token,
    hash_password,
    new_totp_secret,
    password_needs_rehash,
    totp_uri,
    utcnow,
    validate_password_strength,
    verify_password,
    verify_totp,
)
from ..models import OrganizationBoard, Role, School, User
from ..services import google_oauth
from ..schemas import (
    LoginRequest,
    MfaConfirm,
    MfaEnrollResponse,
    MfaVerifyRequest,
    PasswordChange,
    SetPassword,
    SetPasswordCheck,
    SetPasswordInfo,
    TokenResponse,
    UserOut,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
REFRESH_COOKIE = "dt_refresh"
MFA_COOKIE = "dt_mfa"  # pending second factor after Google sign-in (httpOnly, 5 minutes)
OAUTH_COOKIE = "dt_oauth"  # PKCE verifier + state for the Google sign-in in progress (httpOnly, 10 minutes)
SAFE_NEXT = ("/app/", "/app")
# Pre-computed dummy hash: equalizes timing for unknown e-mails (prevents user enumeration)
_DUMMY_HASH = hash_password("dummy-password-for-timing-equalization!")


def _set_refresh_cookie(response: Response, user: User) -> None:
    s = get_settings()
    token = create_token(
        str(user.id), "refresh", timedelta(hours=s.refresh_token_hours), {"ver": user.token_version}
    )
    response.set_cookie(
        REFRESH_COOKIE,
        token,
        max_age=s.refresh_token_hours * 3600,
        httponly=True,
        secure=s.secure_cookies,
        samesite="strict",
        path="/api/v1/auth",
    )


def _issue(user: User, response: Response) -> TokenResponse:
    s = get_settings()
    access = create_token(
        str(user.id),
        "access",
        timedelta(minutes=s.access_token_minutes),
        {"ver": user.token_version, "role": user.role.value, "sid": str(user.school_id) if user.school_id else None},
    )
    _set_refresh_cookie(response, user)
    return TokenResponse(
        access_token=access, expires_in=s.access_token_minutes * 60, user=UserOut.model_validate(user)
    )


@router.post("/login", response_model=TokenResponse)
async def login(body: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    s = get_settings()
    email = body.email.lower().strip()
    enforce_each(request, "auth", s.rate_limit_auth_per_minute, email)
    user = (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
    now = utcnow()
    generic = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    if user is None:
        verify_password(body.password, _DUMMY_HASH)
        await audit(db, "LOGIN_FAILED", request=request, target=f"email:{email}", commit=True)
        raise generic
    if user.locked_until and as_utc(user.locked_until) > now:
        await audit(db, "LOGIN_LOCKED", request=request, actor_user_id=user.id, school_id=user.school_id, commit=True)
        raise HTTPException(status.HTTP_423_LOCKED, "Account temporarily locked after repeated failures")
    if not verify_password(body.password, user.password_hash) or not user.is_active:
        user.failed_login_count += 1
        if user.failed_login_count >= s.login_max_attempts:
            user.locked_until = now + timedelta(minutes=s.login_lockout_minutes)
            user.failed_login_count = 0
        await audit(db, "LOGIN_FAILED", request=request, actor_user_id=user.id, school_id=user.school_id)
        await db.commit()
        raise generic

    user.failed_login_count = 0
    user.locked_until = None
    if password_needs_rehash(user.password_hash):
        user.password_hash = hash_password(body.password)

    if user.mfa_enabled and user.mfa_secret:
        await db.commit()
        mfa_token = create_token(str(user.id), "mfa", timedelta(minutes=s.mfa_token_minutes), {"ver": user.token_version})
        return TokenResponse(mfa_required=True, mfa_token=mfa_token)

    user.last_login_at = now
    await audit(db, "LOGIN_SUCCESS", request=request, actor_user_id=user.id, school_id=user.school_id)
    await db.commit()
    return _issue(user, response)


@router.post("/mfa/verify", response_model=TokenResponse)
async def mfa_verify(body: MfaVerifyRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    mfa_token = body.mfa_token or request.cookies.get(MFA_COOKIE)
    if not mfa_token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA session expired; sign in again")
    try:
        payload = decode_token(mfa_token, "mfa")
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA session expired; sign in again")
    # Per account, wherever the attempts come from: six digits must not be guessable by spreading the guesses out.
    enforce_each(request, "mfa", 10, payload["sub"])
    if user is None or not user.is_active or payload.get("ver") != user.token_version or not user.mfa_secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "MFA session invalid")
    if not verify_totp(user.mfa_secret, body.code):
        await audit(db, "MFA_FAILED", request=request, actor_user_id=user.id, school_id=user.school_id, commit=True)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid authentication code")
    user.last_login_at = utcnow()
    await audit(db, "LOGIN_SUCCESS", request=request, actor_user_id=user.id, school_id=user.school_id, details={"mfa": True})
    await db.commit()
    response.delete_cookie(MFA_COOKIE, path="/api/v1/auth")
    return _issue(user, response)


@router.post("/refresh", response_model=TokenResponse)
async def refresh(
    request: Request,
    response: Response,
    dt_refresh: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    if not dt_refresh:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "No session")
    enforce_each(request, "auth-refresh", 60, hashlib.sha256(dt_refresh.encode()).hexdigest())
    try:
        payload = decode_token(dt_refresh, "refresh")
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session expired")
    if user is None or not user.is_active or payload.get("ver") != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session revoked")
    return _issue(user, response)


@router.post("/logout", status_code=204)
async def logout(response: Response):
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@router.post("/logout-all", status_code=204)
async def logout_all(
    request: Request, response: Response, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    user.token_version += 1
    await audit(db, "LOGOUT_ALL_SESSIONS", request=request, actor_user_id=user.id, school_id=user.school_id)
    await db.commit()
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth")


@router.get("/me", response_model=UserOut)
async def me(user: User = Depends(get_current_user)):
    return user


@router.post("/change-password", status_code=204)
async def change_password(
    body: PasswordChange, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Current password is incorrect")
    if err := validate_password_strength(body.new_password):
        raise HTTPException(422, err)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1  # revoke all other sessions
    await audit(db, "PASSWORD_CHANGED", request=request, actor_user_id=user.id, school_id=user.school_id)
    await db.commit()


# ------------------------------------------------------------------- one-time links to choose a password
async def _link_owner(token: str, db: AsyncSession) -> User:
    gone = HTTPException(status.HTTP_410_GONE, "This link has expired or was already used. Ask for a new one")
    try:
        payload = decode_token(token, "set_password")
        user = await db.get(User, uuid.UUID(payload["sub"]))
    except (jwt.PyJWTError, ValueError):
        raise gone
    if user is None or not user.is_active or payload.get("ver") != user.token_version:
        raise gone
    return user


@router.post("/set-password/check", response_model=SetPasswordInfo)
async def check_password_link(body: SetPasswordCheck, request: Request, db: AsyncSession = Depends(get_db)):
    enforce(request, "auth-address", ADDRESS_CEILING)
    user = await _link_owner(body.token, db)
    return SetPasswordInfo(email=user.email, full_name=user.full_name)


@router.post("/set-password", status_code=204)
async def set_password(body: SetPassword, request: Request, db: AsyncSession = Depends(get_db)):
    """Opened from a one-time link. Using it signs the person out everywhere else and ends the link."""
    enforce(request, "auth-address", ADDRESS_CEILING)
    user = await _link_owner(body.token, db)
    if err := validate_password_strength(body.new_password):
        raise HTTPException(422, err)
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    user.failed_login_count = 0
    user.locked_until = None
    await audit(db, "PASSWORD_CHANGED", request=request, actor_user_id=user.id, school_id=user.school_id, details={"by": "link"})
    await db.commit()


@router.get("/providers")
async def sign_in_providers():
    """Which sign-in buttons the login page should show."""
    return {"password": True, "google": google_oauth.configured()}


@router.post("/mfa/enroll", response_model=MfaEnrollResponse)
async def mfa_enroll(user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    if user.mfa_enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "MFA already enabled")
    secret = new_totp_secret()
    user.mfa_secret = secret
    await db.commit()
    return MfaEnrollResponse(secret=secret, otpauth_uri=totp_uri(secret, user.email))


@router.post("/mfa/confirm", status_code=204)
async def mfa_confirm(
    body: MfaConfirm, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    if not user.mfa_secret or not verify_totp(user.mfa_secret, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid code")
    user.mfa_enabled = True
    await audit(db, "MFA_ENABLED", request=request, actor_user_id=user.id, school_id=user.school_id)
    await db.commit()


@router.post("/mfa/disable", status_code=204)
async def mfa_disable(
    body: MfaConfirm, request: Request, user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)
):
    if not user.mfa_enabled or not user.mfa_secret or not verify_totp(user.mfa_secret, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid code")
    user.mfa_enabled = False
    user.mfa_secret = None
    user.token_version += 1
    await audit(db, "MFA_DISABLED", request=request, actor_user_id=user.id, school_id=user.school_id)
    await db.commit()


# ---------------------------------------------------------------------------------- Google sign-in
def _login_redirect(error: str | None = None) -> RedirectResponse:
    target = "/app/login" + (f"?error={error}" if error else "")
    response = RedirectResponse(target, status_code=302)
    response.delete_cookie(OAUTH_COOKIE, path="/api/v1/auth")
    return response


@router.get("/google/start")
async def google_start(request: Request, next: str = "/app/"):
    """Starts Google sign-in. Staff accounts only; the platform operator uses password + authenticator app."""
    if not google_oauth.configured():
        return _login_redirect("google_not_configured")
    enforce(request, "auth-address", ADDRESS_CEILING)
    safe_next = next if next in SAFE_NEXT else "/app/"
    verifier, challenge = google_oauth.new_pkce()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    pending = create_token("oauth", "oauth_state", timedelta(minutes=10),
                           {"state": state, "nonce": nonce, "verifier": verifier, "next": safe_next})
    response = RedirectResponse(google_oauth.authorization_url(state, nonce, challenge), status_code=302)
    response.set_cookie(OAUTH_COOKIE, pending, max_age=600, httponly=True, secure=get_settings().secure_cookies,
                        samesite="lax", path="/api/v1/auth")
    return response


@router.get("/google/callback")
async def google_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    dt_oauth: str | None = Cookie(default=None),
    db: AsyncSession = Depends(get_db),
):
    enforce(request, "auth-address", ADDRESS_CEILING)
    if error or not code:
        return _login_redirect("google_cancelled")
    if not dt_oauth:
        return _login_redirect("google_session_expired")
    try:
        pending = decode_token(dt_oauth, "oauth_state")
    except jwt.PyJWTError:
        return _login_redirect("google_session_expired")
    if not state or not secrets.compare_digest(state, pending["state"]):
        return _login_redirect("google_state_mismatch")
    try:
        tokens = await google_oauth.exchange_code(code, pending["verifier"])
        claims = google_oauth.verify_id_token(tokens["id_token"], pending["nonce"])
    except (google_oauth.GoogleSignInError, KeyError, httpx.HTTPError):
        return _login_redirect("google_failed")

    email = str(claims.get("email", "")).lower()
    sub = str(claims.get("sub", ""))
    if not claims.get("email_verified") or not email or not sub:
        return _login_redirect("google_email_not_verified")
    # A Google account is matched by its permanent id first; the first sign-in links it by email.
    user = (await db.execute(select(User).where(User.google_subject == sub))).scalar_one_or_none()
    if user is None:
        user = (await db.execute(select(User).where(func.lower(User.email) == email))).scalar_one_or_none()
    if user is None:
        await audit(db, "LOGIN_FAILED", request=request, target=f"google:{email}", details={"reason": "not_registered"}, commit=True)
        return _login_redirect("google_account_not_registered")
    if user.role == Role.SUPERSUDO:
        return _login_redirect("use_password_login")
    if not user.is_active:
        return _login_redirect("account_disabled")
    # A school decides for its staff, an organization for its own administrators.
    tenant: School | OrganizationBoard | None = None
    if user.school_id:
        tenant = await db.get(School, user.school_id)
    elif user.organization_id:
        tenant = await db.get(OrganizationBoard, user.organization_id)
    domain = email.rsplit("@", 1)[-1]
    if tenant is None or domain not in [d.lower() for d in (tenant.allowed_email_domains or [])]:
        await audit(db, "LOGIN_FAILED", request=request, actor_user_id=user.id, school_id=user.school_id,
                    details={"reason": "domain_not_allowed", "provider": "google"}, commit=True)
        return _login_redirect("google_domain_not_allowed")
    if user.google_subject and user.google_subject != sub:
        return _login_redirect("google_account_mismatch")
    user.google_subject = sub
    user.failed_login_count = 0
    user.locked_until = None

    if user.mfa_enabled and user.mfa_secret:
        mfa_token = create_token(str(user.id), "mfa", timedelta(minutes=get_settings().mfa_token_minutes),
                                 {"ver": user.token_version})
        await db.commit()
        response = RedirectResponse("/app/login?mfa=1", status_code=302)
        response.set_cookie(MFA_COOKIE, mfa_token, max_age=get_settings().mfa_token_minutes * 60, httponly=True,
                            secure=get_settings().secure_cookies, samesite="strict", path="/api/v1/auth")
        response.delete_cookie(OAUTH_COOKIE, path="/api/v1/auth")
        return response

    user.last_login_at = utcnow()
    await audit(db, "LOGIN_SUCCESS", request=request, actor_user_id=user.id, school_id=user.school_id,
                details={"provider": "google"})
    await db.commit()
    response = RedirectResponse(pending.get("next", "/app/"), status_code=302)
    _set_refresh_cookie(response, user)
    response.delete_cookie(OAUTH_COOKIE, path="/api/v1/auth")
    return response
