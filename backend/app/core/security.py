"""JWT authentication, bcrypt password hashing, RBAC, and rate limiting."""

from __future__ import annotations

import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, Optional

import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.core.config import Settings, get_settings

_EPHEMERAL_DEV_SECRET: Optional[str] = None
_bearer_scheme = HTTPBearer(auto_error=False)


class AuthenticatedUser(BaseModel):
    """Authenticated portal principal decoded from a backend-signed JWT."""

    email: str
    role: str  # "admin" | "viewer"


def hash_password(plain_password: str) -> str:
    """Hash a plaintext password with bcrypt."""
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(plain_password.encode("utf-8"), salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plaintext password against a stored bcrypt hash."""
    if not plain_password or not hashed_password:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), hashed_password.encode("utf-8")
        )
    except ValueError:
        return False


def resolve_signing_secret(settings: Settings) -> str:
    """Return APP_SECRET_KEY; reject empty key in production."""
    global _EPHEMERAL_DEV_SECRET
    configured = settings.APP_SECRET_KEY.get_secret_value().strip()
    if configured:
        return configured
    if settings.ENVIRONMENT.lower() == "production":
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="APP_SECRET_KEY must be configured in production.",
        )
    if _EPHEMERAL_DEV_SECRET is None:
        _EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
    return _EPHEMERAL_DEV_SECRET


def create_access_token(
    email: str,
    role: str,
    settings: Optional[Settings] = None,
) -> str:
    """Issue a signed HS256 JWT access token."""
    cfg = settings or get_settings()
    now = datetime.now(timezone.utc)
    expires = now + timedelta(minutes=cfg.ACCESS_TOKEN_EXPIRE_MINUTES)
    payload: Dict[str, Any] = {
        "sub": email,
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int(expires.timestamp()),
    }
    return jwt.encode(payload, resolve_signing_secret(cfg), algorithm="HS256")


def decode_access_token(token: str, settings: Optional[Settings] = None) -> AuthenticatedUser:
    """Validate and decode a signed JWT access token."""
    cfg = settings or get_settings()
    try:
        payload = jwt.decode(token, resolve_signing_secret(cfg), algorithms=["HS256"])
        email = str(payload.get("sub") or "").strip()
        role = str(payload.get("role") or "").strip().lower()
        if not email or role not in {"admin", "viewer"}:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid authentication token claims.",
            )
        return AuthenticatedUser(email=email, role=role)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    """FastAPI dependency requiring a valid Bearer JWT."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials, settings=settings)


def require_role(*allowed_roles: str) -> Callable[..., AuthenticatedUser]:
    """FastAPI RBAC dependency restricting access to specified roles."""
    allowed = {r.lower() for r in allowed_roles}

    def _dependency(
        user: AuthenticatedUser = Depends(get_current_user),
    ) -> AuthenticatedUser:
        if user.role.lower() not in allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role}' is not permitted for this operation.",
            )
        return user

    return _dependency


def get_client_ip(request: Request) -> str:
    """Extract client address for rate limiting (supports reverse proxy headers)."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "127.0.0.1"
