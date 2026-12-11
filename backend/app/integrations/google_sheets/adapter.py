"""Google Sheets implementation of StorageAdapter using batchGet & batchUpdate."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from app.integrations.google_sheets.client import GoogleSheetsClient, col_index_to_a1
from app.integrations.google_sheets.exceptions import (
    GoogleSheetsConcurrencyError,
    SchemaValidationError,
)
from app.storage.interface import StorageAdapter, UpsertResult
from app.storage.schemas import SHEET_SCHEMAS, SheetSchema


DATE_COLUMN_BY_TAB: Dict[str, str] = {
    "ORDERS": "purchase_date_ist",
    "ORDER_ITEMS": "purchase_date_ist",
    "DAILY_SALES": "date_ist",
    "RETURNS": "return_date_ist",
    "REFUNDS": "posted_date_ist",
    "SETTLEMENT_DETAILS": "posted_date_ist",
    "ADVERTISING": "date_ist",
    "DAILY_SNAPSHOT": "snapshot_date_ist",
}


def utc_now_iso() -> str:
    """Return current UTC time formatted as ISO-8601 string."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _serialize_cell(value: Any) -> Any:
    """Convert Python values into Google Sheets RAW-safe cell primitives."""
    if value is None:
        return ""
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, (dict, list)):
        return json.dumps(value, separators=(",", ":"), ensure_ascii=False)
    return str(value)


def _deserialize_cell(value: Any) -> Any:
    """Normalize empty Google Sheets cells to None."""
    if value == "":
        return None
    return value


