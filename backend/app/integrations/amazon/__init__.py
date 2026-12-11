"""Amazon SP-API integration package (LWA OAuth 2.0, EU/India)."""

from app.integrations.amazon.client import AdaptiveRateLimiter, AmazonSPAPIClient
from app.integrations.amazon.exceptions import (
    AmazonAuthError,
    AmazonConfigError,
    AmazonPermissionError,
    AmazonRateLimitError,
    AmazonSPAPIError,
)
from app.integrations.amazon.lwa import LWATokenManager

__all__ = [
    "AdaptiveRateLimiter",
    "AmazonSPAPIClient",
    "LWATokenManager",
    "AmazonSPAPIError",
    "AmazonConfigError",
    "AmazonAuthError",
    "AmazonPermissionError",
    "AmazonRateLimitError",
]
