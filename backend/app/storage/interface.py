"""Abstract StorageAdapter interface.

Business modules, analytics engines, and API routes depend strictly on this
interface rather than Google Sheets API calls, allowing a future PostgreSQL
adapter to replace Google Sheets without rewriting application logic.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional


@dataclass(frozen=True)
class UpsertResult:
    """Summary metrics returned by batch write operations."""

    collection: str
    inserted_count: int
    updated_count: int
    skipped_count: int = 0


class StorageAdapter(ABC):
    """Abstract persistence contract for tabular & analytical storage."""

    @abstractmethod
    def get_records(
        self,
        collection: str,
        filters: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Fetch records from a tab/table with optional equality/range filters."""

    @abstractmethod
    def get_record_by_id(
        self,
        collection: str,
        record_id: str,
    ) -> Optional[Dict[str, Any]]:
        """Fetch a single record by its schema-defined primary key."""

    @abstractmethod
    def insert_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        """Batch-insert new records while rejecting/skipping duplicate primary keys."""

    @abstractmethod
    def update_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        """Batch-update existing records matched by their primary key."""

    @abstractmethod
    def upsert_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        """Batch-insert new records and batch-update existing records by primary key."""

    @abstractmethod
    def get_sync_checkpoint(self, stream_name: str) -> Optional[str]:
        """Retrieve the last persisted sync checkpoint for an ingestion stream."""

    @abstractmethod
    def update_sync_checkpoint(
        self,
        stream_name: str,
        checkpoint_value: str,
        updated_by: str = "system",
    ) -> None:
        """Persist a new sync checkpoint after verified batch ingestion."""

    @abstractmethod
    def get_analytics_data(
        self,
        dataset: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """Retrieve date-bounded records optimized for analytical computation."""
