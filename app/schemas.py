from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, StringConstraints

Username = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=64),
]
UserRole = Literal["admin", "viewer"]


# Validate login input and mask password values when represented or logged.
class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: Username
    password: SecretStr = Field(min_length=8, max_length=128)


# Safe user profile: intentionally excludes the database password hash.
class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    user_id: int
    username: Username
    role: UserRole
    is_active: bool
    created_at: datetime


# Return the signed token and its standard bearer scheme, not user credentials.
class TokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    access_token: str
    token_type: Literal["bearer"] = "bearer"