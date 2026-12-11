"""Phase 4 Amazon Reports API, Orders sync, and Daily Sales verification tests."""

from __future__ import annotations

import gzip
import json
from typing import Any, Dict, List

import httpx
import pytest

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.exceptions import AmazonSPAPIError
from app.integrations.amazon.lwa import LWATokenManager
from app.integrations.amazon.reports import AmazonReportsEngine
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.services.orders_sync import OrdersSyncService
from app.services.sales_aggregator import DailySalesAggregator
from app.services.time_utils import utc_to_ist_date
from tests.test_phase2_google_sheets import FakeGoogleSheetsService


def _make_storage() -> GoogleSheetsStorageAdapter:
    fake_sheets = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SHEET", fake_sheets)
    bootstrap_spreadsheet(client)
    return GoogleSheetsStorageAdapter(client)


def test_utc_to_ist_date_rollover():
    # 20:00 UTC on Dec 10 is 01:30 IST on Dec 11
    assert utc_to_ist_date("2026-12-10T20:00:00Z") == "2026-12-11"
    assert utc_to_ist_date("2026-12-10T18:29:59Z") == "2026-12-10"


def test_reports_engine_lifecycle_gzip_tsv_dedup_and_fatal_handling():
    storage = _make_storage()
    poll_counter = {"count": 0}
    create_calls = {"count": 0}

    sample_tsv = (
        "amazon-order-id\tpurchase-date\tlast-updated-date\torder-status\t"
        "fulfillment-channel\tsku\tasin\tquantity\titem-price\titem-tax\t"
        "shipping-price\titem-promotion-discount\tcurrency\tproduct-name\torder-item-id\n"
        "408-0000001-0000001\t2026-12-10T10:00:00Z\t2026-12-10T11:00:00Z\tShipped\t"
        "AFN\tAMZ-DT-01\tB00TEST001\t2\t600.00\t0.00\t0.00\t50.00\tINR\tHicks Digital Thermometer\tITEM1\n"
    )
    gzipped_tsv = gzip.compress(sample_tsv.encode("utf-8"))

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|RPT", "expires_in": 3600})
        if request.method == "POST" and url.endswith("/reports/2021-06-30/reports"):
            create_calls["count"] += 1
            body = json.loads(request.content.decode("utf-8"))
            if body.get("dataStartTime") == "FATAL_CASE":
                return httpx.Response(202, json={"reportId": "RPT_FATAL_1"})
            return httpx.Response(202, json={"reportId": "RPT_OK_1"})
        if url.endswith("/reports/2021-06-30/reports/RPT_OK_1"):
            poll_counter["count"] += 1
            if poll_counter["count"] == 1:
                return httpx.Response(200, json={"processingStatus": "IN_PROGRESS"})
            return httpx.Response(
                200,
                json={"processingStatus": "DONE", "reportDocumentId": "DOC_OK_1"},
            )
        if url.endswith("/reports/2021-06-30/reports/RPT_FATAL_1"):
            return httpx.Response(200, json={"processingStatus": "FATAL"})
        if url.endswith("/reports/2021-06-30/documents/DOC_OK_1"):
            return httpx.Response(
                200,
                json={
                    "reportDocumentId": "DOC_OK_1",
                    "url": "https://s3.eu-west-1.amazonaws.com/fake-bucket/doc1.gz",
                    "compressionAlgorithm": "GZIP",
                },
            )
        return httpx.Response(404)

    def dl_handler(request: httpx.Request) -> httpx.Response:
        # Ensure LWA token is NOT sent to pre-signed S3 download URL
        assert "x-amz-access-token" not in {k.lower() for k in request.headers.keys()}
        return httpx.Response(200, content=gzipped_tsv)

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(dl_handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)

    # Deduplication check: requesting same window twice creates only 1 report job
    job1 = engine.request_report(
        "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL",
        data_start_time="2026-12-01T00:00:00Z",
        data_end_time="2026-12-10T23:59:59Z",
    )
    job2 = engine.request_report(
        "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL",
        data_start_time="2026-12-01T00:00:00Z",
        data_end_time="2026-12-10T23:59:59Z",
    )
    assert job1["report_job_uid"] == job2["report_job_uid"]
    assert create_calls["count"] == 1

    # Full orders report sync
    svc = OrdersSyncService(sp, storage, reports_engine=engine)
    summary = svc.sync_orders_from_report(
        data_start_time="2026-12-01T00:00:00Z",
        data_end_time="2026-12-10T23:59:59Z",
        poll_interval_seconds=0.0,
    )
    assert summary.orders_inserted == 1
    assert summary.items_inserted == 1
    saved_job = storage.get_record_by_id("REPORT_JOBS", job1["report_job_uid"])
    assert saved_job["local_pipeline_status"] == "WRITTEN"
    assert saved_job["rows_written"] == 2

    # FATAL report failure marks REPORT_JOBS FAILED and increments retry_count
    with pytest.raises(AmazonSPAPIError):
        engine.run_report_pipeline(
            "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL",
            data_start_time="FATAL_CASE",
            data_end_time="2026-12-10T23:59:59Z",
            poll_interval_seconds=0.0,
        )
    fatal_job = storage.get_record_by_id(
        "REPORT_JOBS",
        "GET_FLAT_FILE_ALL_ORDERS_DATA_BY_ORDER_DATE_GENERAL__RPT_FATAL_1",
    )
    assert fatal_job["local_pipeline_status"] == "FAILED"
    assert fatal_job["retry_count"] == 1