class GoogleSheetsStorageAdapter(StorageAdapter):
    """Production Google Sheets persistence layer behind StorageAdapter."""

    def __init__(self, client: GoogleSheetsClient) -> None:
        self._client = client
        self._global_lock = threading.RLock()
        self._tab_locks: Dict[str, threading.RLock] = {
            name: threading.RLock() for name in SHEET_SCHEMAS
        }
        self._header_cache: Dict[str, List[str]] = {}

    def _get_tab_lock(self, collection: str) -> threading.RLock:
        with self._global_lock:
            if collection not in self._tab_locks:
                self._tab_locks[collection] = threading.RLock()
            return self._tab_locks[collection]

    @staticmethod
    def _get_schema(collection: str) -> SheetSchema:
        schema = SHEET_SCHEMAS.get(collection)
        if schema is None:
            raise SchemaValidationError(f"Unknown collection/tab '{collection}'.")
        return schema

    def _row_to_dict(self, headers: List[str], row: List[Any]) -> Dict[str, Any]:
        record: Dict[str, Any] = {}
        for idx, col_name in enumerate(headers):
            raw_val = row[idx] if idx < len(row) else ""
            record[col_name] = _deserialize_cell(raw_val)
        return record

    def _dict_to_row(self, schema: SheetSchema, record: Dict[str, Any]) -> List[Any]:
        return [_serialize_cell(record.get(col)) for col in schema.columns]

    def _prepare_and_validate(
        self, schema: SheetSchema, records: List[Dict[str, Any]]
    ) -> List[Dict[str, Any]]:
        now_ts = utc_now_iso()
        prepared: List[Dict[str, Any]] = []
        for raw_rec in records:
            rec = dict(raw_rec)
            if not rec.get("last_updated_at"):
                rec["last_updated_at"] = now_ts
            errors = schema.validate_record(rec)
            if errors:
                raise SchemaValidationError("; ".join(errors))
            prepared.append(rec)
        return prepared

    def _fetch_header_and_pk_index(
        self, schema: SheetSchema
    ) -> Tuple[List[str], Dict[str, int]]:
        """Read only Row 1 and the primary-key column via one batchGet call."""
        pk_idx = schema.columns.index(schema.primary_key)
        pk_col_a1 = col_index_to_a1(pk_idx)
        header_range = f"{schema.name}!1:1"
        pk_range = f"{schema.name}!{pk_col_a1}2:{pk_col_a1}"

        result = self._client.batch_get_values([header_range, pk_range])
        header_rows = result.get(header_range, [])
        if not header_rows or not header_rows[0]:
            raise GoogleSheetsConcurrencyError(
                f"Tab '{schema.name}' has no header row. Run bootstrap first."
            )

        headers = [str(h).strip() for h in header_rows[0]]
        if headers != list(schema.columns):
            raise GoogleSheetsConcurrencyError(
                f"Header mismatch on tab '{schema.name}'. Expected {list(schema.columns)}, found {headers}."
            )
        self._header_cache[schema.name] = headers

        pk_rows = result.get(pk_range, [])
        pk_to_row: Dict[str, int] = {}
        for offset, cell_row in enumerate(pk_rows):
            row_number = offset + 2  # 1-based sheet row (Row 1 is header)
            if cell_row and str(cell_row[0]).strip():
                pk_val = str(cell_row[0]).strip()
                if pk_val not in pk_to_row:
                    pk_to_row[pk_val] = row_number

        return headers, pk_to_row

    @staticmethod
    def _matches_filters(record: Dict[str, Any], filters: Optional[Dict[str, Any]]) -> bool:
        if not filters:
            return True
        for key, expected in filters.items():
            actual = record.get(key)
            if isinstance(expected, (list, tuple, set)):
                if actual not in expected:
                    return False
            else:
                if actual != expected:
                    return False
        return True

    def get_records(
        self,
        collection: str,
        filters: Optional[Dict[str, Any]] = None,
        limit: Optional[int] = None,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        schema = self._get_schema(collection)
        end_col = col_index_to_a1(len(schema.columns) - 1)
        data_range = f"{schema.name}!A1:{end_col}"

        rows = self._client.batch_get_values([data_range]).get(data_range, [])
        if not rows:
            return []

        headers = [str(h).strip() for h in rows[0]]
        records: List[Dict[str, Any]] = []
        for raw_row in rows[1:]:
            if not any(cell != "" for cell in raw_row):
                continue
            rec = self._row_to_dict(headers, raw_row)
            if self._matches_filters(rec, filters):
                records.append(rec)

        if offset > 0:
            records = records[offset:]
        if limit is not None:
            records = records[: max(0, limit)]
        return records

    def get_record_by_id(
        self,
        collection: str,
        record_id: str,
    ) -> Optional[Dict[str, Any]]:
        schema = self._get_schema(collection)
        target_id = str(record_id).strip()
        if not target_id:
            return None

        headers, pk_to_row = self._fetch_header_and_pk_index(schema)
        row_num = pk_to_row.get(target_id)
        if row_num is None:
            return None

        end_col = col_index_to_a1(len(schema.columns) - 1)
        target_range = f"{schema.name}!A{row_num}:{end_col}{row_num}"
        rows = self._client.batch_get_values([target_range]).get(target_range, [])
        if not rows or not rows[0]:
            return None
        return self._row_to_dict(headers, rows[0])

    def insert_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        if not records:
            return UpsertResult(collection=collection, inserted_count=0, updated_count=0)

        schema = self._get_schema(collection)
        prepared = self._prepare_and_validate(schema, records)

        with self._get_tab_lock(collection):
            _, pk_to_row = self._fetch_header_and_pk_index(schema)

            rows_to_insert: List[List[Any]] = []
            seen_batch_pks = set()
            skipped = 0

            for rec in prepared:
                pk_val = str(rec[schema.primary_key]).strip()
                if pk_val in pk_to_row or pk_val in seen_batch_pks:
                    skipped += 1
                    continue
                seen_batch_pks.add(pk_val)
                rows_to_insert.append(self._dict_to_row(schema, rec))

            if rows_to_insert:
                end_col = col_index_to_a1(len(schema.columns) - 1)
                self._client.append_values(
                    f"{schema.name}!A:{end_col}",
                    rows_to_insert,
                    value_input_option="RAW",
                )

            return UpsertResult(
                collection=collection,
                inserted_count=len(rows_to_insert),
                updated_count=0,
                skipped_count=skipped,
            )

    def update_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        if not records:
            return UpsertResult(collection=collection, inserted_count=0, updated_count=0)

        schema = self._get_schema(collection)
        prepared = self._prepare_and_validate(schema, records)

        with self._get_tab_lock(collection):
            _, pk_to_row = self._fetch_header_and_pk_index(schema)

            # Deduplicate updates in-batch keeping latest payload per PK
            deduped: Dict[str, Dict[str, Any]] = {}
            for rec in prepared:
                pk_val = str(rec[schema.primary_key]).strip()
                deduped[pk_val] = rec

            end_col = col_index_to_a1(len(schema.columns) - 1)
            value_ranges: List[Dict[str, Any]] = []
            skipped = 0

            for pk_val, rec in deduped.items():
                row_num = pk_to_row.get(pk_val)
                if row_num is None:
                    skipped += 1
                    continue
                value_ranges.append(
                    {
                        "range": f"{schema.name}!A{row_num}:{end_col}{row_num}",
                        "values": [self._dict_to_row(schema, rec)],
                    }
                )

            if value_ranges:
                self._client.batch_update_values(value_ranges, value_input_option="RAW")

            return UpsertResult(
                collection=collection,
                inserted_count=0,
                updated_count=len(value_ranges),
                skipped_count=skipped,
            )

    def upsert_records(
        self,
        collection: str,
        records: List[Dict[str, Any]],
    ) -> UpsertResult:
        if not records:
            return UpsertResult(collection=collection, inserted_count=0, updated_count=0)

        schema = self._get_schema(collection)
        prepared = self._prepare_and_validate(schema, records)

        with self._get_tab_lock(collection):
            _, pk_to_row = self._fetch_header_and_pk_index(schema)

            # Deduplicate intra-batch records keeping latest state per primary key
            deduped: Dict[str, Dict[str, Any]] = {}
            skipped_dupes = len(prepared)
            for rec in prepared:
                pk_val = str(rec[schema.primary_key]).strip()
                deduped[pk_val] = rec
            skipped_dupes -= len(deduped)

            end_col = col_index_to_a1(len(schema.columns) - 1)
            update_ranges: List[Dict[str, Any]] = []
            insert_rows: List[List[Any]] = []

            for pk_val, rec in deduped.items():
                row_num = pk_to_row.get(pk_val)
                row_values = self._dict_to_row(schema, rec)
                if row_num is not None:
                    update_ranges.append(
                        {
                            "range": f"{schema.name}!A{row_num}:{end_col}{row_num}",
                            "values": [row_values],
                        }
                    )
                else:
                    insert_rows.append(row_values)

            if update_ranges:
                self._client.batch_update_values(update_ranges, value_input_option="RAW")

            if insert_rows:
                self._client.append_values(
                    f"{schema.name}!A:{end_col}",
                    insert_rows,
                    value_input_option="RAW",
                )

            return UpsertResult(
                collection=collection,
                inserted_count=len(insert_rows),
                updated_count=len(update_ranges),
                skipped_count=skipped_dupes,
            )

    def get_sync_checkpoint(self, stream_name: str) -> Optional[str]:
        config_key = f"checkpoint:{stream_name}"
        rec = self.get_record_by_id("CONFIG", config_key)
        if not rec:
            return None
        val = rec.get("config_value")
        return str(val) if val is not None else None

    def update_sync_checkpoint(
        self,
        stream_name: str,
        checkpoint_value: str,
        updated_by: str = "system",
    ) -> None:
        now_ts = utc_now_iso()
        record = {
            "config_key": f"checkpoint:{stream_name}",
            "config_group": "CHECKPOINT",
            "config_value": checkpoint_value,
            "value_type": "STRING",
            "description": f"Incremental sync checkpoint for {stream_name}",
            "updated_by": updated_by,
            "source_updated_at": now_ts,
            "last_updated_at": now_ts,
        }
        self.upsert_records("CONFIG", [record])

    def get_analytics_data(
        self,
        dataset: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        records = self.get_records(dataset, filters=filters)
        date_col = DATE_COLUMN_BY_TAB.get(dataset)
        if not date_col or (start_date is None and end_date is None):
            return records

        filtered: List[Dict[str, Any]] = []
        for rec in records:
            rec_date = rec.get(date_col)
            if rec_date is None:
                continue
            rec_date_str = str(rec_date)[:10]
            if start_date and rec_date_str < start_date:
                continue
            if end_date and rec_date_str > end_date:
                continue
            filtered.append(rec)
        return filtered
