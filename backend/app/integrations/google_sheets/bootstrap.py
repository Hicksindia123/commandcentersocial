"""Spreadsheet bootstrapper and read/write verification utility."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from typing import Any, Dict, List

from app.core.config import get_settings
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter, utc_now_iso
from app.integrations.google_sheets.client import (
    GoogleSheetsClient,
    build_sheets_service,
    col_index_to_a1,
)
from app.integrations.google_sheets.exceptions import GoogleSheetsConcurrencyError
from app.storage.schemas import SHEET_SCHEMAS


@dataclass(frozen=True)
class BootstrapReport:
    """Summary of spreadsheet schema initialization."""

    spreadsheet_title: str
    created_tabs: List[str]
    initialized_headers: List[str]
    verified_existing_tabs: List[str]


def bootstrap_spreadsheet(client: GoogleSheetsClient) -> BootstrapReport:
    """Ensure all 16 HICKS Command Centre tabs and Row 1 headers exist."""
    meta = client.get_spreadsheet_metadata()
    spreadsheet_title = meta.get("properties", {}).get("title", "")
    existing_titles = {
        sheet.get("properties", {}).get("title", "")
        for sheet in meta.get("sheets", [])
    }

    missing_tabs = [name for name in SHEET_SCHEMAS.keys() if name not in existing_titles]
    if missing_tabs:
        client.batch_create_sheets(missing_tabs, frozen_header_rows=1)

    header_ranges = [
        f"{schema.name}!1:1" for schema in SHEET_SCHEMAS.values()
    ]
    existing_headers = client.batch_get_values(header_ranges)

    headers_to_write: List[Dict[str, Any]] = []
    initialized_headers: List[str] = []
    verified_existing_tabs: List[str] = []

    for schema in SHEET_SCHEMAS.values():
        rng = f"{schema.name}!1:1"
        rows = existing_headers.get(rng, [])
        current_header = [str(c).strip() for c in rows[0]] if rows and rows[0] else []

        if not current_header:
            end_col = col_index_to_a1(len(schema.columns) - 1)
            headers_to_write.append(
                {
                    "range": f"{schema.name}!A1:{end_col}1",
                    "values": [list(schema.columns)],
                }
            )
            initialized_headers.append(schema.name)
        elif current_header != list(schema.columns):
            raise GoogleSheetsConcurrencyError(
                f"Existing header mismatch on tab '{schema.name}'. "
                f"Expected {list(schema.columns)}, found {current_header}."
            )
        else:
            verified_existing_tabs.append(schema.name)

    if headers_to_write:
        client.batch_update_values(headers_to_write, value_input_option="RAW")

    return BootstrapReport(
        spreadsheet_title=spreadsheet_title,
        created_tabs=missing_tabs,
        initialized_headers=initialized_headers,
        verified_existing_tabs=verified_existing_tabs,
    )


def verify_read_write_access(adapter: GoogleSheetsStorageAdapter) -> Dict[str, Any]:
    """Perform a non-destructive read/write round-trip on CONFIG only."""
    now_ts = utc_now_iso()
    check_key = "system:sheets_connectivity_check"
    adapter.upsert_records(
        "CONFIG",
        [
            {
                "config_key": check_key,
                "config_group": "SYSTEM",
                "config_value": f"verified_at:{now_ts}",
                "value_type": "STRING",
                "description": "Non-destructive Google Sheets API read/write verification marker",
                "updated_by": "bootstrap_verifier",
                "source_updated_at": now_ts,
                "last_updated_at": now_ts,
            }
        ],
    )
    fetched = adapter.get_record_by_id("CONFIG", check_key)
    return {
        "verified": bool(fetched and fetched.get("config_value") == f"verified_at:{now_ts}"),
        "config_key": check_key,
        "timestamp": now_ts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Bootstrap and verify the HICKS Google Sheets database."
    )
    parser.add_argument(
        "--verify-rw",
        action="store_true",
        help="Also run a non-destructive CONFIG read/write round-trip check.",
    )
    args = parser.parse_args()

    settings = get_settings()
    service = build_sheets_service(settings.GOOGLE_SERVICE_ACCOUNT_JSON.get_secret_value())
    client = GoogleSheetsClient(
        spreadsheet_id=settings.GOOGLE_SPREADSHEET_ID,
        service=service,
    )
    report = bootstrap_spreadsheet(client)
    print(
        f"Spreadsheet '{report.spreadsheet_title}' bootstrapped | "
        f"created_tabs={len(report.created_tabs)} | "
        f"initialized_headers={len(report.initialized_headers)} | "
        f"verified_existing={len(report.verified_existing_tabs)}"
    )
    if args.verify_rw:
        adapter = GoogleSheetsStorageAdapter(client)
        rw_result = verify_read_write_access(adapter)
        print(f"Read/Write check: {rw_result}")


if __name__ == "__main__":
    main()
