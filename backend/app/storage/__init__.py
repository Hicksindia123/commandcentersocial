"""Storage abstraction layer decoupling business modules from Google Sheets."""

from app.storage.interface import StorageAdapter, UpsertResult
from app.storage.schemas import SHEET_SCHEMAS, SheetSchema, validate_record_against_schema

__all__ = [
    "StorageAdapter",
    "UpsertResult",
    "SHEET_SCHEMAS",
    "SheetSchema",
    "validate_record_against_schema",
]
