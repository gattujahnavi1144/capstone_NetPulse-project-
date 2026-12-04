from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.db.database import get_session
from app.db.models import UserRow
from app.schemas import LoginRequest, TokenResponse, UserResponse
from app.security import DUMMY_PASSWORD_HASH, create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["authentication"])


# Use the same generic 401 response for unknown users, wrong passwords, and inactive accounts.
def _login_failed() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid username or password",
        headers={"WWW-Authenticate": "Bearer"},
    )


@router.post("/login", response_model=TokenResponse)
# Verify Argon2 credentials (including dummy verification for unknown users), then issue a JWT.
def login(
    request: LoginRequest,
    session: Session = Depends(get_session, scope="function"),
) -> TokenResponse:
    user = session.scalar(
        select(UserRow).where(UserRow.username == request.username)
    )
    password = request.password.get_secret_value()
    if user is None:
        verify_password(password, DUMMY_PASSWORD_HASH)
        raise _login_failed()

    password_matches = verify_password(password, user.hashed_password)
    if not password_matches or not user.is_active:
        raise _login_failed()
    return TokenResponse(access_token=create_access_token(user.user_id))


@router.get("/me", response_model=UserResponse)
# Return only the safe profile fields permitted by UserResponse; never include the stored hash.
def get_profile(
    user: UserRow = Depends(get_current_user),
) -> UserResponse:
    return user