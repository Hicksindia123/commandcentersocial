"""Phase 5 verification tests: Listings, Inventory, Returns, Refunds & Settlements."""

from __future__ import annotations

import gzip
from datetime import datetime, timedelta, timezone

import httpx

from app.integrations.amazon.client import AmazonSPAPIClient
from app.integrations.amazon.lwa import LWATokenManager
from app.integrations.amazon.reports import AmazonReportsEngine
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.services.inventory_sync import InventorySyncService, classify_stockout_risk
from app.services.listings_sync import ListingsSyncService
from app.services.returns_sync import ReturnsSyncService
from app.services.settlements_sync import SettlementsSyncService
from tests.test_phase2_google_sheets import FakeGoogleSheetsService


def _make_storage() -> GoogleSheetsStorageAdapter:
    fake_sheets = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SHEET", fake_sheets)
    bootstrap_spreadsheet(client)
    return GoogleSheetsStorageAdapter(client)


def test_listings_sync_preserves_mapped_skus_and_queues_unmapped_exceptions():
    storage = _make_storage()

    # Pre-seed an admin-mapped SKU with landed cost
    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00TEST001",
                "product_name": "Hicks Digital Thermometer DT-01",
                "landed_cost_inr": 110.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-01T00:00:00Z",
            }
        ],
    )

    listings_tsv = (
        "item-name\tseller-sku\tasin1\tprice\tquantity\topen-date\tfulfillment-channel\tstatus\n"
        "Hicks Digital Thermometer DT-01\tAMZ-DT-01\tB00TEST001\t299.00\t\t2024-01-15\tAMAZON_IN\tActive\n"
        "Hicks Digital Thermometer DT-01 Pack\tAMZ-DT-01-PK2\tB00TEST002\t549.00\t45\t2025-05-01\tDEFAULT\tActive\n"
    )
    gz = gzip.compress(listings_tsv.encode("utf-8"))

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|LST", "expires_in": 3600})
        if request.method == "POST" and url.endswith("/reports/2021-06-30/reports"):
            return httpx.Response(202, json={"reportId": "RPT_LST_1"})
        if url.endswith("/reports/2021-06-30/reports/RPT_LST_1"):
            return httpx.Response(200, json={"processingStatus": "DONE", "reportDocumentId": "DOC_LST_1"})
        if url.endswith("/reports/2021-06-30/documents/DOC_LST_1"):
            return httpx.Response(
                200,
                json={"url": "https://s3.fake/listings.gz", "compressionAlgorithm": "GZIP"},
            )
        if "/catalog/2022-04-01/items/B00TEST001" in url:
            return httpx.Response(
                200,
                json={
                    "summaries": [{"brand": "HICKS", "websiteDisplayGroupName": "Health"}],
                    "productTypes": [{"productType": "THERMOMETER"}],
                },
            )
        if "/catalog/2022-04-01/items/B00TEST002" in url:
            return httpx.Response(403, json={"errors": [{"code": "Unauthorized"}]})
        return httpx.Response(404)

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=gz)))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)

    svc = ListingsSyncService(sp, storage, reports_engine=engine)
    summary = svc.sync_listings(enrich_catalog=True, poll_interval_seconds=0.0)

    assert summary.listings_fetched == 2
    assert summary.listings_inserted == 2
    assert summary.new_unmapped_skus == 1
    assert summary.alerts_created == 1

    # Mapped SKU retains admin landed cost and internal_hicks_sku
    mapped = storage.get_record_by_id("SKU_MASTER", "SKU_AMAZON_IN_AMZ-DT-01")
    assert mapped["internal_hicks_sku"] == "HICKS-DT-01"
    assert mapped["landed_cost_inr"] == 110.0

    # Similar title was NOT auto-merged -> placed in Exception Queue
    unmapped = storage.get_record_by_id("SKU_MASTER", "SKU_AMAZON_IN_AMZ-DT-01-PK2")
    assert unmapped is not None
    assert unmapped["mapping_status"] == "UNMAPPED"
    assert unmapped["internal_hicks_sku"] is None


