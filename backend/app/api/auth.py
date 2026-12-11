"""Authentication & session endpoints with strict rate limiting."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field
from slowapi import Limiter

from app.core.config import Settings, get_settings
from app.core.security import (
    AuthenticatedUser,
    create_access_token,
    get_client_ip,
    get_current_user,
    verify_password,
)

limiter = Limiter(key_func=get_client_ip)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=256)


class LoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: AuthenticatedUser


@router.post("/login", response_model=LoginResponse)
@limiter.limit("10/minute")
def login(
    request: Request,
    payload: LoginRequest,
    settings: Settings = Depends(get_settings),
) -> LoginResponse:
    """Authenticate an admin or management viewer and issue a signed JWT."""
    email_norm = payload.email.strip().lower()

    admin_hash = settings.ADMIN_PASSWORD_HASH.get_secret_value().strip()
    viewer_hash = settings.VIEWER_PASSWORD_HASH.get_secret_value().strip()

    matched_role: str | None = None
    matched_email: str | None = None

    if email_norm == settings.ADMIN_EMAIL.strip().lower() and verify_password(
        payload.password, admin_hash
    ):
        matched_role = "admin"
        matched_email = settings.ADMIN_EMAIL.strip()
    elif email_norm == settings.VIEWER_EMAIL.strip().lower() and verify_password(
        payload.password, viewer_hash
    ):
        matched_role = "viewer"
        matched_email = settings.VIEWER_EMAIL.strip()

    if not matched_role or not matched_email:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    token = create_access_token(email=matched_email, role=matched_role, settings=settings)
    return LoginResponse(
        access_token=token,
        expires_in_minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES,
        user=AuthenticatedUser(email=matched_email, role=matched_role),
    )


@router.get("/me", response_model=AuthenticatedUser)
def get_me(user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    """Return currently authenticated user profile & role."""
    return user
