from datetime import datetime, timedelta, timezone

import jwt
import pytest
from fastapi import HTTPException

from app.auth import security
from app.auth.security import create_access_token, decode_access_token, verify_google_credential

SECRET = "x" * 40


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", SECRET)
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "my-client-id.apps.googleusercontent.com")


# ---------- our own tokens ----------

def test_token_round_trip_returns_the_same_user_id():
    assert decode_access_token(create_access_token(42)) == 42


def test_expired_token_is_rejected():
    old = datetime.now(timezone.utc) - timedelta(days=8)
    with pytest.raises(HTTPException) as error:
        decode_access_token(create_access_token(1, now=old))
    assert error.value.status_code == 401


def test_token_signed_with_another_secret_is_rejected():
    forged = jwt.encode({"sub": "1", "exp": datetime.now(timezone.utc) + timedelta(days=1)},
                        "y" * 40, algorithm="HS256")
    with pytest.raises(HTTPException) as error:
        decode_access_token(forged)
    assert error.value.status_code == 401


def test_tampered_token_is_rejected():
    token = create_access_token(1)
    header, payload, signature = token.split(".")
    with pytest.raises(HTTPException):
        decode_access_token(f"{header}.{payload}x.{signature}")


def test_token_with_no_signature_algorithm_is_rejected():
    unsigned = jwt.encode({"sub": "1"}, key=None, algorithm="none")
    with pytest.raises(HTTPException):
        decode_access_token(unsigned)


def test_garbage_is_rejected():
    for bad in ["", "abc", "a.b.c"]:
        with pytest.raises(HTTPException):
            decode_access_token(bad)


def test_token_without_a_user_id_is_rejected():
    token = jwt.encode({"exp": datetime.now(timezone.utc) + timedelta(days=1)}, SECRET, algorithm="HS256")
    with pytest.raises(HTTPException):
        decode_access_token(token)


def test_short_secret_is_refused(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "short")
    with pytest.raises(RuntimeError):
        create_access_token(1)


def test_missing_secret_is_refused(monkeypatch):
    monkeypatch.delenv("JWT_SECRET")
    with pytest.raises(RuntimeError):
        create_access_token(1)


# ---------- Google credential check (Google's library is replaced by a stub) ----------

def test_valid_google_credential_returns_the_profile(monkeypatch):
    seen = {}

    def fake_verify(credential, request, client_id):
        seen["client_id"] = client_id
        return {"sub": "123", "email": "a@b.com", "email_verified": True, "name": "Asha"}

    monkeypatch.setattr(security.id_token, "verify_oauth2_token", fake_verify)
    assert verify_google_credential("cred") == {"sub": "123", "email": "a@b.com", "name": "Asha"}
    assert seen["client_id"] == "my-client-id.apps.googleusercontent.com"  # audience is OUR app


def test_invalid_google_credential_is_401(monkeypatch):
    def fake_verify(*args, **kwargs):
        raise ValueError("bad token")

    monkeypatch.setattr(security.id_token, "verify_oauth2_token", fake_verify)
    with pytest.raises(HTTPException) as error:
        verify_google_credential("cred")
    assert error.value.status_code == 401


def test_unverified_google_email_is_401(monkeypatch):
    monkeypatch.setattr(
        security.id_token, "verify_oauth2_token",
        lambda *a, **k: {"sub": "1", "email": "a@b.com", "email_verified": False},
    )
    with pytest.raises(HTTPException) as error:
        verify_google_credential("cred")
    assert error.value.status_code == 401