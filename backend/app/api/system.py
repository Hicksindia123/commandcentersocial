"""Non-secret system & integration connectivity diagnostic routes."""

from typing import Any, Dict

from fastapi import APIRouter, Query

from app.core.config import get_settings
from app.integrations.amazon.exceptions import AmazonSPAPIError
from app.integrations.amazon.factory import get_sp_api_client
from app.integrations.amazon_ads import AmazonAdsClient

router = APIRouter(prefix="/api/v1/system", tags=["system"])


@router.get("/connectivity")
def get_connectivity_status(
    probe_amazon: bool = Query(
        default=False,
        description="When true and LWA credentials are set, verifies SP-API participation live.",
    ),
) -> Dict[str, Any]:
    """Return safe, credential-free status of backend integrations."""
    settings = get_settings()
    ads_client = AmazonAdsClient()

    amazon_status: Dict[str, Any] = {
        "configured": settings.amazon_configured,
        "endpoint": settings.AMAZON_SP_API_ENDPOINT,
        "marketplace_id": settings.AMAZON_MARKETPLACE_ID,
        "live_probe": "not_requested",
    }

    if probe_amazon:
        if not settings.amazon_configured:
            amazon_status["live_probe"] = "blocked_missing_credentials"
        else:
            try:
                client = get_sp_api_client()
                amazon_status["live_probe"] = "connected"
                amazon_status["details"] = client.check_marketplace_connection()
            except AmazonSPAPIError as exc:
                amazon_status["live_probe"] = "error"
                amazon_status["error"] = str(exc)

    return {
        "amazon_sp_api": amazon_status,
        "google_sheets": {
            "configured": settings.google_sheets_configured,
            "spreadsheet_id_present": bool(settings.GOOGLE_SPREADSHEET_ID.strip()),
        },
        "amazon_ads_api": ads_client.status(),
    }
