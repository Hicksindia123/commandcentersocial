"""Phase 3 Amazon LWA authentication & SP-API EU connector verification tests."""

from __future__ import annotations

import json
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.exceptions import (
    AmazonAuthError,
    AmazonConfigError,
    AmazonPermissionError,
    AmazonRateLimitError,
)
from app.integrations.amazon.lwa import LWATokenManager
from app.integrations.amazon_ads import AdsAPINotConnectedError, AmazonAdsClient
from app.main import create_app


class FakeClock:
    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_lwa_token_caching_early_expiry_and_config_validation():
    missing = LWATokenManager("", "", "")
    with pytest.raises(AmazonConfigError):
        missing.get_access_token()

    clock = FakeClock(1000.0)
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert str(request.url) == "https://api.amazon.com/auth/o2/token"
        body = request.content.decode("utf-8")
        assert "grant_type=refresh_token" in body
        return httpx.Response(
            200,
            json={"access_token": f"Atza|TOKEN_{calls['count']}", "expires_in": 3600},
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    mgr = LWATokenManager(
        client_id="amzn1.client.TEST",
        client_secret="secret_val",
        refresh_token="Atzr|refresh_val",
        http_client=http_client,
        clock=clock,
        refresh_buffer_seconds=120.0,
    )

    # First call exchanges refresh token
    assert mgr.get_access_token() == "Atza|TOKEN_1"
    assert calls["count"] == 1

    # Within valid window -> cached
    clock.advance(3400.0)
    assert mgr.get_access_token() == "Atza|TOKEN_1"
    assert calls["count"] == 1

    # Inside 120s buffer before expiry -> auto-refreshes
    clock.advance(100.0)
    assert mgr.get_access_token() == "Atza|TOKEN_2"
    assert calls["count"] == 2

    # Invalidate forces refresh
    mgr.invalidate()
    assert mgr.get_access_token() == "Atza|TOKEN_3"
    assert calls["count"] == 3


def test_lwa_error_does_not_leak_secrets():
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"error": "invalid_grant", "refresh_token": "Atzr|TOP_SECRET_LEAK"},
        )

    mgr = LWATokenManager(
        client_id="cid",
        client_secret="csec",
        refresh_token="Atzr|TOP_SECRET_LEAK",
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with pytest.raises(AmazonAuthError) as exc_info:
        mgr.get_access_token()
    assert "TOP_SECRET_LEAK" not in str(exc_info.value)


def test_sp_api_headers_no_sigv4_and_401_auto_renewal():
    clock = FakeClock(100.0)
    token_calls = {"count": 0}
    api_calls: List[Dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.amazon.com" in str(request.url):
            token_calls["count"] += 1
            return httpx.Response(
                200,
                json={"access_token": f"Atza|LIVE_{token_calls['count']}", "expires_in": 3600},
            )

        # Verify no obsolete AWS IAM / SigV4 headers exist
        assert "authorization" not in {k.lower() for k in request.headers.keys()}
        assert "x-amz-date" not in {k.lower() for k in request.headers.keys()}
        assert "x-amz-security-token" not in {k.lower() for k in request.headers.keys()}
        token_used = request.headers.get("x-amz-access-token")
        api_calls.append({"url": str(request.url), "token": token_used})

        # Simulate stale token on first API call -> 401 -> refresh -> 200
        if len(api_calls) == 1:
            return httpx.Response(401, json={"errors": [{"code": "Unauthorized"}]})

        return httpx.Response(
            200,
            headers={"x-amzn-RateLimit-Limit": "2.0"},
            json={
                "payload": [
                    {
                        "marketplace": {"id": "A21TJRUUN4KGV", "name": "Amazon.in"},
                        "participation": {"isParticipating": True, "hasSuspendedListings": False},
                    }
                ]
            },
        )

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=http_client, clock=clock)
    sp = AmazonSPAPIClient(mgr, http_client=http_client, sleeper=lambda _s: None, clock=clock)

    status = sp.check_marketplace_connection()
    assert status["connected"] is True
    assert status["target_marketplace_id"] == "A21TJRUUN4KGV"
    assert status["marketplace_found"] is True
    assert status["is_participating"] is True
    assert token_calls["count"] == 2
    assert api_calls[0]["token"] == "Atza|LIVE_1"
    assert api_calls[1]["token"] == "Atza|LIVE_2"


def test_sp_api_403_permission_and_429_rate_limit_retries():
    sleep_delays: List[float] = []
    attempts = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.amazon.com" in str(request.url):
            return httpx.Response(200, json={"access_token": "Atza|OK", "expires_in": 3600})

        if "forbidden" in str(request.url):
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized", "message": "Missing role"}]})

        if "always_429" in str(request.url):
            return httpx.Response(429, headers={"Retry-After": "0.25"}, json={"errors": [{"code": "QuotaExceeded"}]})

        attempts["count"] += 1
        if attempts["count"] < 3:
            return httpx.Response(429, headers={"Retry-After": "0.2"}, json={"errors": [{"code": "QuotaExceeded"}]})
        return httpx.Response(200, json={"ok": True})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=http_client)
    sp = AmazonSPAPIClient(
        mgr,
        http_client=http_client,
        max_retries=2,
        sleeper=lambda d: sleep_delays.append(d),
    )

    with pytest.raises(AmazonPermissionError):
        sp.request("GET", "/forbidden")

    res = sp.request("GET", "/flaky")
    assert res == {"ok": True}
    assert len(sleep_delays) == 2

    with pytest.raises(AmazonRateLimitError):
        sp.request("GET", "/always_429")


def test_sp_api_pagination_and_ads_separation_and_connectivity_route():
    pages_seen: List[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if "api.amazon.com" in str(request.url):
            return httpx.Response(200, json={"access_token": "Atza|PAG", "expires_in": 3600})
        nt = request.url.params.get("NextToken")
        pages_seen.append(nt or "PAGE1")
        if not nt:
            return httpx.Response(200, json={"payload": {"Orders": ["O1"], "NextToken": "TOK_2"}})
        if nt == "TOK_2":
            return httpx.Response(200, json={"payload": {"Orders": ["O2"]}, "pagination": {"nextToken": "TOK_3"}})
        return httpx.Response(200, json={"payload": {"Orders": ["O3"]}})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=http_client)
    sp = AmazonSPAPIClient(mgr, http_client=http_client, sleeper=lambda _s: None)

    pages = list(sp.paginate("GET", "/orders/v0/orders", params={"MarketplaceIds": "A21TJRUUN4KGV"}))
    assert len(pages) == 3
    assert pages_seen == ["PAGE1", "TOK_2", "TOK_3"]

    ads = AmazonAdsClient()
    assert ads.status()["connected"] is False
    with pytest.raises(AdsAPINotConnectedError):
        ads.fetch_campaign_metrics("2026-12-01", "2026-12-10")

    client = TestClient(create_app())
    resp = client.get("/api/v1/system/connectivity")
    assert resp.status_code == 200
    body = resp.json()
    assert body["amazon_sp_api"]["marketplace_id"] == "A21TJRUUN4KGV"
    assert body["amazon_ads_api"]["connected"] is False
    assert "AMAZON_LWA_CLIENT_SECRET" not in json.dumps(body)