def test_orders_api_incremental_sync_pii_stripping_and_idempotency():
    storage = _make_storage()

    # Pre-seed SKU_MASTER with one mapped SKU and one unmapped SKU
    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "product_name": "Hicks Digital Thermometer",
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-01T00:00:00Z",
            }
        ],
    )

    api_state = {"order_status": "Unshipped", "qty_shipped": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|ORD", "expires_in": 3600})
        if "/orders/v0/orders?" in url:
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "Orders": [
                            {
                                "AmazonOrderId": "408-1111111-2222222",
                                "MarketplaceId": "A21TJRUUN4KGV",
                                "PurchaseDate": "2026-12-10T20:00:00Z",  # 2026-12-11 IST!
                                "LastUpdateDate": "2026-12-10T21:00:00Z",
                                "OrderStatus": api_state["order_status"],
                                "FulfillmentChannel": "AFN",
                                "SalesChannel": "Amazon.in",
                                "OrderTotal": {"Amount": "798.00", "CurrencyCode": "INR"},
                                "NumberOfItemsShipped": api_state["qty_shipped"],
                                "NumberOfItemsUnshipped": 2 - api_state["qty_shipped"],
                                "BuyerInfo": {"BuyerEmail": "pii@example.com", "BuyerName": "Secret Buyer"},
                                "ShippingAddress": {
                                    "Name": "Secret Recipient",
                                    "AddressLine1": "123 Private Street",
                                    "City": "Aligarh",
                                    "StateOrRegion": "UTTAR PRADESH",
                                    "PostalCode": "202001",
                                },
                            }
                        ]
                    }
                },
            )
        if "/orders/v0/orders/408-1111111-2222222/orderItems" in url:
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "OrderItems": [
                            {
                                "OrderItemId": "OI-1",
                                "SellerSKU": "AMZ-DT-01",
                                "ASIN": "B00TEST001",
                                "Title": "Hicks Digital Thermometer",
                                "QuantityOrdered": 2,
                                "QuantityShipped": api_state["qty_shipped"],
                                "ItemPrice": {"Amount": "798.00", "CurrencyCode": "INR"},
                                "PromotionDiscount": {"Amount": "0.00", "CurrencyCode": "INR"},
                            }
                        ]
                    }
                },
            )
        return httpx.Response(404)

    sp_http = httpx.Client(transport=httpx.MockTransport(handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    svc = OrdersSyncService(sp, storage)

    # Run 1: Inserts 1 order + 1 item
    res1 = svc.sync_orders_incremental(triggered_by="admin@hicksindia.local")
    assert res1.orders_inserted == 1
    assert res1.items_inserted == 1
    assert storage.get_sync_checkpoint("orders_api") == "2026-12-10T21:00:00Z"

    order_row = storage.get_record_by_id("ORDERS", "408-1111111-2222222")
    assert order_row["purchase_date_ist"] == "2026-12-11"
    assert order_row["ship_city"] == "Aligarh"
    assert "pii@example.com" not in (order_row["raw_json"] or "")
    assert "Secret Buyer" not in (order_row["raw_json"] or "")
    assert "123 Private Street" not in (order_row["raw_json"] or "")

    item_row = storage.get_record_by_id("ORDER_ITEMS", "408-1111111-2222222__OI-1")
    assert item_row["internal_hicks_sku"] == "HICKS-DT-01"

    # Run 2: Order transitions to Shipped -> updates in-place with zero duplicates
    api_state["order_status"] = "Shipped"
    api_state["qty_shipped"] = 2
    res2 = svc.sync_orders_incremental(triggered_by="cron")
    assert res2.orders_inserted == 0
    assert res2.orders_updated == 1
    assert res2.items_inserted == 0
    assert res2.items_updated == 1
    assert len(storage.get_records("ORDERS")) == 1
    assert len(storage.get_records("SYNC_LOGS")) == 2


def test_daily_sales_aggregator_ordered_shipped_cancelled_refunds_and_traffic():
    storage = _make_storage()

    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "product_name": "Hicks Digital Thermometer",
                "category": "Thermometers",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-01T00:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "ORDER_ITEMS",
        [
            {
                "order_item_uid": "ORD1__1",
                "amazon_order_id": "ORD1",
                "order_item_id": "1",
                "purchase_date_ist": "2026-12-10",
                "order_status": "Shipped",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "quantity_ordered": 3,
                "quantity_shipped": 3,
                "item_price_amount": 900.0,
                "promotion_discount_amount": 50.0,
                "currency": "INR",
                "source_updated_at": "2026-12-10T10:00:00Z",
            },
            {
                "order_item_uid": "ORD2__1",
                "amazon_order_id": "ORD2",
                "order_item_id": "1",
                "purchase_date_ist": "2026-12-10",
                "order_status": "Pending",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "quantity_ordered": 1,
                "quantity_shipped": 0,
                "item_price_amount": 300.0,
                "promotion_discount_amount": 0.0,
                "currency": "INR",
                "source_updated_at": "2026-12-10T12:00:00Z",
            },
            {
                "order_item_uid": "ORD3__1",
                "amazon_order_id": "ORD3",
                "order_item_id": "1",
                "purchase_date_ist": "2026-12-10",
                "order_status": "Canceled",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "quantity_ordered": 2,
                "quantity_shipped": 0,
                "item_price_amount": 600.0,
                "promotion_discount_amount": 0.0,
                "currency": "INR",
                "source_updated_at": "2026-12-10T13:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "REFUNDS",
        [
            {
                "refund_uid": "REF_1",
                "amazon_order_id": "ORD0",
                "posted_date_utc": "2026-12-10T09:00:00Z",
                "posted_date_ist": "2026-12-10",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "refund_quantity": 1,
                "principal_refund_inr": 300.0,
                "currency": "INR",
                "source_updated_at": "2026-12-10T09:00:00Z",
            }
        ],
    )

    aggregator = DailySalesAggregator(storage)
    res = aggregator.rebuild_daily_sales(
        start_date="2026-12-10",
        end_date="2026-12-10",
        traffic_by_date_asin={"2026-12-10__B00TEST001": {"sessions": 80, "page_views": 120}},
    )
    assert res.inserted_count == 1

    daily = storage.get_record_by_id("DAILY_SALES", "2026-12-10__AMZ-DT-01")
    assert daily is not None
    assert daily["ordered_units"] == 4
    assert daily["shipped_units"] == 3
    assert daily["cancelled_units"] == 2
    assert daily["order_count"] == 2
    assert daily["ordered_product_sales_inr"] == 1200.0
    assert daily["shipped_product_sales_inr"] == 900.0
    assert daily["discount_amount_inr"] == 50.0
    assert daily["refund_units"] == 1
    assert daily["refund_amount_inr"] == 300.0
    assert daily["asp_inr"] == 300.0
    assert daily["sessions"] == 80
    assert daily["unit_session_pct"] == 5.0
    assert daily["data_source"] == "MERGED"
