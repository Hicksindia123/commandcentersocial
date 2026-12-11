"""Phase 2 Google Sheets storage engine verification tests (mocked Sheets API)."""

from __future__ import annotations

import base64
import json
import re
import threading
from types import SimpleNamespace
from typing import Any, Dict, List
from unittest.mock import patch

import pytest
from googleapiclient.errors import HttpError

from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import (
    bootstrap_spreadsheet,
    verify_read_write_access,
)
from app.integrations.google_sheets.client import (
    GoogleSheetsClient,
    col_index_to_a1,
    parse_service_account_info,
)
from app.integrations.google_sheets.exceptions import (
    GoogleSheetsConcurrencyError,
    GoogleSheetsConfigError,
    GoogleSheetsQuotaError,
    SchemaValidationError,
)
from app.storage.schemas import SHEET_SCHEMAS


def _a1_col_to_idx(col_str: str) -> int:
    idx = 0
    for ch in col_str:
        idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
    return idx - 1


class _FakeRequest:
    def __init__(self, fn):
        self._fn = fn

    def execute(self):
        return self._fn()


class FakeGoogleSheetsService:
    """In-memory Google Sheets v4 service double supporting batchGet/batchUpdate/append."""

    def __init__(self, title: str = "HICKS – AMAZON COMMAND CENTRE DATABASE") -> None:
        self.title = title
        self.tabs: Dict[str, List[List[Any]]] = {}
        self.tab_order: List[str] = []
        self.call_counts: Dict[str, int] = {
            "get": 0,
            "spreadsheets_batchUpdate": 0,
            "values_batchGet": 0,
            "values_batchUpdate": 0,
            "values_append": 0,
        }
        self._lock = threading.RLock()

    def spreadsheets(self):
        parent = self

        class _Values:
            def batchGet(self, spreadsheetId: str, ranges: List[str], valueRenderOption: str = "UNFORMATTED_VALUE"):
                def _run():
                    with parent._lock:
                        parent.call_counts["values_batchGet"] += 1
                        value_ranges = []
                        for rng in ranges:
                            tab, cell_part = rng.split("!", 1)
                            grid = parent.tabs.get(tab, [])
                            values = parent._slice_range(grid, cell_part)
                            value_ranges.append({"range": rng, "values": values})
                        return {"spreadsheetId": spreadsheetId, "valueRanges": value_ranges}

                return _FakeRequest(_run)

            def batchUpdate(self, spreadsheetId: str, body: Dict[str, Any]):
                def _run():
                    with parent._lock:
                        parent.call_counts["values_batchUpdate"] += 1
                        total_rows = 0
                        for item in body.get("data", []):
                            rng = item["range"]
                            vals = item["values"]
                            tab, cell_part = rng.split("!", 1)
                            parent._write_range(tab, cell_part, vals)
                            total_rows += len(vals)
                        return {"spreadsheetId": spreadsheetId, "totalUpdatedRows": total_rows}

                return _FakeRequest(_run)

            def append(
                self,
                spreadsheetId: str,
                range: str,
                valueInputOption: str,
                insertDataOption: str,
                body: Dict[str, Any],
            ):
                def _run():
                    with parent._lock:
                        parent.call_counts["values_append"] += 1
                        tab, _ = range.split("!", 1)
                        grid = parent.tabs.setdefault(tab, [])
                        for row in body.get("values", []):
                            grid.append(list(row))
                        return {"spreadsheetId": spreadsheetId}

                return _FakeRequest(_run)

        class _Spreadsheets:
            def get(self, spreadsheetId: str, fields: str = ""):
                def _run():
                    with parent._lock:
                        parent.call_counts["get"] += 1
                        return {
                            "properties": {"title": parent.title},
                            "sheets": [
                                {"properties": {"sheetId": idx + 1, "title": name}}
                                for idx, name in enumerate(parent.tab_order)
                            ],
                        }

                return _FakeRequest(_run)

            def batchUpdate(self, spreadsheetId: str, body: Dict[str, Any]):
                def _run():
                    with parent._lock:
                        parent.call_counts["spreadsheets_batchUpdate"] += 1
                        for req in body.get("requests", []):
                            if "addSheet" in req:
                                title = req["addSheet"]["properties"]["title"]
                                if title not in parent.tabs:
                                    parent.tabs[title] = []
                                    parent.tab_order.append(title)
                        return {"spreadsheetId": spreadsheetId}

                return _FakeRequest(_run)

            def values(self):
                return _Values()

        return _Spreadsheets()

    @staticmethod
    def _slice_range(grid: List[List[Any]], cell_part: str) -> List[List[Any]]:
        if cell_part == "1:1":
            return [list(grid[0])] if grid else []
        m = re.match(r"^([A-Z]+)(\d+):([A-Z]+)(\d*)$", cell_part)
        if not m:
            return []
        c1, r1_s, c2, r2_s = m.groups()
        col_start = _a1_col_to_idx(c1)
        col_end = _a1_col_to_idx(c2)
        row_start = int(r1_s) - 1
        row_end = int(r2_s) if r2_s else len(grid)
        out: List[List[Any]] = []
        for r in range(row_start, min(row_end, len(grid))):
            row = grid[r]
            out.append(row[col_start : col_end + 1])
        return out

    def _write_range(self, tab: str, cell_part: str, values: List[List[Any]]) -> None:
        m = re.match(r"^([A-Z]+)(\d+):([A-Z]+)(\d+)$", cell_part)
        if not m:
            raise ValueError(f"Unsupported write range: {cell_part}")
        c1, r1_s, _c2, _r2_s = m.groups()
        col_start = _a1_col_to_idx(c1)
        row_start = int(r1_s) - 1
        grid = self.tabs.setdefault(tab, [])
        for r_offset, row_vals in enumerate(values):
            target_r = row_start + r_offset
            while len(grid) <= target_r:
                grid.append([])
            target_row = grid[target_r]
            needed_len = col_start + len(row_vals)
            if len(target_row) < needed_len:
                target_row.extend([""] * (needed_len - len(target_row)))
            for c_offset, val in enumerate(row_vals):
                target_row[col_start + c_offset] = val


