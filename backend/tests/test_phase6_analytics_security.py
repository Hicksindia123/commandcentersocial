"""Phase 6 verification tests: Analytics, Profitability, Date Filters, Auth & RBAC."""

from __future__ import annotations

from datetime import date

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.analytics.date_ranges import resolve_date_window
from app.core.config import Settings, get_settings
from app.core.security import hash_password
from app.integrations.google_sheets.adapter import GoogleSheetsStorageAdapter
from app.integrations.google_sheets.bootstrap import bootstrap_spreadsheet
from app.integrations.google_sheets.client import GoogleSheetsClient
from app.main import create_app
from app.storage.factory import get_storage_adapter
from tests.test_phase2_google_sheets import FakeGoogleSheetsService


def _seed_analytics_storage() -> GoogleSheetsStorageAdapter:
    fake = FakeGoogleSheetsService()
    client = GoogleSheetsClient("TEST_SHEET", fake)
    bootstrap_spreadsheet(client)
    storage = GoogleSheetsStorageAdapter(client)

    storage.insert_records(
        "SKU_MASTER",
        [
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-DT-01",
                "internal_hicks_sku": "HICKS-DT-01",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-DT-01",
                "asin": "B00DT01",
                "product_name": "Hicks Digital Thermometer",
                "category": "Thermometers",
                "landed_cost_inr": 100.0,
                "packaging_cost_inr": 10.0,
                "other_unit_cost_inr": 5.0,
                "cost_source": "MANUAL_ADMIN",
                "product_status": "ACTIVE",
                "mapping_status": "MAPPED",
                "source_updated_at": "2026-12-01T00:00:00Z",
            },
            {
                "master_record_id": "SKU_AMAZON_IN_AMZ-BP-02",
                "channel": "AMAZON_IN",
                "channel_sku": "AMZ-BP-02",
                "asin": "B00BP02",
                "product_name": "Hicks BP Monitor",
                "category": "BP Monitors",
                "cost_source": "UNSET",
                "product_status": "ACTIVE",
                "mapping_status": "UNMAPPED",
                "source_updated_at": "2026-12-01T00:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "DAILY_SALES",
        [
            {
                "daily_sales_uid": "2026-12-05__AMZ-DT-01",
                "date_ist": "2026-12-05",
                "seller_sku": "AMZ-DT-01",
                "asin": "B00DT01",
                "category": "Thermometers",
                "ordered_units": 10,
                "shipped_units": 10,
                "cancelled_units": 0,
                "order_count": 8,
                "ordered_product_sales_inr": 3000.0,
                "shipped_product_sales_inr": 3000.0,
                "discount_amount_inr": 100.0,
                "refund_units": 1,
                "refund_amount_inr": 300.0,
                "asp_inr": 300.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-05T23:00:00Z",
            },
            {
                "daily_sales_uid": "2026-12-06__AMZ-BP-02",
                "date_ist": "2026-12-06",
                "seller_sku": "AMZ-BP-02",
                "asin": "B00BP02",
                "category": "BP Monitors",
                "ordered_units": 5,
                "shipped_units": 5,
                "cancelled_units": 0,
                "order_count": 5,
                "ordered_product_sales_inr": 5000.0,
                "shipped_product_sales_inr": 5000.0,
                "discount_amount_inr": 0.0,
                "refund_units": 0,
                "refund_amount_inr": 0.0,
                "asp_inr": 1000.0,
                "data_source": "ORDERS_AGG",
                "source_updated_at": "2026-12-06T23:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "SETTLEMENTS",
        [
            {
                "settlement_id": "SET_01",
                "settlement_start_date_utc": "2026-12-01T00:00:00Z",
                "settlement_end_date_utc": "2026-12-07T23:59:59Z",
                "processing_status": "CLOSED",
                "gross_sales_amount_inr": 3000.0,
                "total_refunds_inr": -300.0,
                "total_commission_inr": -300.0,
                "total_fulfilment_fees_inr": -200.0,
                "total_other_fees_inr": 0.0,
                "total_reimbursements_inr": 0.0,
                "total_adjustments_inr": 0.0,
                "net_settlement_amount_inr": 2200.0,
                "currency": "INR",
                "reconciliation_status": "MATCHED",
                "source_updated_at": "2026-12-08T00:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "SETTLEMENT_DETAILS",
        [
            {
                "settlement_line_uid": "STL_1",
                "settlement_id": "SET_01",
                "transaction_type": "Order",
                "seller_sku": "AMZ-DT-01",
                "posted_date_utc": "2026-12-05T10:00:00Z",
                "posted_date_ist": "2026-12-05",
                "amount_type": "ItemFees",
                "amount_description": "Commission",
                "amount_inr": -300.0,
                "currency": "INR",
                "source_updated_at": "2026-12-05T10:00:00Z",
            },
            {
                "settlement_line_uid": "STL_2",
                "settlement_id": "SET_01",
                "transaction_type": "Order",
                "seller_sku": "AMZ-DT-01",
                "posted_date_utc": "2026-12-05T10:00:00Z",
                "posted_date_ist": "2026-12-05",
                "amount_type": "ItemFees",
                "amount_description": "FBAPerUnitFulfillmentFee",
                "amount_inr": -200.0,
                "currency": "INR",
                "source_updated_at": "2026-12-05T10:00:00Z",
            },
        ],
    )

    storage.insert_records(
        "RETURNS",
        [
            {
                "return_uid": "RET_1",
                "amazon_order_id": "408-1",
                "return_date_utc": "2026-12-06T09:00:00Z",
                "return_date_ist": "2026-12-06",
                "seller_sku": "AMZ-DT-01",
                "quantity": 1,
                "return_reason": "DEFECTIVE",
                "source_updated_at": "2026-12-06T09:00:00Z",
            }
        ],
    )

    storage.insert_records(
        "INVENTORY",
        [
            {
                "inventory_uid": "AMZ-DT-01__AFN",
                "seller_sku": "AMZ-DT-01",
                "fulfilment_channel": "AFN",
                "available_qty": 20,
                "reserved_qty": 2,
                "inbound_working_qty": 0,
                "inbound_shipped_qty": 10,
                "inbound_receiving_qty": 0,
                "avg_daily_sales_30d": 4.0,
                "estimated_doi_days": 5.0,
                "stockout_risk_level": "CRITICAL",
                "source_updated_at": "2026-12-10T00:00:00Z",
            }
        ],
    )

    return storage


def test_date_range_presets_all_9_variants():
    ref = date(2026, 12, 11)
    assert resolve_date_window("today", today_override=ref).start_date == "2026-12-11"
    assert resolve_date_window("yesterday", today_override=ref).start_date == "2026-12-10"
    assert resolve_date_window("last_7_days", today_override=ref).start_date == "2026-12-05"
    assert resolve_date_window("last_30_days", today_override=ref).days_count == 30
    assert resolve_date_window("mtd", today_override=ref).start_date == "2026-12-01"
    prev_m = resolve_date_window("previous_month", today_override=ref)
    assert (prev_m.start_date, prev_m.end_date) == ("2026-11-01", "2026-11-30")
    assert resolve_date_window("qtd", today_override=ref).start_date == "2026-10-01"
    assert resolve_date_window("ytd", today_override=ref).start_date == "2026-01-01"
    cust = resolve_date_window("custom", "2026-12-01", "2026-12-07")
    assert cust.prev_start_date == "2026-11-24"
    assert cust.prev_end_date == "2026-11-30"


def test_auth_rbac_profitability_and_analytics_endpoints():
    storage = _seed_analytics_storage()
    test_settings = Settings(
        APP_SECRET_KEY=SecretStr("test-jwt-signing-secret-phase6-min-32-bytes"),
        ADMIN_EMAIL="admin@hicksindia.local",
        ADMIN_PASSWORD_HASH=SecretStr(hash_password("AdminPass!123")),
        VIEWER_EMAIL="management@hicksindia.local",
        VIEWER_PASSWORD_HASH=SecretStr(hash_password("ViewerPass!123")),
    )

    app = create_app()
    app.dependency_overrides[get_settings] = lambda: test_settings
    app.dependency_overrides[get_storage_adapter] = lambda: storage
    client = TestClient(app)

    # Unauthenticated blocked
    assert client.get("/api/v1/analytics/overview").status_code == 401
    assert client.get("/api/v1/admin/sku-master").status_code == 401

    # Viewer login succeeds
    v_login = client.post(
        "/api/v1/auth/login",
        json={"email": "management@hicksindia.local", "password": "ViewerPass!123"},
    )
    assert v_login.status_code == 200
    v_headers = {"Authorization": f"Bearer {v_login.json()['access_token']}"}

    # Viewer cannot access admin routes -> 403
    assert client.get("/api/v1/admin/sku-master", headers=v_headers).status_code == 403

    # Viewer can read Executive Overview
    ov = client.get(
        "/api/v1/analytics/overview?preset=custom&start_date=2026-12-01&end_date=2026-12-10",
        headers=v_headers,
    )
    assert ov.status_code == 200
    kpis = ov.json()["kpis"]
    assert kpis["total_ordered_sales_inr"] == 8000.0
    assert kpis["units_ordered"] == 15
    assert kpis["order_count"] == 13
    assert kpis["net_settlement_inr"] == 2200.0
    assert kpis["ads_connected"] is False
    assert kpis["advertising_spend_inr"] is None

    # Profitability checks:
    # AMZ-DT-01: NetRev = 3000 - 100 - 300 = 2600; NetUnits = 10 - 1 = 9
    # COGS = 9 * 100 = 900; Other = 9 * (10+5) = 135; Fees = 300 + 200 = 500
    # Est Contribution = 2600 - 900 - 500 - 135 = 1065.0
    prof = client.get(
        "/api/v1/analytics/profitability?preset=custom&start_date=2026-12-01&end_date=2026-12-10",
        headers=v_headers,
    )
    assert prof.status_code == 200
    prof_body = prof.json()
    assert prof_body["summary"]["is_estimated"] is True
    by_sku = {i["seller_sku"]: i for i in prof_body["items"]}
    dt = by_sku["AMZ-DT-01"]
    assert dt["net_revenue_inr"] == 2600.0
    assert dt["product_cost_inr"] == 900.0
    assert dt["marketplace_fees_inr"] == 300.0
    assert dt["fulfilment_charges_inr"] == 200.0
    assert dt["other_attributable_costs_inr"] == 135.0
    assert dt["estimated_contribution_inr"] == 1065.0
    assert dt["estimation_status"] == "ACTUAL_FEES_WITH_MANUAL_COGS"

    # Unmapped SKU without landed cost must NOT fabricate 100% profit
    bp = by_sku["AMZ-BP-02"]
    assert bp["estimated_contribution_inr"] is None
    assert bp["estimation_status"] == "MISSING_LANDED_COST"

    # Sales, Products, Inventory, Returns, Settlements, Advertising routes
    assert client.get(
        "/api/v1/analytics/sales?preset=custom&start_date=2026-12-01&end_date=2026-12-10&granularity=weekly",
        headers=v_headers,
    ).status_code == 200
    assert client.get(
        "/api/v1/analytics/products?preset=custom&start_date=2026-12-01&end_date=2026-12-10",
        headers=v_headers,
    ).status_code == 200
    inv = client.get("/api/v1/analytics/inventory", headers=v_headers)
    assert inv.status_code == 200
    # 4.0/day * 30 = 120 target - (20 + 10) = 90 suggested reorder
    assert inv.json()["items"][0]["suggested_replenishment_qty"] == 90

    ret = client.get(
        "/api/v1/analytics/returns?preset=custom&start_date=2026-12-01&end_date=2026-12-10",
        headers=v_headers,
    )
    assert ret.status_code == 200
    assert ret.json()["summary"]["total_return_qty"] == 1

    stl = client.get(
        "/api/v1/analytics/settlements?preset=custom&start_date=2026-12-01&end_date=2026-12-10&settlement_id=SET_01",
        headers=v_headers,
    )
    assert stl.status_code == 200
    assert stl.json()["transactions_total_count"] == 2

    ads = client.get("/api/v1/analytics/advertising", headers=v_headers)
    assert ads.status_code == 200
    assert ads.json()["connected"] is False

    # Admin login + SKU Master exception queue mapping + cost update
    a_login = client.post(
        "/api/v1/auth/login",
        json={"email": "admin@hicksindia.local", "password": "AdminPass!123"},
    )
    assert a_login.status_code == 200
    a_headers = {"Authorization": f"Bearer {a_login.json()['access_token']}"}

    unmapped = client.get("/api/v1/admin/sku-master?mapping_status=UNMAPPED", headers=a_headers)
    assert unmapped.status_code == 200
    assert unmapped.json()["unmapped_count"] == 1

    upd = client.put(
        "/api/v1/admin/sku-master/SKU_AMAZON_IN_AMZ-BP-02",
        headers=a_headers,
        json={
            "internal_hicks_sku": "HICKS-BP-02",
            "landed_cost_inr": 450.0,
            "channel_mappings": {"flipkart_fsn": "FK-BP-02", "zepto_sku": "ZEP-BP-02"},
        },
    )
    assert upd.status_code == 200
    assert upd.json()["mapping_status"] == "MAPPED"
    assert upd.json()["landed_cost_inr"] == 450.0

    # After admin sets landed cost, profitability calculates estimated contribution for AMZ-BP-02
    prof2 = client.get(
        "/api/v1/analytics/profitability?preset=custom&start_date=2026-12-01&end_date=2026-12-10",
        headers=a_headers,
    )
    bp2 = {i["seller_sku"]: i for i in prof2.json()["items"]}["AMZ-BP-02"]
    assert bp2["estimated_contribution_inr"] == 2750.0  # 5000 - (5 * 450)
    assert len(storage.get_records("SYNC_LOGS")) >= 1
