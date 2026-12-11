"""Independent Amazon Advertising API connector placeholder.

SP-API does NOT provide Amazon Ads campaign performance metrics.
This module keeps Amazon Ads strictly separate for future integration.
"""

from app.integrations.amazon_ads.client import (
    AdsAPINotConnectedError,
    AmazonAdsClient,
)

__all__ = ["AdsAPINotConnectedError", "AmazonAdsClient"]
