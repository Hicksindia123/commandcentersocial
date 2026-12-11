"""Shared helper utilities for Amazon SP-API synchronization services."""

from __future__ import annotations

from typing import Any, Dict, Optional

from app.core.logging import redact_sensitive_text
from app.services.time_utils import utc_now_iso
from app.storage.interface import StorageAdapter


def safe_float(val: Any, default: float = 0.0) -> float:
    """Safely coerce string/numeric values to float."""
    if val is None or val == "":
        return default
    try:
        return float(str(val).replace(",", "").strip())
    except (TypeError, ValueError):
        return default


def safe_int(val: Any, default: int = 0) -> int:
    """Safely coerce string/numeric values to int."""
    if val is None or val == "":
        return default
    try:
        return int(float(str(val).replace(",", "").strip()))
    except (TypeError, ValueError):
        return default


def load_sku_mapping(storage: StorageAdapter, channel: str = "AMAZON_IN") -> Dict[str, str]:
    """Return exact channel_sku -> internal_hicks_sku map for MAPPED SKUs only."""
    rows = storage.get_records("SKU_MASTER", filters={"channel": channel})
    mapping: Dict[str, str] = {}
    for row in rows:
        channel_sku = str(row.get("channel_sku") or "").strip()
        internal_sku = str(row.get("internal_hicks_sku") or "").strip()
        if channel_sku and internal_sku and row.get("mapping_status") == "MAPPED":
            mapping[channel_sku] = internal_sku
    return mapping


def write_sync_log(
    storage: StorageAdapter,
    sync_log_id: str,
    job_name: str,
    trigger_source: str,
    triggered_by: str,
    started_at: str,
    status: str,
    records_fetched: int,
    records_inserted: int,
    records_updated: int,
    checkpoint_before: Optional[str] = None,
    checkpoint_after: Optional[str] = None,
    error_code: Optional[str] = None,
    error_message: Optional[str] = None,
) -> None:
    """Persist an immutable execution/audit entry in SYNC_LOGS."""
    now_ts = utc_now_iso()
    storage.upsert_records(
        "SYNC_LOGS",
        [
            {
                "sync_log_id": sync_log_id,
                "job_name": job_name,
                "trigger_source": trigger_source,
                "triggered_by": triggered_by,
                "started_at_utc": started_at,
                "finished_at_utc": now_ts,
                "status": status,
                "records_fetched": records_fetched,
                "records_inserted": records_inserted,
                "records_updated": records_updated,
                "checkpoint_before": checkpoint_before,
                "checkpoint_after": checkpoint_after,
                "error_code": error_code or ("SYNC_ERROR" if error_message else None),
                "error_message": redact_sensitive_text(error_message)[:500]
                if error_message
                else None,
                "source_updated_at": now_ts,
                "last_updated_at": now_ts,
            }
        ],
    )
