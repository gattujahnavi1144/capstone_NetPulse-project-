import secrets
from datetime import UTC, datetime, timedelta

import jwt
from pwdlib import PasswordHash
from pwdlib.exceptions import HashVerificationError, UnknownHashError

from app.config import ACCESS_TOKEN_EXPIRE_MINUTES, JWT_ALGORITHM, JWT_SECRET_KEY

_password_hasher = PasswordHash.recommended()
DUMMY_PASSWORD_HASH = _password_hasher.hash(secrets.token_urlsafe(32))


# Hash a plaintext password with Argon2; this one-way hash, not the password, is stored.
def hash_password(password: str) -> str:
    return _password_hasher.hash(password)


# Verify login input against an Argon2 hash and fail closed for malformed/unknown hash formats.
def verify_password(password: str, hashed_password: str) -> bool:
    try:
        return _password_hasher.verify(password, hashed_password)
    except (HashVerificationError, UnknownHashError, ValueError):
        return False


# Sign a short-lived HS256 JWT; signing protects integrity but does not encrypt its claims.
def create_access_token(
    user_id: int,
    expires_delta: timedelta | None = None,
) -> str:
    now = datetime.now(UTC)
    lifetime = expires_delta or timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + lifetime,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


# Verify the configured signature, algorithm, and required time/subject claims; return user ID.
def decode_access_token(token: str) -> int:
    claims = jwt.decode(
        token,
        JWT_SECRET_KEY,
        algorithms=[JWT_ALGORITHM],
        options={"require": ["sub", "iat", "exp"]},
    )
    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject.isdecimal():
        raise jwt.InvalidTokenError("Invalid subject")
    return int(subject)