"""Placeholder interface for future Amazon Advertising API integration."""

from typing import Any, Dict, List


class AdsAPINotConnectedError(RuntimeError):
    """Raised when Amazon Ads data is requested before Ads API credentials exist."""


class AmazonAdsClient:
    """Future independent connector for Amazon Advertising API (EU/IN)."""

    is_connected: bool = False

    def status(self) -> Dict[str, Any]:
        return {
            "connected": False,
            "reason": (
                "Amazon Advertising API is an independent integration separate from SP-API "
                "and is not connected yet. No advertising metrics are fabricated."
            ),
        }

    def fetch_campaign_metrics(self, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        raise AdsAPINotConnectedError(
            "Amazon Advertising API is not connected. Connect Ads API credentials before syncing campaigns."
        )