def test_inventory_sync_velocity_doi_ageing_and_stockout_alerts():
    storage = _make_storage()

    # Seed 30d sales: 150 units in last 30 days -> 5.0 units/day velocity
    recent_date = (datetime.now(timezone.utc) - timedelta(days=3)).strftime("%Y-%m-%d")
    storage.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": f"{recent_date}__AMZ-DT-01",
                "date_ist": recent_date,
                "seller_sku": "AMZ-DT-01",
                "ordered_units": 150,
                "ordered_product_sales_inr": 45000.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-10T00:00:00Z",
            }
        ],
    )
    # Seed 1 MFN listing with quantity attribute
    storage.insert_records(
        "LISTINGS",
        [
            {
                "seller_sku": "AMZ-MFN-01",
                "asin": "B00MFN01",
                "product_title": "Hicks Nebulizer MFN",
                "listing_status": "ACTIVE",
                "fulfilment_channel": "MFN",
                "attributes_json": '{"mfn_quantity": "25"}',
                "source_updated_at": "2026-12-10T00:00:00Z",
            }
        ],
    )

    ageing_tsv = (
        "sku\tinv-age-0-to-90-days\tinv-age-91-to-180-days\tinv-age-181-to-270-days\t"
        "inv-age-271-to-365-days\tinv-age-365-plus-days\n"
        "AMZ-DT-01\t15\t5\t0\t0\t0\n"
    )
    gz_age = gzip.compress(ageing_tsv.encode("utf-8"))

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|INV", "expires_in": 3600})
        if "/fba/inventory/v1/summaries" in url:
            nt = request.url.params.get("nextToken")
            if not nt:
                return httpx.Response(
                    200,
                    json={
                        "payload": {
                            "inventorySummaries": [
                                {
                                    "sellerSku": "AMZ-DT-01",
                                    "fnSku": "X001",
                                    "asin": "B00TEST001",
                                    "lastUpdatedTime": "2026-12-11T06:00:00Z",
                                    "inventoryDetails": {
                                        "fulfillableQuantity": 20,  # 20 / 5.0 = 4.0 days -> CRITICAL!
                                        "reservedQuantity": {"totalReservedQuantity": 3},
                                        "inboundWorkingQuantity": 10,
                                        "inboundShippedQuantity": 30,
                                        "inboundReceivingQuantity": 0,
                                        "unfulfillableQuantity": {"totalUnfulfillableQuantity": 1},
                                    },
                                }
                            ]
                        },
                        "pagination": {"nextToken": "PAGE_2"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "inventorySummaries": [
                            {
                                "sellerSku": "AMZ-SLOW-02",
                                "fnSku": "X002",
                                "asin": "B00SLOW02",
                                "inventoryDetails": {
                                    "fulfillableQuantity": 100,
                                    "reservedQuantity": {"totalReservedQuantity": 0},
                                    "unfulfillableQuantity": {"totalUnfulfillableQuantity": 0},
                                },
                            }
                        ]
                    }
                },
            )
        if request.method == "POST" and url.endswith("/reports/2021-06-30/reports"):
            return httpx.Response(202, json={"reportId": "RPT_AGE_1"})
        if url.endswith("/reports/2021-06-30/reports/RPT_AGE_1"):
            return httpx.Response(200, json={"processingStatus": "DONE", "reportDocumentId": "DOC_AGE_1"})
        if url.endswith("/reports/2021-06-30/documents/DOC_AGE_1"):
            return httpx.Response(
                200,
                json={"url": "https://s3.fake/ageing.gz", "compressionAlgorithm": "GZIP"},
            )
        return httpx.Response(404)

    assert classify_stockout_risk(0, 2.0) == (0.0, "CRITICAL")
    assert classify_stockout_risk(50, 5.0) == (10.0, "HIGH")
    assert classify_stockout_risk(100, 5.0) == (20.0, "MODERATE")
    assert classify_stockout_risk(200, 5.0) == (40.0, "HEALTHY")
    assert classify_stockout_risk(10, 0.0) == (None, "NO_SALES")

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=gz_age)))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)

    svc = InventorySyncService(sp, storage, reports_engine=engine)
    summary = svc.sync_inventory(include_ageing=True)

    assert summary.skus_synced == 3  # 2 FBA + 1 MFN
    assert summary.critical_or_high_alerts == 1

    dt_inv = storage.get_record_by_id("INVENTORY", "AMZ-DT-01__AFN")
    assert dt_inv["available_qty"] == 20
    assert dt_inv["avg_daily_sales_30d"] == 5.0
    assert dt_inv["estimated_doi_days"] == 4.0
    assert dt_inv["stockout_risk_level"] == "CRITICAL"
    assert dt_inv["age_0_90_days_qty"] == 15

    slow_inv = storage.get_record_by_id("INVENTORY", "AMZ-SLOW-02__AFN")
    assert slow_inv["stockout_risk_level"] == "NO_SALES"

    mfn_inv = storage.get_record_by_id("INVENTORY", "AMZ-MFN-01__MFN")
    assert mfn_inv["available_qty"] == 25