def _make_adapter(chunk_size: int = 500):
    fake_service = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SPREADSHEET_ID", fake_service, write_chunk_size=chunk_size)
    bootstrap_spreadsheet(client)
    adapter = GoogleSheetsStorageAdapter(client)
    return fake_service, client, adapter


def test_parse_service_account_json_plain_and_base64():
    payload = {
        "type": "service_account",
        "client_email": "hicks-sheets@example.iam.gserviceaccount.com",
        "private_key": "-----BEGIN PRIVATE KEY-----\nFAKE\n-----END PRIVATE KEY-----\n",
    }
    raw = json.dumps(payload)
    b64 = base64.b64encode(raw.encode("utf-8")).decode("utf-8")

    assert parse_service_account_info(raw)["client_email"] == payload["client_email"]
    assert parse_service_account_info(b64)["client_email"] == payload["client_email"]

    with pytest.raises(GoogleSheetsConfigError):
        parse_service_account_info("")
    with pytest.raises(GoogleSheetsConfigError):
        parse_service_account_info("{not valid json")
    with pytest.raises(GoogleSheetsConfigError):
        parse_service_account_info(json.dumps({"client_email": "x@y.com"}))


def test_col_index_to_a1_mapping():
    assert col_index_to_a1(0) == "A"
    assert col_index_to_a1(25) == "Z"
    assert col_index_to_a1(26) == "AA"
    assert col_index_to_a1(51) == "AZ"


def test_bootstrap_creates_all_16_tabs_and_detects_header_drift():
    fake_service = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SPREADSHEET_ID", fake_service)

    report1 = bootstrap_spreadsheet(client)
    assert len(report1.created_tabs) == 16
    assert len(report1.initialized_headers) == 16
    assert fake_service.call_counts["spreadsheets_batchUpdate"] == 1
    assert fake_service.call_counts["values_batchUpdate"] == 1
    assert set(fake_service.tabs.keys()) == set(SHEET_SCHEMAS.keys())

    # Second run is idempotent
    report2 = bootstrap_spreadsheet(client)
    assert report2.created_tabs == []
    assert report2.initialized_headers == []
    assert len(report2.verified_existing_tabs) == 16

    # Header drift raises concurrency/schema error
    fake_service.tabs["CONFIG"][0][0] = "wrong_header"
    with pytest.raises(GoogleSheetsConcurrencyError):
        bootstrap_spreadsheet(client)


def test_batch_insert_dedup_chunking_and_schema_validation():
    fake_service, _, adapter = _make_adapter(chunk_size=100)

    # Invalid record rejected before calling API
    with pytest.raises(SchemaValidationError):
        adapter.insert_records("ORDERS", [{"amazon_order_id": "ORD-1"}])

    # Build 250 records + 2 intra-batch duplicates
    records = []
    for i in range(250):
        records.append(
            {
                "amazon_order_id": f"TEST_SYNTH_ORD_{i:04d}",
                "marketplace_id": "A21TJRUUN4KGV",
                "purchase_date_utc": "2026-12-10T10:00:00Z",
                "purchase_date_ist": "2026-12-10",
                "order_status": "Shipped",
                "fulfilment_channel": "AFN",
                "order_total_amount": 499.0 + i,
                "currency": "INR",
                "number_of_items_shipped": 1,
                "number_of_items_unshipped": 0,
                "source_updated_at": "2026-12-10T10:05:00Z",
            }
        )
    records.append(dict(records[0]))
    records.append(dict(records[1]))

    res1 = adapter.insert_records("ORDERS", records)
    assert res1.inserted_count == 250
    assert res1.skipped_count == 2
    # 250 rows with chunk_size=100 -> 3 append calls (NOT 250 row calls!)
    assert fake_service.call_counts["values_append"] == 3

    # Re-inserting existing orders skips all duplicates
    res2 = adapter.insert_records("ORDERS", records[:10])
    assert res2.inserted_count == 0
    assert res2.skipped_count == 10


