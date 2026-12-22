"""Google sign-in verification and our own login tokens.

Flow: the browser gets a Google "credential" (a signed ID token) after the user signs in with Google.
We verify it with Google's public keys, find or create the user, then hand back OUR OWN short-lived
token. Every later request sends that token, so we don't need to contact Google again.  
"""

import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token

TOKEN_LIFETIME = timedelta(days=7)
ALGORITHM = "HS256"
MIN_SECRET_LENGTH = 32


def _require_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing environment variable: {name}")
    return value


def _jwt_secret() -> str:
    secret = _require_env("JWT_SECRET")
    if len(secret) < MIN_SECRET_LENGTH:
        raise RuntimeError(f"JWT_SECRET must be at least {MIN_SECRET_LENGTH} characters long")
    return secret


def _unauthorized(message: str) -> HTTPException:
    return HTTPException(status_code=401, detail=message, headers={"WWW-Authenticate": "Bearer"})


def verify_google_credential(credential: str) -> dict:
    """Checks a Google ID token and returns {"sub", "email", "name"}.

    Google's library verifies the signature, the expiry, and that the token was issued for OUR
    client id (so a token made for some other app can't be replayed here).
    """
    client_id = _require_env("GOOGLE_CLIENT_ID")
    try:
        info = id_token.verify_oauth2_token(credential, google_requests.Request(), client_id)
    except ValueError:
        raise _unauthorized("Google sign-in could not be verified. Please try again.")
    if not info.get("email_verified"):
        raise _unauthorized("Your Google email address is not verified.")
    return {"sub": info["sub"], "email": info["email"], "name": info.get("name", "")}


def create_access_token(user_id: int, now: datetime | None = None) -> str:
    """Creates our own signed login token that says 'this is user N' and expires in 7 days."""
    now = now or datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "iat": now, "exp": now + TOKEN_LIFETIME}
    return jwt.encode(payload, _jwt_secret(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> int:
    """Returns the user id inside a valid token, or raises 401 if it is forged, damaged or expired."""
    try:
        payload = jwt.decode(token, _jwt_secret(), algorithms=[ALGORITHM])
        return int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        raise _unauthorized("Your login is invalid or has expired. Please sign in again.")