def test_returns_and_refunds_sync_with_high_return_alert():
    storage = _make_storage()
    recent_date = (datetime.now(timezone.utc) - timedelta(days=2)).strftime("%Y-%m-%d")
    recent_iso = f"{recent_date}T10:00:00Z"

    storage.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": f"{recent_date}__AMZ-BP-01",
                "date_ist": recent_date,
                "seller_sku": "AMZ-BP-01",
                "ordered_units": 20,
                "ordered_product_sales_inr": 20000.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": recent_iso,
            }
        ],
    )

    returns_tsv = (
        "return-date\torder-id\tsku\tasin\tquantity\tfulfillment-center-id\t"
        "detailed-disposition\treason\tstatus\tlicense-plate-number\n"
        f"{recent_iso}\t408-999-001\tAMZ-BP-01\tB00BP01\t3\tDEL4\tCUSTOMER_DAMAGED\tDEFECTIVE_ITEM\tUnit returned\tLPN1\n"
    )
    gz_ret = gzip.compress(returns_tsv.encode("utf-8"))

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|RET", "expires_in": 3600})
        if request.method == "POST" and url.endswith("/reports/2021-06-30/reports"):
            return httpx.Response(202, json={"reportId": "RPT_RET_1"})
        if url.endswith("/reports/2021-06-30/reports/RPT_RET_1"):
            return httpx.Response(200, json={"processingStatus": "DONE", "reportDocumentId": "DOC_RET_1"})
        if url.endswith("/reports/2021-06-30/documents/DOC_RET_1"):
            return httpx.Response(
                200,
                json={"url": "https://s3.fake/returns.gz", "compressionAlgorithm": "GZIP"},
            )
        if "/finances/v0/financialEvents" in url:
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "FinancialEvents": {
                            "RefundEventList": [
                                {
                                    "AmazonOrderId": "408-999-001",
                                    "PostedDate": recent_iso,
                                    "ShipmentItemAdjustmentList": [
                                        {
                                            "SellerSKU": "AMZ-BP-01",
                                            "OrderItemAdjustmentId": "OIA1",
                                            "QuantityShipped": 1,
                                            "ItemChargeAdjustmentList": [
                                                {"ChargeType": "Principal", "ChargeAmount": {"CurrencyAmount": -1000.0}},
                                                {"ChargeType": "Tax", "ChargeAmount": {"CurrencyAmount": -180.0}},
                                            ],
                                            "ItemFeeAdjustmentList": [
                                                {"FeeType": "Commission", "FeeAmount": {"CurrencyAmount": 120.0}},
                                                {"FeeType": "RefundCommission", "FeeAmount": {"CurrencyAmount": -24.0}},
                                            ],
                                        }
                                    ],
                                }
                            ]
                        }
                    }
                },
            )
        return httpx.Response(404)

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=gz_ret)))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)

    svc = ReturnsSyncService(sp, storage, reports_engine=engine)
    ret_summary = svc.sync_returns_report(high_return_threshold_pct=10.0, poll_interval_seconds=0.0)
    assert ret_summary.returns_inserted == 1
    assert ret_summary.high_return_alerts == 1  # 3 / 20 = 15% >= 10%

    ref_summary = svc.sync_refunds_from_finances()
    assert ref_summary.refunds_inserted == 1
    refund_rows = storage.get_records("REFUNDS")
    assert refund_rows[0]["principal_refund_inr"] == 1000.0
    assert refund_rows[0]["commission_refund_inr"] == 120.0
    assert refund_rows[0]["refund_admin_fee_inr"] == 24.0
    assert refund_rows[0]["net_refund_impact_inr"] == -1084.0


