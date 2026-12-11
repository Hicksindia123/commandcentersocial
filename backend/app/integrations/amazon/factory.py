"""Factory for cached LWATokenManager and AmazonSPAPIClient instances."""

from functools import lru_cache

from app.core.config import get_settings
from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.lwa import LWATokenManager


@lru_cache(maxsize=1)
def get_lwa_token_manager() -> LWATokenManager:
    """Return a singleton LWATokenManager backed by backend Settings."""
    settings = get_settings()
    return LWATokenManager(
        client_id=settings.AMAZON_LWA_CLIENT_ID.get_secret_value(),
        client_secret=settings.AMAZON_LWA_CLIENT_SECRET.get_secret_value(),
        refresh_token=settings.AMAZON_LWA_REFRESH_TOKEN.get_secret_value(),
    )


@lru_cache(maxsize=1)
def get_sp_api_client() -> AmazonSPAPIClient:
    """Return a singleton AmazonSPAPIClient configured for Amazon India (EU)."""
    settings = get_settings()
    return AmazonSPAPIClient(
        token_manager=get_lwa_token_manager(),
        endpoint=settings.AMAZON_SP_API_ENDPOINT,
        marketplace_id=settings.AMAZON_MARKETPLACE_ID,
    )
