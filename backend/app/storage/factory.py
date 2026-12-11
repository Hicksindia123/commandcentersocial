"""Storage factory returning the configured StorageAdapter implementation."""

from functools import lru_cache

from app.core.config import get_settings
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.client import GoogleSheetsClient, build_sheets_service
from app.storage.interface import StorageAdapter


@lru_cache(maxsize=1)
def get_storage_adapter() -> StorageAdapter:
    """Build and cache the active StorageAdapter (Google Sheets in production)."""
    settings = get_settings()
    service = build_sheets_service(settings.GOOGLE_SERVICE_ACCOUNT_JSON.get_secret_value())
    client = GoogleSheetsClient(
        spreadsheet_id=settings.GOOGLE_SPREADSHEET_ID,
        service=service,
    )
    return GoogleSheetsStorageAdapter(client)