def test_batch_upsert_update_and_get_by_id():
    fake_service, _, adapter = _make_adapter()

    adapter.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_HICKS-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "product_name": "Hicks Digital Thermometer DT-01",
                "landed_cost_inr": 95.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-10T08:00:00Z",
            }
        ],
    )

    # Upsert 1 existing (updated cost) + 1 new (unmapped exception queue)
    upsert_res = adapter.upsert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_HICKS-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "product_name": "Hicks Digital Thermometer DT-01",
                "landed_cost_inr": 102.5,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-11T08:00:00Z",
            },
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-BP-99",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-BP-99",
                "asin": "B00TEST099",
                "product_name": "Hicks BP Monitor",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "UNMAPPED",
                "source_updated_at": "2026-12-11T08:00:00Z",
            },
        ],
    )
    assert upsert_res.updated_count == 1
    assert upsert_res.inserted_count == 1

    fetched = adapter.get_record_by_id("SKU_MASTER", "SKU_AMAZON_IN_HICKS-DT-01")
    assert fetched is not None
    assert fetched["landed_cost_inr"] == 102.5
    assert adapter.get_record_by_id("SKU_MASTER", "NON_EXISTENT") is None

    # update_records ignores missing IDs and updates matched ones
    upd_res = adapter.update_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-BP-99",
                "internal_hicks_sku": "HICKS-BP-99",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-BP-99",
                "asin": "B00TEST099",
                "product_name": "Hicks BP Monitor",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-11T09:00:00Z",
            },
            {
                "master_record_id": "MISSING_KEY",
                "channel": "AMAZON_IN",
                "channel_sku": "X",
                "product_name": "X",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "UNMAPPED",
                "source_updated_at": "2026-12-11T09:00:00Z",
            },
        ],
    )
    assert upd_res.updated_count == 1
    assert upd_res.skipped_count == 1
    assert len(adapter.get_records("SKU_MASTER")) == 2


def test_checkpoints_analytics_filtering_and_rw_verifier():
    _, _, adapter = _make_adapter()

    assert adapter.get_sync_checkpoint("orders") is None
    adapter.update_sync_checkpoint("orders", "2026-12-11T07:30:00Z", updated_by="cron")
    assert adapter.get_sync_checkpoint("orders") == "2026-12-11T07:30:00Z"

    adapter.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": "2026-12-08__AMZ-DT-01",
                "date_ist": "2026-12-08",
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 10,
                "ordered_product_sales_inr": 2500.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-09T00:00:00Z",
            },
            {
                "daily_sales_uid": "2026-12-10__AMZ-DT-01",
                "date_ist": "2026-12-10",
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 20,
                "ordered_product_sales_inr": 5000.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-11T00:00:00Z",
            },
            {
                "daily_sales_uid": "2026-12-11__AMZ-BP-99",
                "date_ist": "2026-12-11",
                "seller_sku": "AMZ-BP-99",
                "ordered_units": 5,
                "ordered_product_sales_inr": 7500.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-11T10:00:00Z",
            },
        ],
    )

    window = adapter.get_analytics_data(
        "DAILY_SALES", start_date="2026-12-09", end_date="2026-12-11"
    )
    assert len(window) == 2

    sku_window = adapter.get_analytics_data(
        "DAILY_SALES",
        start_date="2026-12-09",
        end_date="2026-12-11",
        filters={"seller_sku": "AMZ-DT-01"},
    )
    assert len(sku_window) == 1
    assert sku_window[0]["ordered_units"] == 20

    rw = verify_read_write_access(adapter)
    assert rw["verified"] is True


def test_quota_retry_succeeds_then_raises_quota_error_when_exhausted():
    fake_service = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SPREADSHEET_ID", fake_service)

    attempts = {"count": 0}
    http_429 = HttpError(resp=SimpleNamespace(status=429, reason="Too Many Requests"), content=b"{}")

    def flaky_op():
        attempts["count"] += 1
        if attempts["count"] < 3:
            raise http_429
        return "recovered"

    with patch("time.sleep", return_value=None):
        assert client._execute_with_retry("flaky_op", flaky_op) == "recovered"
    assert attempts["count"] == 3

    def always_429():
        raise http_429

    with patch("time.sleep", return_value=None):
        with pytest.raises(GoogleSheetsQuotaError):
            client._execute_with_retry("always_429", always_429)


def test_concurrent_upserts_preserve_uniqueness():
    _, _, adapter = _make_adapter()
    errors: List[Exception] = []

    def worker(worker_id: int):
        try:
            batch = [
                {
                    "config_key": f"concurrent:key_{worker_id}_{i}",
                    "config_group": "SYSTEM",
                    "config_value": f"v_{worker_id}_{i}",
                    "value_type": "STRING",
                    "updated_by": f"worker_{worker_id}",
                    "source_updated_at": "2026-12-11T10:00:00Z",
                }
                for i in range(10)
            ]
            adapter.upsert_records("CONFIG", batch)
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(w,)) for w in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    all_rows = adapter.get_records("CONFIG")
    keys = [r["config_key"] for r in all_rows]
    assert len(keys) == 40
    assert len(set(keys)) == 40
