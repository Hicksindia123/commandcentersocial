"""Amazon SP-API EU HTTP client with rate-limit throttling, retries, and pagination."""

from __future__ import annotations

import logging
import random
import threading
import time
from typing import Any, Callable, Dict, Generator, List, Optional

import httpx

from app.core.logging import redact_sensitive_text
from app.integrations.amazon.exceptions import (
    AmazonAuthError,
    AmazonPermissionError,
    AmazonRateLimitError,
    AmazonSPAPIError,
)
from app.integrations.amazon.lwa import LWATokenManager

logger = logging.getLogger("hicks_command_centre.amazon.sp_api")

DEFAULT_USER_AGENT = "HicksAmazonCommandCentre/1.0 (Language=Python/3.13)"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class AdaptiveRateLimiter:
    """Thread-safe per-endpoint rate limiter honoring x-amzn-RateLimit-Limit."""

    def __init__(
        self,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleeper = sleeper
        self._lock = threading.Lock()
        self._next_allowed_at: Dict[str, float] = {}
        self._min_interval_by_key: Dict[str, float] = {}

    def acquire(self, rate_key: str) -> None:
        """Sleep if needed to respect the last observed SP-API restore rate."""
        wait_seconds = 0.0
        with self._lock:
            now = self._clock()
            next_allowed = self._next_allowed_at.get(rate_key, 0.0)
            if next_allowed > now:
                wait_seconds = next_allowed - now
            interval = self._min_interval_by_key.get(rate_key, 0.0)
            self._next_allowed_at[rate_key] = max(now, next_allowed) + interval

        if wait_seconds > 0:
            self._sleeper(wait_seconds)

    def update_from_headers(self, rate_key: str, headers: httpx.Headers) -> None:
        """Update minimum request interval from x-amzn-RateLimit-Limit (req/sec)."""
        raw_limit = headers.get("x-amzn-RateLimit-Limit") or headers.get("x-amzn-ratelimit-limit")
        if not raw_limit:
            return
        try:
            rps = float(raw_limit)
        except ValueError:
            return
        if rps > 0:
            with self._lock:
                self._min_interval_by_key[rate_key] = 1.0 / rps


class AmazonSPAPIClient:
    """Official Amazon SP-API connector for India Marketplace (A21TJRUUN4KGV)."""

    def __init__(
        self,
        token_manager: LWATokenManager,
        endpoint: str = "https://sellingpartnerapi-eu.amazon.com",
        marketplace_id: str = "A21TJRUUN4KGV",
        http_client: Optional[httpx.Client] = None,
        max_retries: int = 4,
        sleeper: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.token_manager = token_manager
        self.endpoint = endpoint.rstrip("/")
        self.marketplace_id = marketplace_id
        self._external_client = http_client
        self._max_retries = max(0, max_retries)
        self._sleeper = sleeper
        self._rate_limiter = AdaptiveRateLimiter(clock=clock, sleeper=sleeper)

    def _send_http(
        self,
        method: str,
        url: str,
        headers: Dict[str, str],
        params: Optional[Dict[str, Any]],
        json_body: Optional[Dict[str, Any]],
    ) -> httpx.Response:
        if self._external_client is not None:
            return self._external_client.request(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json=json_body,
            )
        with httpx.Client(timeout=30.0) as client:
            return client.request(
                method=method,
                url=url,
                headers=headers,
                params=params,
                json=json_body,
            )

    def request(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        json_body: Optional[Dict[str, Any]] = None,
        rate_key: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Execute an authenticated SP-API request with LWA renewal and quota retry."""
        normalized_path = path if path.startswith("/") else f"/{path}"
        url = f"{self.endpoint}{normalized_path}"
        limiter_key = rate_key or f"{method.upper()}:{normalized_path}"

        refreshed_after_401 = False
        attempt = 0

        while True:
            self._rate_limiter.acquire(limiter_key)
            access_token = self.token_manager.get_access_token(force_refresh=False)
            headers = {
                "x-amz-access-token": access_token,
                "Accept": "application/json",
                "User-Agent": DEFAULT_USER_AGENT,
            }

            try:
                resp = self._send_http(method.upper(), url, headers, params, json_body)
            except httpx.HTTPError as exc:
                if attempt < self._max_retries:
                    delay = min(16.0, (2**attempt) + random.uniform(0.05, 0.35))
                    attempt += 1
                    self._sleeper(delay)
                    continue
                raise AmazonSPAPIError(
                    f"SP-API transport failure on {normalized_path}: {redact_sensitive_text(str(exc))}"
                ) from exc

            self._rate_limiter.update_from_headers(limiter_key, resp.headers)

            # Single automatic LWA token renewal on HTTP 401 Unauthorized
            if resp.status_code == 401 and not refreshed_after_401:
                logger.info("SP-API returned 401 on %s; invalidating LWA token and retrying.", normalized_path)
                self.token_manager.invalidate()
                refreshed_after_401 = True
                continue

            if resp.status_code == 401:
                raise AmazonAuthError(
                    f"SP-API authentication failed (HTTP 401) on {normalized_path}."
                )

            if resp.status_code == 403:
                safe_msg = redact_sensitive_text(resp.text[:300])
                raise AmazonPermissionError(
                    f"SP-API permission denied (HTTP 403) on {normalized_path}: {safe_msg}"
                )

            if resp.status_code in RETRYABLE_STATUS_CODES:
                if attempt < self._max_retries:
                    retry_after = resp.headers.get("Retry-After")
                    if retry_after:
                        try:
                            delay = max(0.1, float(retry_after))
                        except ValueError:
                            delay = min(30.0, (2**attempt) + random.uniform(0.1, 0.5))
                    else:
                        delay = min(30.0, (2**attempt) + random.uniform(0.1, 0.5))
                    attempt += 1
                    logger.warning(
                        "SP-API HTTP %d on %s (attempt %d/%d); backing off %.2fs",
                        resp.status_code,
                        normalized_path,
                        attempt,
                        self._max_retries,
                        delay,
                    )
                    self._sleeper(delay)
                    continue

                if resp.status_code == 429:
                    raise AmazonRateLimitError(
                        f"SP-API rate limit (429) persisted on {normalized_path} after {self._max_retries} retries."
                    )
                raise AmazonSPAPIError(
                    f"SP-API server error HTTP {resp.status_code} on {normalized_path}."
                )

            if resp.status_code >= 400:
                safe_msg = redact_sensitive_text(resp.text[:400])
                raise AmazonSPAPIError(
                    f"SP-API error HTTP {resp.status_code} on {normalized_path}: {safe_msg}"
                )

            if not resp.content:
                return {}
            try:
                return resp.json()
            except ValueError as exc:
                raise AmazonSPAPIError(
                    f"SP-API returned non-JSON payload on {normalized_path}."
                ) from exc

    @staticmethod
    def _extract_next_token(response_body: Dict[str, Any]) -> Optional[str]:
        """Support NextToken shapes across SP-API v0, v2021, and v2022 endpoints."""
        payload = response_body.get("payload")
        if isinstance(payload, dict) and payload.get("NextToken"):
            return str(payload["NextToken"])
        if response_body.get("nextToken"):
            return str(response_body["nextToken"])
        pagination = response_body.get("pagination")
        if isinstance(pagination, dict) and pagination.get("nextToken"):
            return str(pagination["nextToken"])
        return None

    def paginate(
        self,
        method: str,
        path: str,
        params: Optional[Dict[str, Any]] = None,
        next_token_param: str = "NextToken",
        max_pages: Optional[int] = None,
        rate_key: Optional[str] = None,
    ) -> Generator[Dict[str, Any], None, None]:
        """Yield successive SP-API response pages until NextToken is exhausted."""
        current_params = dict(params or {})
        page_count = 0

        while True:
            page_count += 1
            body = self.request(
                method=method,
                path=path,
                params=current_params,
                rate_key=rate_key,
            )
            yield body

            if max_pages is not None and page_count >= max_pages:
                break

            next_token = self._extract_next_token(body)
            if not next_token:
                break

            current_params = dict(params or {})
            current_params[next_token_param] = next_token

    def check_marketplace_connection(self) -> Dict[str, Any]:
        """Verify LWA auth and Seller Central participation for Amazon.in."""
        data = self.request("GET", "/sellers/v1/marketplaceParticipations")
        participations: List[Dict[str, Any]] = data.get("payload", []) or []

        matched = None
        for entry in participations:
            marketplace = entry.get("marketplace", {})
            if marketplace.get("id") == self.marketplace_id:
                matched = entry
                break

        return {
            "connected": True,
            "endpoint": self.endpoint,
            "target_marketplace_id": self.marketplace_id,
            "marketplace_found": matched is not None,
            "marketplace_name": (matched or {}).get("marketplace", {}).get("name"),
            "is_participating": (matched or {}).get("participation", {}).get("isParticipating"),
            "has_suspended_listings": (matched or {}).get("participation", {}).get(
                "hasSuspendedListings"
            ),
            "total_marketplaces": len(participations),
        }
