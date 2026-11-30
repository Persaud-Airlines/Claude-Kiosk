"""Google sign-in (OpenID Connect, authorization-code flow with PKCE).

Only the network calls live here, so tests can replace them. Setup: create an OAuth 2.0 "Web application"
client in Google Cloud Console, add {PUBLIC_BASE_URL}/api/v1/auth/google/callback as an authorized redirect
URI, and set GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET in backend/.env.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
from functools import lru_cache
from urllib.parse import urlencode

import httpx
import jwt

from ..core.config import get_settings

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
CERTS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = {"https://accounts.google.com", "accounts.google.com"}


class GoogleSignInError(Exception):
    pass


def configured() -> bool:
    s = get_settings()
    return bool(s.google_client_id and s.google_client_secret)


def redirect_uri() -> str:
    return f"{get_settings().public_base_url.rstrip('/')}/api/v1/auth/google/callback"


def new_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return verifier, challenge


def authorization_url(state: str, nonce: str, challenge: str) -> str:
    params = {
        "client_id": get_settings().google_client_id,
        "redirect_uri": redirect_uri(),
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "prompt": "select_account",
    }
    return f"{AUTH_URL}?{urlencode(params)}"


async def exchange_code(code: str, verifier: str) -> dict:
    s = get_settings()
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.post(TOKEN_URL, data={
            "code": code,
            "client_id": s.google_client_id,
            "client_secret": s.google_client_secret,
            "redirect_uri": redirect_uri(),
            "grant_type": "authorization_code",
            "code_verifier": verifier,
        })
    if r.status_code != 200:
        raise GoogleSignInError("token exchange failed")
    return r.json()


@lru_cache(maxsize=1)
def _jwks_client() -> jwt.PyJWKClient:
    return jwt.PyJWKClient(CERTS_URL, cache_keys=True)


def verify_id_token(id_token: str, nonce: str) -> dict:
    """Checks signature (Google's published keys), issuer, audience, expiry and the nonce from our request."""
    try:
        key = _jwks_client().get_signing_key_from_jwt(id_token).key
        claims = jwt.decode(id_token, key, algorithms=["RS256"], audience=get_settings().google_client_id,
                            options={"require": ["exp", "iss", "aud", "sub"]})
    except jwt.PyJWTError as exc:
        raise GoogleSignInError("invalid id token") from exc
    if claims.get("iss") not in ISSUERS:
        raise GoogleSignInError("wrong issuer")
    if not secrets.compare_digest(str(claims.get("nonce", "")), nonce):
        raise GoogleSignInError("nonce mismatch")
    return claims