def test_settlements_sync_reconciliation_matched_and_variance():
    storage = _make_storage()

    # Report 1: MATCHED (1000 - 150 - 80 = 770.00 == total-amount 770.00)
    # Report 2: VARIANCE_FOUND (stated 500.00 vs computed 450.00)
    v2_tsv_matched = (
        "settlement-id\tsettlement-start-date\tsettlement-end-date\tdeposit-date\ttotal-amount\tcurrency\t"
        "transaction-type\torder-id\tposted-date-time\tsku\tamount-type\tamount-description\tamount\tquantity-purchased\n"
        "SET_1001\t2026-12-01T00:00:00Z\t2026-12-07T23:59:59Z\t2026-12-09T06:00:00Z\t770.00\tINR\t\t\t\t\t\t\t\t\n"
        "SET_1001\t2026-12-01T00:00:00Z\t2026-12-07T23:59:59Z\t2026-12-09T06:00:00Z\t770.00\tINR\tOrder\t408-1\t2026-12-02T10:00:00Z\tAMZ-DT-01\tItemPrice\tPrincipal\t1000.00\t2\n"
        "SET_1001\t2026-12-01T00:00:00Z\t2026-12-07T23:59:59Z\t2026-12-09T06:00:00Z\t770.00\tINR\tOrder\t408-1\t2026-12-02T10:00:00Z\tAMZ-DT-01\tItemFees\tCommission\t-150.00\t2\n"
        "SET_1001\t2026-12-01T00:00:00Z\t2026-12-07T23:59:59Z\t2026-12-09T06:00:00Z\t770.00\tINR\tOrder\t408-1\t2026-12-02T10:00:00Z\tAMZ-DT-01\tItemFees\tFBAPerUnitFulfillmentFee\t-80.00\t2\n"
    )
    v2_tsv_variance = (
        "settlement-id\tsettlement-start-date\tsettlement-end-date\tdeposit-date\ttotal-amount\tcurrency\t"
        "transaction-type\torder-id\tposted-date-time\tsku\tamount-type\tamount-description\tamount\tquantity-purchased\n"
        "SET_1002\t2026-12-08T00:00:00Z\t2026-12-10T23:59:59Z\t2026-12-11T06:00:00Z\t500.00\tINR\tOrder\t408-2\t2026-12-09T10:00:00Z\tAMZ-DT-01\tItemPrice\tPrincipal\t450.00\t1\n"
    )

    def sp_handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "api.amazon.com" in url:
            return httpx.Response(200, json={"access_token": "Atza|SET", "expires_in": 3600})
        if request.method == "GET" and "/reports/2021-06-30/reports?" in url:
            return httpx.Response(
                200,
                json={
                    "reports": [
                        {"reportId": "R_SET_1", "reportDocumentId": "D_SET_1"},
                        {"reportId": "R_SET_2", "reportDocumentId": "D_SET_2"},
                    ]
                },
            )
        if url.endswith("/reports/2021-06-30/documents/D_SET_1"):
            return httpx.Response(200, json={"url": "https://s3.fake/set1.tsv"})
        if url.endswith("/reports/2021-06-30/documents/D_SET_2"):
            return httpx.Response(200, json={"url": "https://s3.fake/set2.tsv"})
        return httpx.Response(404)

    def dl_handler(request: httpx.Request) -> httpx.Response:
        if "set1.tsv" in str(request.url):
            return httpx.Response(200, text=v2_tsv_matched)
        return httpx.Response(200, text=v2_tsv_variance)

    sp_http = httpx.Client(transport=httpx.MockTransport(sp_handler))
    dl_http = httpx.Client(transport=httpx.MockTransport(dl_handler))
    mgr = LWATokenManager("cid", "csec", "Atzr|ref", http_client=sp_http)
    sp = AmazonSPAPIClient(mgr, http_client=sp_http, sleeper=lambda _s: None)
    engine = AmazonReportsEngine(sp, storage, download_client=dl_http, sleeper=lambda _s: None)

    svc = SettlementsSyncService(sp, storage, reports_engine=engine)
    summaries = svc.sync_settlements_via_report_list()
    assert len(summaries) == 2

    s1 = storage.get_record_by_id("SETTLEMENTS", "SET_1001")
    assert s1["gross_sales_amount_inr"] == 1000.0
    assert s1["total_commission_inr"] == -150.0
    assert s1["total_fulfilment_fees_inr"] == -80.0
    assert s1["net_settlement_amount_inr"] == 770.0
    assert s1["reconciliation_status"] == "MATCHED"

    s2 = storage.get_record_by_id("SETTLEMENTS", "SET_1002")
    assert s2["reconciliation_status"] == "VARIANCE_FOUND"

    # Re-running skips already WRITTEN settlement reports (preserves history)
    summaries_2 = svc.sync_settlements_via_report_list()
    assert summaries_2 == []
    assert len(storage.get_records("SETTLEMENT_DETAILS")) == 4
