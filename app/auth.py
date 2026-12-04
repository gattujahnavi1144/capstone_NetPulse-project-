from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy.orm import Session

from app.db.database import get_session
from app.db.models import UserRow
from app.security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False)


# Return one generic Bearer 401 for missing, invalid, expired, inactive, or deleted identities.
def _credentials_error() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


# Decode the token and re-read the active user so role/account changes apply to each request.
def get_current_user(
    token: str | None = Depends(oauth2_scheme),
    session: Session = Depends(get_session, scope="function"),
) -> UserRow:
    if token is None:
        raise _credentials_error()
    try:
        user_id = decode_access_token(token)
    except (InvalidTokenError, ValueError):
        raise _credentials_error() from None

    user = session.get(UserRow, user_id)
    if user is None or not user.is_active:
        raise _credentials_error()
    return user


# Allow write routes only for the current database role; hiding frontend controls is not security.
def require_admin(user: UserRow = Depends(get_current_user)) -> UserRow:
    if user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        )
    return user