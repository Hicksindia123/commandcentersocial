"""Login with Amazon (LWA) OAuth 2.0 token manager (backend-only).

Implements current SP-API LWA authentication (refresh token -> access token),
in-memory caching, early-expiry renewal, and thread-safe invalidation.
Does NOT implement obsolete AWS IAM / AWS Signature V4 authentication.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Callable, Optional

import httpx

from app.core.logging import redact_sensitive_text
from app.integrations.amazon.exceptions import AmazonAuthError, AmazonConfigError

logger = logging.getLogger("hicks_command_centre.amazon.lwa")

DEFAULT_LWA_TOKEN_URL = "https://api.amazon.com/auth/o2/token"
EARLY_REFRESH_BUFFER_SECONDS = 120.0


@dataclass(frozen=True)
class CachedAccessToken:
    """In-memory cached LWA access token with monotonic expiry timestamp."""

    access_token: str
    expires_at_monotonic: float


class LWATokenManager:
    """Thread-safe LWA OAuth 2.0 refresh-token exchanger and cache."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        token_url: str = DEFAULT_LWA_TOKEN_URL,
        http_client: Optional[httpx.Client] = None,
        clock: Callable[[], float] = time.monotonic,
        refresh_buffer_seconds: float = EARLY_REFRESH_BUFFER_SECONDS,
    ) -> None:
        self._client_id = (client_id or "").strip()
        self._client_secret = (client_secret or "").strip()
        self._refresh_token = (refresh_token or "").strip()
        self._token_url = token_url
        self._http_client = http_client
        self._clock = clock
        self._refresh_buffer = max(0.0, refresh_buffer_seconds)
        self._lock = threading.RLock()
        self._cached: Optional[CachedAccessToken] = None

    def _validate_configured(self) -> None:
        if not (self._client_id and self._client_secret and self._refresh_token):
            raise AmazonConfigError(
                "Amazon LWA credentials (AMAZON_LWA_CLIENT_ID, "
                "AMAZON_LWA_CLIENT_SECRET, AMAZON_LWA_REFRESH_TOKEN) are not configured."
            )

    def invalidate(self) -> None:
        """Clear cached access token so the next call forces a fresh LWA exchange."""
        with self._lock:
            self._cached = None

    def get_access_token(self, force_refresh: bool = False) -> str:
        """Return a valid cached LWA access token, refreshing when expired or near expiry."""
        self._validate_configured()

        with self._lock:
            now = self._clock()
            if (
                not force_refresh
                and self._cached is not None
                and now < (self._cached.expires_at_monotonic - self._refresh_buffer)
            ):
                return self._cached.access_token

            token_obj = self._exchange_refresh_token(now)
            self._cached = token_obj
            return token_obj.access_token

    def _exchange_refresh_token(self, request_start_monotonic: float) -> CachedAccessToken:
        form_data = {
            "grant_type": "refresh_token",
            "refresh_token": self._refresh_token,
            "client_id": self._client_id,
            "client_secret": self._client_secret,
        }
        headers = {"Content-Type": "application/x-www-form-urlencoded;charset=UTF-8"}

        try:
            if self._http_client is not None:
                resp = self._http_client.post(self._token_url, data=form_data, headers=headers)
            else:
                with httpx.Client(timeout=20.0) as client:
                    resp = client.post(self._token_url, data=form_data, headers=headers)
        except httpx.HTTPError as exc:
            raise AmazonAuthError(
                f"LWA token endpoint network failure: {redact_sensitive_text(str(exc))}"
            ) from exc

        if resp.status_code != 200:
            safe_detail = redact_sensitive_text(resp.text[:300])
            logger.warning("LWA token exchange failed with HTTP %d", resp.status_code)
            raise AmazonAuthError(
                f"LWA token exchange rejected with HTTP {resp.status_code}: {safe_detail}"
            )

        try:
            payload = resp.json()
        except ValueError as exc:
            raise AmazonAuthError("LWA token endpoint returned invalid JSON.") from exc

        access_token = str(payload.get("access_token") or "").strip()
        if not access_token:
            raise AmazonAuthError("LWA response missing 'access_token'.")

        expires_in = float(payload.get("expires_in", 3600))
        logger.info("Obtained LWA access token (expires_in=%ds)", int(expires_in))
        return CachedAccessToken(
            access_token=access_token,
            expires_at_monotonic=request_start_monotonic + expires_in,
        )
