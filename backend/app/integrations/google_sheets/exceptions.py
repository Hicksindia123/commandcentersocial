"""Domain exceptions for Google Sheets storage operations."""


class GoogleSheetsError(Exception):
    """Base error for Google Sheets integration failures."""


class GoogleSheetsConfigError(GoogleSheetsError):
    """Raised when Google Sheets credentials or spreadsheet ID are missing/invalid."""


class GoogleSheetsQuotaError(GoogleSheetsError):
    """Raised when Google Sheets API quota limits persist after retries."""


class GoogleSheetsConcurrencyError(GoogleSheetsError):
    """Raised when concurrent sheet edits invalidate cached row mappings."""


class SchemaValidationError(GoogleSheetsError):
    """Raised when a record violates the authoritative tab schema."""
